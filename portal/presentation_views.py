import io
from xml.sax.saxutils import escape

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import (Account, AuditEvent, ClassTeacher, Enrollment, ReportBranding, ReportRelease, ReportSignature,
                     ReportSignoff, Role, Section, Term)
from .presentation import (image_bytes, publish_signed, review_digest, sign_teacher, teacher_for, valid_signoff)
from .report_access import authorized_snapshot
from .reports import calculate, class_data, fingerprint
from .remarks import subject_requirements


class ImageForm(forms.Form):
    image = forms.ImageField(help_text="PNG or JPEG, up to 2 MB.")
    verified = forms.BooleanField(required=False, label="I verified the staff member's identity")


def registrar(user):
    return user.is_active and (user.is_superuser or user.role == Role.REGISTRAR)


@never_cache
@login_required
def signature(request, owner_pk=None):
    if owner_pk is None:
        if request.user.role not in (Role.TEACHER, Role.PRINCIPAL):
            raise PermissionDenied
        owner = request.user
    else:
        if not registrar(request.user):
            raise PermissionDenied
        owner = get_object_or_404(Account, pk=owner_pk, is_active=True, role__in=[Role.TEACHER, Role.PRINCIPAL])
    form = ImageForm(request.POST if request.method == "POST" else None, request.FILES or None)
    form.fields["verified"].required = owner.pk != request.user.pk
    if request.method == "POST" and form.is_valid():
        try:
            image = image_bytes(form.cleaned_data["image"], (600, 250))
            ReportSignature.objects.update_or_create(owner=owner, defaults={"image": image,
                "verified_by": request.user, "updated": timezone.now()})
            AuditEvent.objects.create(actor=request.user, target=owner, action="Report signature updated")
            messages.success(request, "Signature saved securely.")
            return redirect("report-signatures")
        except ValidationError as exc:
            form.add_error("image", exc)
    return render(request, "presentation/upload.html", {"form": form, "title": f"Signature for {owner}"})


@never_cache
@login_required
def signatures(request):
    if not (registrar(request.user) or request.user.role in (Role.TEACHER, Role.PRINCIPAL)):
        raise PermissionDenied
    owners = Account.objects.filter(role__in=[Role.TEACHER, Role.PRINCIPAL], is_active=True) if registrar(
        request.user) else Account.objects.filter(pk=request.user.pk)
    return render(request, "presentation/signatures.html", {"owners": owners, "registrar": registrar(request.user)})


@never_cache
@login_required
def branding(request):
    if not registrar(request.user):
        raise PermissionDenied
    form = ImageForm(request.POST if request.method == "POST" else None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            image = image_bytes(form.cleaned_data["image"], (480, 480))
            ReportBranding.objects.create(logo=image, editor=request.user)
            AuditEvent.objects.create(actor=request.user, target=request.user, action="Report logo updated")
            messages.success(request, "Report logo updated for future publications.")
            return redirect("report-signatures")
        except ValidationError as exc:
            form.add_error("image", exc)
    return render(request, "presentation/upload.html", {"form": form, "title": "Report logo"})


@never_cache
@login_required
def teacher_reports(request):
    if request.user.role != Role.TEACHER:
        raise PermissionDenied
    assignments = ClassTeacher.objects.filter(teacher=request.user).select_related("section", "term")
    rows = [{"assignment": assignment, "students": Enrollment.objects.filter(section=assignment.section,
        term=assignment.term).select_related("student").order_by("student__last_name")} for assignment in assignments]
    return render(request, "presentation/teacher.html", {"rows": rows})


@never_cache
@login_required
def teacher_sign(request, enrollment_pk):
    enrollment = get_object_or_404(Enrollment.objects.select_related("student", "section", "term"), pk=enrollment_pk)
    if not teacher_for(request.user, enrollment.section, enrollment.term):
        raise PermissionDenied
    data = class_data(enrollment.section, enrollment.term)
    existing = ReportSignoff.objects.filter(enrollment=enrollment).first()
    form = SignForm(request.POST if request.method == "POST" else None, initial={
        "comment": existing.comment if existing else "", "fingerprint": fingerprint(data)})
    if request.method == "POST" and form.is_valid():
        try:
            sign_teacher(request.user, enrollment, form.cleaned_data["comment"], form.cleaned_data["fingerprint"],
                         form.cleaned_data["reason"])
            messages.success(request, "Teacher sign-off saved.")
            return redirect("teacher-reports")
        except (ValidationError, PermissionDenied) as exc:
            form.add_error(None, str(exc))
    return render(request, "presentation/sign.html", {"form": form, "enrollment": enrollment,
        "result": calculate(data).get(enrollment.pk), "subjects": subject_requirements(data).get(enrollment.pk, [])})


class SignForm(forms.Form):
    comment = forms.CharField(max_length=1500, widget=forms.Textarea)
    reason = forms.CharField(max_length=300, required=False, label="Correction reason")
    fingerprint = forms.CharField(widget=forms.HiddenInput)


@never_cache
@login_required
def remark(request, enrollment_pk):
    if request.user.role != Role.PRINCIPAL:
        raise PermissionDenied
    enrollment = get_object_or_404(Enrollment.objects.select_related("student", "section", "term"), pk=enrollment_pk)
    signoff = get_object_or_404(ReportSignoff.objects.select_related("teacher"), enrollment=enrollment)
    if not valid_signoff(signoff, enrollment, fingerprint(class_data(enrollment.section, enrollment.term))):
        return HttpResponse("A current teacher sign-off is required.", status=409)
    form = RemarkForm(request.POST if request.method == "POST" else None, initial={"remark": signoff.principal_remark})
    if request.method == "POST" and form.is_valid():
        updated = ReportSignoff.objects.filter(pk=signoff.pk, signed_at=signoff.signed_at,
            fingerprint=signoff.fingerprint, published_at__isnull=True).update(principal_remark=form.cleaned_data["remark"])
        if not updated:
            return HttpResponse("The sign-off changed. Reload before saving.", status=409)
        AuditEvent.objects.create(actor=request.user, target=enrollment.student, action="Principal report remark saved")
        return redirect("review", section_pk=enrollment.section_id, term_pk=enrollment.term_id)
    return render(request, "presentation/sign.html", {"form": form, "enrollment": enrollment})


class RemarkForm(forms.Form):
    remark = forms.CharField(max_length=1500, widget=forms.Textarea)


def review_context(actor, section, term):
    from .conduct import is_complete, states_for
    from .homework import note_ready, note_states
    data = class_data(section, term)
    score_hash = fingerprint(data)
    signoffs = list(ReportSignoff.objects.filter(enrollment__in=data[0]).select_related("teacher"))
    by_id = {s.enrollment_id: s for s in signoffs}
    results = calculate(data)
    subjects = subject_requirements(data)
    conduct = states_for(data[0])
    homework = note_states(data[0], data[1])
    rows = []
    for enrollment in data[0]:
        signoff = by_id.get(enrollment.pk)
        ready = valid_signoff(signoff, enrollment, score_hash)
        state = conduct.get(enrollment.pk)
        missing_notes = [o.subject.name for o in data[1] if (enrollment.pk, o.pk) in homework and
                         not note_ready(homework[enrollment.pk, o.pk], data[2].get((enrollment.pk, o.pk)))]
        rows.append({"enrollment": enrollment, "result": results[enrollment.pk], "signoff": signoff,
                     "conduct": state, "conduct_complete": is_complete(state),
                     "missing_notes": missing_notes,
                     "subjects": subjects[enrollment.pk],
                     "missing_subjects": any(not s["text"] for s in subjects[enrollment.pk]),
                     "ready": ready, "publishable": bool(ready and not missing_notes and is_complete(state) and signoff.principal_remark.strip()
                         and all(s["text"] for s in subjects[enrollment.pk]))})
    token = error = None
    try:
        token = review_digest(data, signoffs, actor)
    except ValidationError as exc:
        error = "; ".join(exc.messages)
    return {"section": section, "term": term, "rows": rows, "fingerprint": token, "error": error}


@never_cache
@login_required
@require_POST
def publish(request, section_pk, term_pk):
    if request.user.role != Role.PRINCIPAL:
        raise PermissionDenied
    section = get_object_or_404(Section, pk=section_pk)
    term = get_object_or_404(Term, pk=term_pk)
    mode = request.POST.get("mode", "class")
    if mode not in ("class", "selected"):
        raise PermissionDenied
    try:
        selected = None if mode == "class" else [int(pk) for pk in request.POST.getlist("students")]
        publish_signed(request.user, section, term, request.POST.get("fingerprint", ""), selected)
    except (ValidationError, ValueError) as exc:
        return HttpResponse(str(exc), status=409)
    messages.success(request, "Signed reports published.")
    return redirect("review", section_pk=section_pk, term_pk=term_pk)


@never_cache
@login_required
def staff_reports(request):
    if request.user.role not in (Role.PRINCIPAL, Role.ACADEMIC, Role.TEACHER):
        raise PermissionDenied
    from django.db.models import Exists, OuterRef
    from .models import ReportSnapshot
    newer = ReportSnapshot.objects.filter(student_id=OuterRef("student_id"),
        release__section_id=OuterRef("release__section_id"),
        release__term_id=OuterRef("release__term_id"),
        release__version__gt=OuterRef("release__version"))
    snapshots = ReportSnapshot.objects.select_related("student", "release__section", "release__term").filter(
        ~Exists(newer))
    if request.user.role == Role.TEACHER:
        assignments = ClassTeacher.objects.filter(teacher=request.user, section_id=OuterRef("release__section_id"),
                                                  term_id=OuterRef("release__term_id"))
        snapshots = snapshots.filter(Exists(assignments))
    rows = [{"release": snap.release, "student": snap.student} for snap in snapshots.order_by("-release__published")]
    return render(request, "presentation/staff.html", {"rows": rows})


@never_cache
@login_required
def pdf(request, pk, student_pk):
    release = get_object_or_404(ReportRelease.objects.select_related("section", "term"), pk=pk)
    snapshot = authorized_snapshot(request.user, release, student_pk)
    from .report_pdf import render_pdf
    content = render_pdf(snapshot.result, release, snapshot.student)
    AuditEvent.objects.create(actor=request.user, target=snapshot.student, action=f"Downloaded report {release.pk}")
    response = HttpResponse(content, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="report-{release.pk}-{student_pk}.pdf"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
