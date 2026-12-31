import hashlib
import secrets
import time

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import admissions as service
from .admission_forms import AccessForm, ApplicationForm, ContactForm, DecisionForm, IntakeForm, StatusForm
from .admission_models import AdmissionApplication, AdmissionIntake, AdmissionPolicy, AdmissionsAccess
from .models import AuditEvent
from .security import allow_attempt, issue_code


def grant_session(request, application):
    request.session["admission_access"] = {"id": application.pk, "digest": application.code_digest,
                                           "until": int(time.time()) + 1800}


def session_application(request):
    grant = request.session.get("admission_access", {})
    if not isinstance(grant, dict) or grant.get("until", 0) < time.time():
        raise PermissionDenied("Enter your application reference and access code again.")
    application = AdmissionApplication.objects.select_related("intake__section", "intake__term").filter(pk=grant.get("id")).first()
    if not application or not constant_time_compare(application.code_digest, grant.get("digest", "")):
        raise PermissionDenied("Enter your application reference and access code again.")
    return application


def can_view(user, application):
    if service.can_review(user):
        return True
    if not service.registrar(user):
        return False
    return application.status != AdmissionApplication.Status.SUBMITTED or (
        application.events.filter(actor=user, action="submitted").exists())


def limited(request, scope, identifier):
    if not allow_attempt(request, scope, identifier[:100]):
        return HttpResponse("Too many attempts. Try again in ten minutes.", status=429)
    return None


@never_cache
def apply(request, assisted=False):
    if assisted and not service.registrar(request.user):
        raise PermissionDenied
    token = request.POST.get("submission_token", "") if request.method == "POST" else signing.dumps(
        secrets.token_urlsafe(24), salt="admission-submit")
    form = ApplicationForm(request.POST if request.method == "POST" else None, request.FILES or None)
    if request.method == "POST":
        blocked = limited(request, "admission-submit", token)
        if blocked:
            return blocked
        try:
            nonce = signing.loads(token, salt="admission-submit", max_age=7200)
            key = hashlib.sha256(nonce.encode()).hexdigest()
            if AdmissionApplication.objects.filter(submission_key=key).exists():
                form.add_error(None, "This form was already submitted. Use your reference and code to check it.")
            elif form.is_valid():
                application, code = service.submit(form.cleaned_data["intake"], form.details(), form.cleaned_data["photo"], key,
                                                   actor=request.user if assisted else None)
                if not assisted:
                    grant_session(request, application)
                return render(request, "admissions/issued.html", {"application": application, "code": code, "assisted": assisted})
        except signing.BadSignature:
            form.add_error(None, "This form expired. Open a new application form.")
        except ValidationError as exc:
            form.add_error(None, exc)
        except IntegrityError:
            if not AdmissionApplication.objects.filter(submission_key=key).exists():
                raise
            form.add_error(None, "This form was already submitted. Use your reference and code to check it.")
    return render(request, "admissions/form.html", {"form": form, "submission_token": token,
        "title": "Apply for admission", "open_intakes": AdmissionIntake.objects.filter(accepting=True).exists()})


@never_cache
def status_login(request):
    form = StatusForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        blocked = limited(request, "admission-status", request.POST.get("reference", ""))
        if blocked:
            return blocked
        if form.is_valid():
            application = AdmissionApplication.objects.filter(reference=form.cleaned_data["reference"].upper()).first()
            expected = application.code_digest if application else "0" * 64
            if application and constant_time_compare(expected, service.code_hash(form.cleaned_data["code"])):
                grant_session(request, application)
                return redirect("admission-status")
            form.add_error(None, "The reference or access code is incorrect.")
    return render(request, "admissions/form.html", {"form": form, "title": "Check application", "status_login": True})


@never_cache
def status(request):
    if "admission_access" not in request.session:
        return redirect("admission-status-login")
    application = session_application(request)
    latest = application.revisions.defer("photo").order_by("-number").first()
    message = (application.events.exclude(public_message="").order_by("-pk").first()
               if application.status != AdmissionApplication.Status.SUBMITTED else None)
    return render(request, "admissions/status.html", {"application": application, "revision": latest, "message": message})


class RevisionForm(forms.Form):
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)


@never_cache
def correct(request):
    application = session_application(request)
    if application.status != AdmissionApplication.Status.CHANGES:
        raise PermissionDenied
    latest = application.revisions.defer("photo").order_by("-number").first()
    initial = {**latest.details, "intake": application.intake_id}
    form = ApplicationForm(request.POST if request.method == "POST" else None, request.FILES or None,
                           application=application, initial=initial)
    version = RevisionForm(request.POST if request.method == "POST" else None, initial={"revision": latest.number})
    if request.method == "POST" and form.is_valid() and version.is_valid():
        try:
            service.resubmit(application.pk, version.cleaned_data["revision"], form.details(), form.cleaned_data["photo"])
            messages.success(request, "Your corrections were submitted for review.")
            return redirect("admission-status")
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "admissions/form.html", {"form": form, "version": version, "title": "Correct application",
                                                   "open_intakes": True})


@never_cache
@require_POST
def end_access(request):
    request.session.pop("admission_access", None)
    return redirect("admission-status-login")


@never_cache
@login_required
def queue(request):
    if not (service.can_review(request.user) or service.registrar(request.user)):
        raise PermissionDenied
    applications = AdmissionApplication.objects.select_related("intake__section", "intake__term").order_by("-created")
    if not service.can_review(request.user):
        from django.db.models import Q
        applications = applications.filter(~Q(status=AdmissionApplication.Status.SUBMITTED) |
            Q(events__actor=request.user, events__action="submitted")).distinct()
    return render(request, "admissions/queue.html", {"applications": Paginator(applications, 30).get_page(request.GET.get("page")),
        "reviewer": service.can_review(request.user), "registrar": service.registrar(request.user),
        "super_admin": request.user.is_superuser})


@never_cache
@login_required
def detail(request, pk):
    application = get_object_or_404(AdmissionApplication.objects.select_related("intake__section", "intake__term"), pk=pk)
    if not can_view(request.user, application):
        raise PermissionDenied
    latest = application.revisions.defer("photo").order_by("-number").first()
    if request.method == "GET":
        AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Admission application viewed {application.pk}")
    form = DecisionForm(initial={"revision": latest.number})
    if request.method == "POST":
        if not service.can_review(request.user):
            raise PermissionDenied
        form = DecisionForm(request.POST)
        if form.is_valid():
            try:
                service.decide(request.user, pk, form.cleaned_data["revision"], form.cleaned_data["action"], form.cleaned_data["message"])
                messages.success(request, "Decision saved.")
                return redirect("admission-detail", pk=pk)
            except ValidationError as exc:
                form.add_error(None, exc)
    duplicate = service.can_review(request.user) and AdmissionApplication.objects.filter(
        duplicate_key=application.duplicate_key).exclude(pk=pk).exists()
    return render(request, "admissions/detail.html", {"application": application, "revision": latest, "form": form,
        "events": application.events.select_related("actor").order_by("-pk"), "duplicate": duplicate,
        "reviewer": service.can_review(request.user), "registrar": service.registrar(request.user),
        "contact_form": ContactForm(), "show_photo": can_view_photo(request.user, application)})


def can_view_photo(user, application):
    if service.can_review(user):
        return True
    return service.registrar(user) and (application.status in (AdmissionApplication.Status.APPROVED,
        AdmissionApplication.Status.REGISTERED) or application.events.filter(actor=user, action="submitted").exists())


@never_cache
@login_required
@require_POST
def contact(request, pk):
    application = get_object_or_404(AdmissionApplication, pk=pk)
    if not service.registrar(request.user) or not can_view(request.user, application):
        raise PermissionDenied
    form = ContactForm(request.POST)
    if form.is_valid():
        try:
            service.record_contact(request.user, pk, form.cleaned_data["channel"], form.cleaned_data["note"])
            messages.success(request, "Contact recorded.")
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
    else:
        messages.error(request, "Check the contact details.")
    return redirect("admission-detail", pk=pk)


@never_cache
@login_required
def photo(request, pk, number):
    from .admission_models import AdmissionRevision
    application = get_object_or_404(AdmissionApplication, pk=pk)
    if not can_view_photo(request.user, application):
        raise PermissionDenied
    revision = get_object_or_404(AdmissionRevision, application=application, number=number)
    AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Admission photo viewed {application.pk}")
    response = HttpResponse(bytes(revision.photo), content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    return response


class VerifyForm(forms.Form):
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    verified = forms.BooleanField(label="I verified the original documents in person.")


@never_cache
@login_required
def register(request, pk):
    if not service.registrar(request.user):
        raise PermissionDenied
    application = get_object_or_404(AdmissionApplication, pk=pk)
    if application.status != AdmissionApplication.Status.APPROVED:
        raise PermissionDenied
    latest = application.revisions.defer("photo").order_by("-number").first()
    form = VerifyForm(request.POST if request.method == "POST" else None, initial={"revision": latest.number})
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                account = service.register(request.user, pk, form.cleaned_data["revision"], form.cleaned_data["verified"])
                code = issue_code(request.user, account)
            return render(request, "admissions/activation.html", {"account": account, "code": code})
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "admissions/form.html", {"form": form, "title": "Verify and register student", "open_intakes": True})


class ResetForm(forms.Form):
    reference = forms.CharField(max_length=32)
    verified = forms.BooleanField(label="I verified the parent or guardian’s identity in person.")


@never_cache
@login_required
def reset_code(request):
    if not service.registrar(request.user):
        raise PermissionDenied
    form = ResetForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        application = get_object_or_404(AdmissionApplication, reference=form.cleaned_data["reference"].upper())
        code = service.rotate_code(request.user, application.pk)
        return render(request, "admissions/issued.html", {"application": application, "code": code, "reset": True})
    return render(request, "admissions/form.html", {"form": form, "title": "Reset application access code", "open_intakes": True})


class PolicyForm(forms.ModelForm):
    class Meta:
        model = AdmissionPolicy
        fields = ["retention_days"]

    def clean_retention_days(self):
        days = self.cleaned_data["retention_days"]
        if not days or days > 36500:
            raise forms.ValidationError("Enter a retention period in days between 1 and 36500.")
        return days


@never_cache
@login_required
def settings_view(request):
    if not (service.registrar(request.user) or request.user.is_superuser):
        raise PermissionDenied
    intake_form = IntakeForm(request.POST if request.method == "POST" and request.POST.get("mode") == "intake" else None)
    access_form = AccessForm(request.POST if request.method == "POST" and request.POST.get("mode") == "access" else None)
    policy = AdmissionPolicy.objects.filter(pk=1).first() or AdmissionPolicy(pk=1)
    policy_form = PolicyForm(request.POST if request.method == "POST" and request.POST.get("mode") == "policy" else None,
                             instance=policy)
    if request.method == "POST":
        mode = request.POST.get("mode")
        if mode == "intake" and intake_form.is_valid():
            intake_form.save()
            AuditEvent.objects.create(actor=request.user, target=request.user, action="Admission intake created")
        elif mode == "toggle":
            value = request.POST.get("intake", "")
            if not value.isascii() or not value.isdigit() or len(value) > 18:
                raise PermissionDenied
            intake = get_object_or_404(AdmissionIntake, pk=int(value))
            intake.accepting = not intake.accepting
            intake.save(update_fields=["accepting"])
            AuditEvent.objects.create(actor=request.user, target=request.user, action="Admission intake availability changed")
        elif mode == "access" and access_form.is_valid():
            service.set_access(request.user, access_form.cleaned_data["account"], access_form.cleaned_data["active"])
        elif mode == "policy" and policy_form.is_valid():
            service.require_super(request.user)
            policy_form.save()
            AuditEvent.objects.create(actor=request.user, target=request.user, action="Admission retention policy updated")
        elif mode == "purge":
            service.require_super(request.user)
            if request.POST.get("confirm") != "delete":
                raise PermissionDenied
            try:
                count = service.purge_rejected(request.user)
                messages.success(request, f"Deleted {count} eligible rejected applications.")
            except ValidationError as exc:
                messages.error(request, "; ".join(exc.messages))
            return redirect("admission-settings")
        elif mode not in ("intake", "access", "policy"):
            raise PermissionDenied
        else:
            if mode == "access" or mode == "policy":
                service.require_super(request.user)
            return render(request, "admissions/settings.html", {"intake_form": intake_form, "access_form": access_form,
                "policy_form": policy_form, "intakes": AdmissionIntake.objects.select_related("section", "term"),
                "super_admin": request.user.is_superuser, "accesses": AdmissionsAccess.objects.select_related("account")})
        messages.success(request, "Admissions settings saved.")
        return redirect("admission-settings")
    return render(request, "admissions/settings.html", {"intake_form": intake_form, "access_form": access_form,
        "policy_form": policy_form, "intakes": AdmissionIntake.objects.select_related("section", "term"),
        "super_admin": request.user.is_superuser, "accesses": AdmissionsAccess.objects.select_related("account")})
