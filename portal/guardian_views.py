from collections import Counter
from pathlib import Path

from django import forms
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required

from .models import (Account, AttendanceEntry, AuditEvent, Enrollment, FeeEntry, FeeExtension, GuardianLink,
                     Offering, ReportHold, ReportRelease, ReportSnapshot, Role, SchemeWeek, ScheduleSlot,
                     Syllabus, WeeklyProgress)
from .operations import balance_for, deadline_for
from .operations_views import naira


def registrar(user):
    return user.is_active and (user.is_superuser or user.role == Role.REGISTRAR)


def children(user):
    if not user.is_active or user.role != Role.GUARDIAN:
        raise PermissionDenied
    return Account.objects.filter(role=Role.STUDENT, is_active=True,
        student_guardian_links__guardian=user, student_guardian_links__revoked_at__isnull=True).distinct()


def child_for(user, pk):
    return get_object_or_404(children(user), pk=pk)


class GuardianForm(forms.Form):
    username = forms.CharField(max_length=100, label="School-issued username", validators=[UnicodeUsernameValidator()])
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    students = forms.ModelMultipleChoiceField(queryset=Account.objects.filter(role=Role.STUDENT, is_active=True),
        help_text="Select only children whose relationship you verified in person.")

    def clean_username(self):
        name = self.cleaned_data["username"]
        if Account.objects.filter(username__iexact=name).exists():
            raise forms.ValidationError("This username is already in use.")
        return name


class LinkForm(forms.Form):
    student = forms.ModelChoiceField(queryset=Account.objects.filter(role=Role.STUDENT, is_active=True))


@never_cache
@login_required
def manage(request):
    if not registrar(request.user):
        raise PermissionDenied
    form = GuardianForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        password = get_random_string(24)
        with transaction.atomic():
            guardian = Account.objects.create_user(username=data["username"], password=password,
                first_name=data["first_name"], last_name=data["last_name"], role=Role.GUARDIAN,
                must_change_password=True)
            for student in data["students"]:
                GuardianLink.objects.create(guardian=guardian, student=student, verified_by=request.user)
                AuditEvent.objects.create(actor=request.user, target=student, action=f"Guardian {guardian.pk} linked")
            AuditEvent.objects.create(actor=request.user, target=guardian, action="Guardian account created")
        return render(request, "learning/issued.html", {"account": guardian, "password": password})
    return render(request, "learning/guardians.html", {"form": form,
        "guardians": Account.objects.filter(role=Role.GUARDIAN).order_by("last_name")})


@never_cache
@login_required
def manage_links(request, pk):
    if not registrar(request.user):
        raise PermissionDenied
    guardian = get_object_or_404(Account, pk=pk, role=Role.GUARDIAN)
    form = LinkForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        student = form.cleaned_data["student"]
        with transaction.atomic():
            _, created = GuardianLink.objects.get_or_create(guardian=guardian, student=student,
                revoked_at__isnull=True, defaults={"verified_by": request.user})
            if created:
                AuditEvent.objects.create(actor=request.user, target=student, action=f"Guardian {guardian.pk} linked")
        messages.success(request, "Guardian link saved.")
        return redirect("guardian-links", pk=pk)
    return render(request, "learning/guardian_links.html", {"guardian": guardian, "form": form,
        "links": GuardianLink.objects.filter(guardian=guardian, revoked_at__isnull=True).select_related("student")})


@never_cache
@login_required
@require_POST
def revoke(request, pk):
    if not registrar(request.user):
        raise PermissionDenied
    link = get_object_or_404(GuardianLink, pk=pk, revoked_at__isnull=True)
    with transaction.atomic():
        link.revoked_at = timezone.now()
        link.revoked_by = request.user
        link.save(update_fields=["revoked_at", "revoked_by"])
        AuditEvent.objects.create(actor=request.user, target=link.student, action=f"Guardian {link.guardian_id} revoked")
    return redirect("guardian-links", pk=link.guardian_id)


@never_cache
@login_required
@require_POST
def reset(request, pk):
    if not registrar(request.user):
        raise PermissionDenied
    guardian = get_object_or_404(Account, pk=pk, role=Role.GUARDIAN, is_active=True)
    password = get_random_string(24)
    with transaction.atomic():
        guardian.set_password(password)
        guardian.must_change_password = True
        guardian.save(update_fields=["password", "must_change_password"])
        AuditEvent.objects.create(actor=request.user, target=guardian, action="Guardian password reset")
    return render(request, "learning/issued.html", {"account": guardian, "password": password})


@never_cache
@login_required
def change_password(request):
    form = PasswordChangeForm(request.user, request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        user.must_change_password = False
        user.save(update_fields=["must_change_password"])
        update_session_auth_hash(request, user)
        AuditEvent.objects.create(actor=user, target=user, action="Password changed")
        return redirect("dashboard")
    return render(request, "learning/form.html", {"form": form, "title": "Change password"})


class FirstPasswordMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.urls import reverse
        user = request.user
        if user.is_authenticated and user.role == Role.GUARDIAN and user.must_change_password:
            if request.path not in [reverse("guardian-password"), reverse("signout")]:
                return redirect("guardian-password")
        return self.get_response(request)


def reports_for(child):
    releases = ReportRelease.objects.filter(reportsnapshot__student=child).select_related("term", "section")
    latest = {}
    for release in releases.order_by("-version"):
        key = (release.term_id, release.section_id)
        if key not in latest:
            latest[key] = release
    held = set(ReportHold.objects.filter(student=child, released__isnull=True).values_list("term_id", flat=True))
    return [{"release": release, "held": release.term_id in held} for release in latest.values()]


@never_cache
@login_required
def dashboard(request):
    students = children(request.user).order_by("last_name", "first_name")
    return render(request, "learning/parent.html", {"students": students})


@never_cache
@login_required
def child(request, pk):
    student = child_for(request.user, pk)
    enrollments = Enrollment.objects.filter(student=student).select_related("section", "term").order_by("-pk")
    return render(request, "learning/child.html", {"child": student, "enrollments": enrollments,
                                                  "reports": reports_for(student)})


@never_cache
@login_required
def child_report(request, pk, release_pk):
    student = child_for(request.user, pk)
    release = get_object_or_404(ReportRelease, pk=release_pk, reportsnapshot__student=student)
    if ReportHold.objects.filter(student=student, term=release.term, released__isnull=True).exists():
        raise PermissionDenied("This report is on hold. Please check the fee account.")
    from .report_access import authorized_snapshot
    snapshot = authorized_snapshot(request.user, release, student.pk)
    AuditEvent.objects.create(actor=request.user, target=student, action=f"Parent viewed report {release.pk}")
    return render(request, "reports/report.html", {"release": release, "result": snapshot.result, "report_student": student})


@never_cache
@login_required
def child_fees(request, pk):
    student = child_for(request.user, pk)
    AuditEvent.objects.create(actor=request.user, target=student, action="Parent viewed fees")
    rows = []
    from .models import Term
    for term in Term.objects.filter(enrollment__student=student).distinct():
        entries = list(FeeEntry.objects.filter(student=student, term=term).order_by("created"))
        rows.append({"term": term, "balance": naira(balance_for(student, term)), "deadline": deadline_for(student, term),
            "charged": naira(sum(e.amount for e in entries if e.kind == FeeEntry.Kind.CHARGE)),
            "paid": naira(sum(e.amount for e in entries if e.kind == FeeEntry.Kind.PAYMENT)),
            "extensions": FeeExtension.objects.filter(student=student, term=term).order_by("-created"),
            "entries": [(entry, naira(entry.amount)) for entry in entries],
            "hold": ReportHold.objects.filter(student=student, term=term, released__isnull=True).exists()})
    return render(request, "learning/child_fees.html", {"child": student, "rows": rows})


@never_cache
@login_required
def child_attendance(request, pk):
    student = child_for(request.user, pk)
    AuditEvent.objects.create(actor=request.user, target=student, action="Parent viewed attendance")
    entries = AttendanceEntry.objects.filter(enrollment__student=student).select_related("enrollment__term").order_by("-date")
    counts = Counter((entry.date.strftime("%Y-%m"), entry.status) for entry in entries)
    months = sorted({month for month, _ in counts}, reverse=True)
    summary = [{"month": month, "counts": [(label, counts[(month, status)]) for status, label in
               AttendanceEntry.Status.choices]} for month in months]
    return render(request, "learning/child_attendance.html", {"child": student, "entries": entries, "summary": summary})


def child_offerings(student):
    pairs = Enrollment.objects.filter(student=student).values_list("section_id", "term_id")
    from django.db.models import Q
    query = Q(pk__in=[])
    for section, term in pairs:
        query |= Q(section_id=section, term_id=term)
    return Offering.objects.filter(query)


@never_cache
@login_required
def child_learning(request, pk):
    student = child_for(request.user, pk)
    AuditEvent.objects.create(actor=request.user, target=student, action="Parent viewed learning plan")
    offerings = child_offerings(student)
    from .operations import school_today
    today = school_today()
    return render(request, "learning/child_learning.html", {"child": student,
        "schemes": SchemeWeek.objects.filter(offering__in=offerings, published__isnull=False).select_related("offering__subject", "offering__term"),
        "slots": ScheduleSlot.objects.filter(offering__in=offerings).select_related("offering__subject", "offering__term").order_by("weekday", "start"),
        "today": today, "today_slots": ScheduleSlot.objects.filter(offering__in=offerings, offering__term__current=True,
            weekday=today.weekday()).select_related("offering__subject").order_by("start"),
        "progress": WeeklyProgress.objects.filter(offering__in=offerings).select_related("offering__subject"),
        "syllabuses": Syllabus.objects.filter(offering__in=offerings).select_related("offering__subject")})


@never_cache
@login_required
def child_syllabus(request, pk, syllabus_pk):
    student = child_for(request.user, pk)
    syllabus = get_object_or_404(Syllabus, pk=syllabus_pk, offering__in=child_offerings(student))
    AuditEvent.objects.create(actor=request.user, target=student, action=f"Parent viewed syllabus {syllabus.pk}")
    return FileResponse(syllabus.file.open("rb"), content_type="application/pdf", as_attachment=True,
                        filename=Path(syllabus.file.name).name)
