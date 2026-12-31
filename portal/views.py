from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .forms import CodeForm, PortalSignInForm, SIGNIN_ROLE_HINTS
from .models import AccessCode, Account, AuditEvent, Enrollment, Offering, Role
from .security import allow_attempt, digest, issue_code, recovery_targets


def public(request, page="home"):
    return render(request, f"public/{page}.html", {"page": page})


@never_cache
def signin(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    data = request.POST if request.method == "POST" else None
    selected = data.get("role_hint") if data is not None else None
    hint = selected if selected in SIGNIN_ROLE_HINTS else "student"
    context = {"role_hints": SIGNIN_ROLE_HINTS, "role_hint": hint}
    if data is not None:
        identifier = data.get("username", "")
        if not allow_attempt(request, "login", identifier):
            # Rendering an unbound form avoids validating credentials on a throttled request.
            context.update(form=PortalSignInForm(request, initial={"username": identifier[:150]}),
                           rate_limited=True)
            return render(request, "auth/signin.html", context, status=429)
    form = PortalSignInForm(request, data=data)
    if data is not None and form.is_valid():
        login(request, form.get_user())
        return redirect("dashboard")
    return render(request, "auth/signin.html", {**context, "form": form})


@require_POST
def signout(request):
    logout(request)
    return redirect("home")


@never_cache
def redeem(request):
    data = request.POST if request.method == "POST" else None
    form = CodeForm(data)
    passwords = SetPasswordForm(None, data=data)
    if request.method == "POST" and form.is_valid():
        identifier = form.cleaned_data["identifier"]
        if not allow_attempt(request, "redeem", identifier):
            return HttpResponse("Too many attempts. Try again in ten minutes.", status=429)
        with transaction.atomic():
            grant = AccessCode.objects.select_related("account").filter(
                account__username=identifier, account__is_active=True, expires__gt=timezone.now()).first()
            if grant and constant_time_compare(grant.digest, digest(form.cleaned_data["code"])):
                passwords = SetPasswordForm(grant.account, data=data)
                if passwords.is_valid():
                    passwords.save()
                    AuditEvent.objects.create(actor=grant.account, target=grant.account, action="Single-use code redeemed")
                    grant.delete()
                    messages.success(request, "Password saved. Sign in with your new password.")
                    return redirect("signin")
            else:
                form.add_error(None, "The identifier or code is invalid or expired.")
    # Avoid validating password fields against an unknown account when rendering errors.
    if passwords.user is None:
        passwords = SetPasswordForm(None)
    return render(request, "auth/redeem.html", {"form": form, "passwords": passwords})


@never_cache
@login_required
def dashboard(request):
    user = request.user
    if user.role == Role.GUARDIAN:
        return redirect("parent-dashboard")
    if user.role == Role.FINANCE and not user.is_superuser:
        return redirect("finance")
    context = {"student": user.role == Role.STUDENT, "teacher": user.role == Role.TEACHER and not user.is_superuser,
               "manager": user.is_superuser or user.role in [Role.REGISTRAR, Role.ADMIN],
               "registrar": user.is_superuser or user.role == Role.REGISTRAR}
    if context["student"]:
        enrollment = Enrollment.objects.select_related("section", "term").filter(student=user, term__current=True).first()
        context["enrollment"] = enrollment
        from .models import ReportHold, ReportRelease
        from django.db.models import Exists, OuterRef, Subquery
        latest = ReportRelease.objects.filter(section_id=OuterRef("section_id"), term_id=OuterRef("term_id"),
            reportsnapshot__student=user).order_by("-version")
        holds = ReportHold.objects.filter(student=user, term_id=OuterRef("term_id"), released__isnull=True)
        context["reports"] = ReportRelease.objects.filter(reportsnapshot__student=user).filter(
            pk=Subquery(latest.values("pk")[:1])).annotate(held=Exists(holds)).order_by("-published")
        if enrollment:
            from .operations import deadline_for
            context["fee_deadline"] = deadline_for(user, enrollment.term)
            context["offerings"] = Offering.objects.select_related("subject").filter(
                term=enrollment.term, section=enrollment.section).order_by("subject__name")
    elif context["teacher"]:
        from .models import Score
        offerings = list(Offering.objects.select_related("term", "section", "subject").filter(
            teachers=user, term__current=True).order_by("section__level", "subject__name"))
        enrollment_counts = {
            row["section_id"]: row["total"] for row in Enrollment.objects.filter(
                term__current=True, section_id__in={offering.section_id for offering in offerings}
            ).values("section_id").annotate(total=Count("pk"))
        }
        entered = {
            row["offering_id"]: row["test_count"] + row["note_count"] + row["exam_count"]
            for row in Score.objects.filter(offering__in=offerings,
                enrollment__section_id=F("offering__section_id"), enrollment__term_id=F("offering__term_id")
            ).values("offering_id").annotate(test_count=Count("test"), note_count=Count("note"), exam_count=Count("exam"))
        }
        for offering in offerings:
            offering.student_count = enrollment_counts.get(offering.section_id, 0)
            offering.missing_components = offering.student_count * 3 - entered.get(offering.pk, 0)
        context["offerings"] = sorted(offerings, key=lambda offering: -offering.missing_components)
    if user.role == Role.PRINCIPAL:
        from .models import Section, Term
        context["review_sections"] = Section.objects.all()
        context["review_term"] = Term.objects.filter(current=True).first()
    return render(request, "portal/dashboard.html", context)


@never_cache
@login_required
def roster(request, pk):
    if request.user.role != Role.TEACHER:
        raise PermissionDenied
    offering = get_object_or_404(Offering.objects.select_related("term","section","subject"),
                                 pk=pk, teachers=request.user, term__current=True)
    query = request.GET.get("q", "").strip()[:150]
    rows = Enrollment.objects.select_related("student").filter(term=offering.term, section=offering.section)
    if query:
        rows = rows.filter(Q(student__first_name__icontains=query) | Q(student__last_name__icontains=query)
                           | Q(student__username__icontains=query))
    template = "partials/roster.html" if request.headers.get("HX-Request") == "true" else "portal/roster.html"
    return render(request, template, {"offering": offering, "rows": rows.order_by("student__last_name"), "q": query})


@never_cache
@login_required
def recovery(request):
    if not (request.user.is_superuser or request.user.role == Role.REGISTRAR):
        raise PermissionDenied
    options = recovery_targets(request.user)
    code = target = None
    if request.method == "POST":
        with transaction.atomic():
            target = get_object_or_404(options, pk=posted_account_id(request))
            code = issue_code(request.user, target)
    return render(request, "portal/recovery.html", {"accounts": options.order_by("username"), "code": code, "target": target})


@never_cache
@login_required
def roles(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    accounts = Account.objects.filter(is_active=True, is_superuser=False).exclude(role__in=[Role.STUDENT, Role.GUARDIAN])
    if request.method == "POST":
        with transaction.atomic():
            target = get_object_or_404(accounts, pk=posted_account_id(request))
            new_role = request.POST.get("role")
            if new_role not in [Role.TEACHER, Role.ADMIN, Role.REGISTRAR, Role.PRINCIPAL,
                                Role.FINANCE, Role.ACADEMIC, Role.OPERATIONS]:
                raise PermissionDenied
            old_role = target.role
            if new_role != old_role:
                target.role = new_role
                target.is_staff = new_role != Role.TEACHER
                target.save(update_fields=["role", "is_staff"])
                AccessCode.objects.filter(account=target).delete()
                AuditEvent.objects.create(actor=request.user, target=target, action=f"Role: {old_role} → {new_role}")
        messages.success(request, "Staff access saved.")
        return redirect("roles")
    return render(request, "portal/roles.html", {"accounts": accounts.order_by("username"),
                  "role_choices": [(key, label) for key, label in Role.choices if key not in [Role.STUDENT, Role.GUARDIAN]]})


def posted_account_id(request):
    value = request.POST.get("account", "")
    if not value.isascii() or not value.isdigit() or len(value) > 18:
        raise PermissionDenied
    return int(value)
