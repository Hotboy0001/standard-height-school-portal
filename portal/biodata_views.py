from collections import Counter

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import biodata as service
from .models import (Account, AuditEvent, BiodataRequest, EmergencyContact, Enrollment, GuardianDetail, Role,
                     StaffProfile, StudentProfile)


def target_for(kind, pk):
    if kind not in ("student", "staff"):
        raise Http404
    return get_object_or_404(service.accounts(kind), pk=pk)


def summary_rows(kind, students=None):
    qs = students if students is not None else service.accounts(kind)
    if kind == "student":
        qs = qs.select_related("student_profile").defer("student_profile__photo").annotate(
            has_photo=Exists(StudentProfile.objects.filter(student_id=OuterRef("pk")).exclude(photo=b"")),
            has_guardian=Exists(GuardianDetail.objects.filter(profile__student_id=OuterRef("pk"))),
            primary=Exists(EmergencyContact.objects.filter(profile__student_id=OuterRef("pk"), priority=1)),
            backup=Exists(EmergencyContact.objects.filter(profile__student_id=OuterRef("pk"), priority=2)))
        sections = dict(Enrollment.objects.filter(term__current=True).values_list("student_id", "section_id"))
        from .models import Section
        labels = {s.pk: str(s) for s in Section.objects.all()}
    else:
        qs = qs.select_related("staff_profile").defer("staff_profile__photo").annotate(
            has_photo=Exists(StaffProfile.objects.filter(staff_id=OuterRef("pk")).exclude(photo=b"")))
    rows = []
    for account in qs.order_by("last_name", "first_name", "pk"):
        profile = getattr(account, "student_profile" if kind == "student" else "staff_profile", None)
        if kind == "student":
            section = labels.get(sections.get(account.pk), "No current class")
            complete = bool(profile and account.first_name and account.last_name and profile.birth_date and
                profile.gender and profile.address and profile.admission_date and account.username and account.has_photo
                and account.has_guardian and account.primary and account.backup and section != "No current class")
            group, gender = section, profile.gender if profile else ""
        else:
            complete = bool(profile and account.first_name and account.last_name and profile.staff_number and
                profile.birth_date and profile.gender and profile.phone and profile.email and profile.address and
                profile.department and profile.job_title and profile.employment_date and profile.emergency_name and
                profile.emergency_relationship and profile.emergency_phone and account.has_photo)
            group, gender = (profile.department if profile and profile.department else "Unassigned"), ""
        rows.append({"account": account, "group": group, "gender": gender or "Not recorded", "complete": complete})
    return rows


def summary_data():
    students, staff = summary_rows("student"), summary_rows("staff")
    result = {"students": len(students), "staff": len(staff),
        "student_incomplete": sum(not r["complete"] for r in students),
        "staff_incomplete": sum(not r["complete"] for r in staff),
        "classes": sorted(Counter(r["group"] for r in students).items()),
        "genders": sorted(Counter(r["gender"] for r in students).items()),
        "departments": sorted(Counter(r["group"] for r in staff).items())}
    result["charts"] = []
    for key, label in (("classes", "Students by class"), ("genders", "Student gender"), ("departments", "Staff by department")):
        values = result[key]
        maximum = max((n for _, n in values), default=1)
        result["charts"].append({"label": label, "bars": [(name, n, round(n * 100 / maximum)) for name, n in values]})
    return result


@never_cache
@login_required
def dashboard(request):
    user = request.user
    overview = user.is_superuser or user.role in (Role.REGISTRAR, Role.PRINCIPAL)
    kinds = []
    if service.manages(user, "student") or user.role == Role.TEACHER:
        kinds.append("student")
    if service.manages(user, "staff"):
        kinds.append("staff")
    own = None
    if user.role == Role.STUDENT:
        own = ("student", user.pk)
    elif user.role in service.STAFF_ROLES:
        own = ("staff", user.pk)
    children = service.visible_students(user) if user.role == Role.GUARDIAN else []
    pending = []
    history = []
    if user.is_superuser or user.role == Role.REGISTRAR:
        qs = BiodataRequest.objects.filter(status=BiodataRequest.Status.PENDING).select_related("target", "requester")
        if not user.is_superuser:
            qs = qs.filter(kind="student")
        pending = qs.order_by("created")[:50]
        reviewed = BiodataRequest.objects.exclude(status=BiodataRequest.Status.PENDING).select_related("target", "reviewer")
        if not user.is_superuser:
            reviewed = reviewed.filter(kind="student")
        history = reviewed.order_by("-reviewed")[:30]
    return render(request, "biodata/dashboard.html", {"summary": summary_data() if overview else None,
        "kinds": kinds, "own": own, "children": children, "pending": pending, "history": history, "overview": overview,
        "submitted": BiodataRequest.objects.filter(requester=user).select_related("target").order_by("-created")[:20]})


@never_cache
@login_required
def directory(request, kind):
    if kind not in ("student", "staff"):
        raise Http404
    if service.manages(request.user, kind):
        qs = service.accounts(kind)
    elif kind == "student" and request.user.role == Role.TEACHER:
        qs = service.visible_students(request.user)
    else:
        raise PermissionDenied
    q = request.GET.get("q", "").strip()[:100]
    if q:
        search = Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(username__icontains=q)
        if kind == "staff":
            search |= Q(staff_profile__staff_number__icontains=q) | Q(staff_profile__department__icontains=q)
        qs = qs.filter(search)
    rows = summary_rows(kind, qs) if service.manages(request.user, kind) else [
        {"account": a, "group": "", "complete": None} for a in qs.order_by("last_name", "first_name")]
    if request.GET.get("incomplete") == "1" and service.manages(request.user, kind):
        rows = [r for r in rows if not r["complete"]]
    page = Paginator(rows, 40).get_page(request.GET.get("page"))
    return render(request, "biodata/directory.html", {"page": page, "kind": kind, "q": q})


def display_fields(target, kind, limited=False):
    data = service.values_for(target, kind)
    if limited:
        data = {k: data[k] for k in service.NAME_FIELDS}
    return [(key.replace("_", " ").title(), value or "Not recorded") for key, value in data.items()]


@never_cache
@login_required
def detail(request, kind, pk):
    target = target_for(kind, pk)
    if not service.may_view(request.user, target, kind):
        raise Http404
    limited = kind == "student" and request.user.role == Role.TEACHER and not request.user.is_superuser
    profile = service.profile_for(target, kind)
    can_manage = service.manages(request.user, kind)
    can_export = can_manage
    AuditEvent.objects.create(actor=request.user, target=target, action=f"{kind.title()} biodata viewed")
    enrollment = Enrollment.objects.select_related("section").filter(student=target, term__current=True).first() if kind == "student" else None
    return render(request, "biodata/detail.html", {"target": target, "kind": kind, "fields": display_fields(target, kind, limited),
        "has_photo": bool(profile and profile.photo), "can_manage": can_manage, "can_export": can_export,
        "can_request": service.may_request(request.user, target, kind) and bool(profile or kind == "student"),
        "limited": limited, "enrollment": enrollment})


@never_cache
@login_required
def photo(request, kind, pk):
    target = target_for(kind, pk)
    if not service.may_view(request.user, target, kind):
        raise Http404
    profile = service.profile_for(target, kind)
    if not profile or not profile.photo:
        raise Http404
    response = HttpResponse(bytes(profile.photo), content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@login_required
def edit(request, kind, pk):
    target = target_for(kind, pk)
    service.require_manager(request.user, kind)
    initial = service.values_for(target, kind)
    admission_values = False
    if kind == "student":
        from .models import AdmissionApplication
        application = AdmissionApplication.objects.filter(registered_student=target).first()
        revision = application.revisions.order_by("-number").first() if application else None
        if revision:
            for key in ("birth_date", "gender", "previous_school"):
                if not initial.get(key) and revision.details.get(key):
                    initial[key] = revision.details[key]
                    admission_values = True
    form = service.BiodataForm(request.POST if request.method == "POST" else None, request.FILES or None,
        kind=kind, target=target, initial=initial)
    if request.method == "POST" and form.is_valid():
        service.apply_values(request.user, target, kind, service.form_data(form.cleaned_data), form.cleaned_data.get("photo"))
        return redirect("biodata-detail", kind=kind, pk=pk)
    return render(request, "biodata/form.html", {"title": f"Manage {kind} biodata · {target}", "form": form,
        "note": "Some empty fields were filled from the admission application. Verify them before saving." if admission_values else ""})


@never_cache
@login_required
def request_change(request, kind, pk):
    target = target_for(kind, pk)
    if not service.may_request(request.user, target, kind):
        raise PermissionDenied
    if kind == "staff" and not service.profile_for(target, kind):
        raise PermissionDenied("Contact a Super Admin to create your staff profile first.")
    initial = service.values_for(target, kind)
    form = service.BiodataForm(request.POST if request.method == "POST" else None, request.FILES or None,
        kind=kind, target=target, request_mode=True, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = {k: v for k, v in service.form_data(form.cleaned_data).items() if k != "staff_number" and initial.get(k) != v}
        if form.cleaned_data.get("other_changes"):
            data["other_changes"] = form.cleaned_data["other_changes"]
        image = form.cleaned_data.get("photo")
        if not data and not image:
            form.add_error(None, "Change at least one field or describe the correction.")
        else:
            item = BiodataRequest.objects.create(target=target, requester=request.user, kind=kind, changes=data,
                base_hash=service.fingerprint(target, kind), photo=image or b"", reason=form.cleaned_data["reason"])
            AuditEvent.objects.create(actor=request.user, target=target, action=f"Biodata request {item.pk} submitted")
            return redirect("biodata-detail", kind=kind, pk=pk)
    return render(request, "biodata/form.html", {"title": f"Request a {kind} biodata correction · {target}", "form": form})


class ReviewForm(forms.Form):
    decision = forms.ChoiceField(choices=[("approve", "Approve"), ("reject", "Reject")])
    note = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 2}))
    other_confirmed = forms.BooleanField(required=False, label="I handled any other changes in the office profile screens.")


@never_cache
@login_required
def review(request, pk):
    item = get_object_or_404(BiodataRequest.objects.select_related("target", "requester"), pk=pk)
    service.require_manager(request.user, item.kind)
    form = ReviewForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            service.review(request.user, pk, form.cleaned_data["decision"] == "approve", form.cleaned_data["note"],
                           form.cleaned_data["other_confirmed"])
            return redirect("biodata-dashboard")
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "biodata/review.html", {"item": item, "changes": item.changes.items(), "form": form})


@never_cache
@login_required
def request_photo(request, pk):
    item = get_object_or_404(BiodataRequest.objects.select_related("target"), pk=pk)
    allowed = service.manages(request.user, item.kind) or (
        item.requester_id == request.user.pk and service.may_request(request.user, item.target, item.kind))
    if not allowed or not item.photo:
        raise Http404
    response = HttpResponse(bytes(item.photo), content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    return response


def export_response(fmt, title, rows, photo=None):
    from .biodata_exports import excel_bytes, pdf_bytes
    if fmt == "pdf":
        content, mime = pdf_bytes(title, rows, photo), "application/pdf"
    elif fmt == "xlsx":
        content, mime = excel_bytes(title, rows, photo), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        raise Http404
    response = HttpResponse(content, content_type=mime)
    response["Content-Disposition"] = f'attachment; filename="biodata.{fmt}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@login_required
def export_summary(request, fmt):
    if not (request.user.is_superuser or request.user.role in (Role.REGISTRAR, Role.PRINCIPAL)):
        raise PermissionDenied
    from .biodata_exports import summary_rows
    response = export_response(fmt, "School biodata summary", summary_rows(summary_data()))
    AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Biodata summary exported ({fmt})")
    return response


@never_cache
@login_required
def export_record(request, kind, pk, fmt):
    target = target_for(kind, pk)
    service.require_manager(request.user, kind)
    from .biodata_exports import individual_rows
    profile = service.profile_for(target, kind)
    response = export_response(fmt, f"{kind.title()} biodata · {target}", individual_rows(target, kind),
                               bytes(profile.photo) if profile and profile.photo else None)
    AuditEvent.objects.create(actor=request.user, target=target, action=f"{kind.title()} biodata exported ({fmt})")
    return response
