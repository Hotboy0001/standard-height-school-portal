from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import (Account, AdmissionApplication, EmergencyContact, Enrollment, GuardianDetail, Offering,
                     Role, SchemeWeek, StudentProfile, Syllabus)
from .profiles import (ContactForm, GuardianForm, PhotoForm, audit, contact_access, manages, visible_students)


def student_for(user, pk):
    return get_object_or_404(visible_students(user), pk=pk)


def manager(user):
    if not manages(user):
        raise PermissionDenied


def profile_offerings(user, student):
    enrollment = Enrollment.objects.filter(student=student, term__current=True).first()
    offerings = Offering.objects.none()
    if enrollment:
        offerings = Offering.objects.filter(section=enrollment.section, term=enrollment.term)
        if user.role == Role.TEACHER and not user.is_superuser:
            offerings = offerings.filter(teachers=user)
    return offerings.select_related("subject", "section", "term").order_by("subject__name")


@never_cache
@login_required
def index(request):
    if not manages(request.user) and request.user.role != "teacher":
        raise PermissionDenied
    from django.db.models import Q
    q = request.GET.get("q", "").strip()[:100]
    students = visible_students(request.user)
    if q:
        students = students.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(username__icontains=q))
    from django.core.paginator import Paginator
    page = Paginator(students.order_by("last_name", "first_name", "pk"), 40).get_page(request.GET.get("page"))
    return render(request, "profiles/index.html", {"page": page, "q": q})


@never_cache
@login_required
def detail(request, pk):
    student = student_for(request.user, pk)
    profile = StudentProfile.objects.defer("photo").filter(student=student).first()
    can_manage = manages(request.user)
    contacts = guardians = []
    if profile:
        if contact_access(request.user, student):
            contacts = profile.emergency_contacts.all()
        if can_manage:
            guardians = profile.guardian_details.select_related("guardian_link__guardian")
        elif request.user.role == "guardian":
            guardians = profile.guardian_details.filter(guardian_link__guardian=request.user,
                                                        guardian_link__revoked_at__isnull=True)
    if can_manage or contact_access(request.user, student):
        audit(request.user, student, "Student contact profile viewed")
    has_application = can_manage and AdmissionApplication.objects.filter(registered_student=student).exists()
    return render(request, "profiles/detail.html", {"student": student, "profile": profile, "has_photo": bool(profile and profile.photo), "contacts": contacts,
        "guardians": guardians, "can_manage": can_manage, "has_application": has_application,
        "offerings": profile_offerings(request.user, student),
        "published_weeks": SchemeWeek.objects.filter(offering__in=profile_offerings(request.user, student),
            published__isnull=False).select_related("offering__subject"),
        "syllabuses": Syllabus.objects.filter(offering__in=profile_offerings(request.user, student))
            .select_related("offering__subject")})


@never_cache
@login_required
def syllabus(request, pk, syllabus_pk):
    student = student_for(request.user, pk)
    item = get_object_or_404(Syllabus, pk=syllabus_pk, offering__in=profile_offerings(request.user, student))
    audit(request.user, student, f"Student profile syllabus viewed {item.pk}")
    return FileResponse(item.file.open("rb"), content_type="application/pdf", as_attachment=True,
                        filename=f"syllabus-{item.pk}.pdf")


@never_cache
@login_required
def photo(request, pk):
    student = student_for(request.user, pk)
    value = StudentProfile.objects.filter(student=student).values_list("photo", flat=True).first()
    if not value:
        raise Http404
    response = HttpResponse(bytes(value), content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@login_required
def edit_photo(request, pk):
    manager(request.user)
    student = student_for(request.user, pk)
    form = PhotoForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            profile, _ = StudentProfile.objects.get_or_create(student=student)
            if form.cleaned_data["clear"]:
                profile.photo = b""
            elif form.cleaned_data["photo"]:
                profile.photo = form.cleaned_data["photo"]
            profile.updated_by = request.user
            profile.save()
            audit(request.user, student, "Student profile photo updated")
        messages.success(request, "Profile saved.")
        return redirect("student-profile", pk=pk)
    return render(request, "profiles/form.html", {"form": form, "title": f"Profile photo · {student}"})


@never_cache
@login_required
def guardian(request, pk, detail_pk=None):
    manager(request.user)
    student = student_for(request.user, pk)
    profile = get_object_or_404(StudentProfile, student=student)
    instance = get_object_or_404(GuardianDetail, pk=detail_pk, profile=profile) if detail_pk else GuardianDetail(profile=profile)
    form = GuardianForm(request.POST or None, instance=instance, student=student)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            form.save()
            audit(request.user, student, "Student guardian details updated")
        return redirect("student-profile", pk=pk)
    return render(request, "profiles/form.html", {"form": form, "title": f"Guardian details · {student}"})


@never_cache
@login_required
def remove_guardian(request, pk, detail_pk):
    manager(request.user)
    record = get_object_or_404(GuardianDetail, pk=detail_pk, profile__student_id=pk)
    if request.method != "POST":
        raise PermissionDenied
    with transaction.atomic():
        student = record.profile.student
        record.delete()  # The separately verified account link remains managed by the registrar.
        audit(request.user, student, "Student guardian details removed")
    return redirect("student-profile", pk=pk)


@never_cache
@login_required
def contacts(request, pk):
    manager(request.user)
    student = student_for(request.user, pk)
    profile = get_object_or_404(StudentProfile, student=student)
    existing = {c.priority: c for c in profile.emergency_contacts.all()}
    forms_ = [(label, ContactForm(request.POST or None, prefix=str(priority),
                instance=existing.get(priority) or EmergencyContact(profile=profile, priority=priority)))
              for priority, label in [(1, "Primary contact"), (2, "Backup contact")]]
    if request.method == "POST" and all([form.is_valid() for _, form in forms_]):
        with transaction.atomic():
            for _, form in forms_:
                form.save()
            audit(request.user, student, "Student emergency contacts updated")
        return redirect("student-profile", pk=pk)
    return render(request, "profiles/contacts.html", {"forms": forms_, "student": student})


class ImportForm(forms.Form):
    name = forms.CharField(max_length=200)
    relationship = forms.CharField(max_length=80)
    phone = forms.CharField(max_length=30)
    email = forms.EmailField(required=False)
    address = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 2}))
    copy_photo = forms.BooleanField(required=False, label="Copy the admission photo")
    verified = forms.BooleanField(label="I verified these details with the guardian in person.")

    def clean_phone(self):
        from .profiles import phone
        return phone(self.cleaned_data["phone"])


@never_cache
@login_required
def import_admission(request, pk):
    manager(request.user)
    student = student_for(request.user, pk)
    application = get_object_or_404(AdmissionApplication, registered_student=student)
    revision = application.revisions.order_by("-number").first()
    if not revision:
        raise Http404
    data = revision.details
    initial = {"name": data.get("guardian_name", ""), "phone": data.get("guardian_phone", ""),
               "email": data.get("guardian_email", ""), "copy_photo": True}
    form = ImportForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            profile, _ = StudentProfile.objects.get_or_create(student=student)
            values = {k: form.cleaned_data[k] for k in ("name", "relationship", "phone", "email", "address")}
            GuardianDetail.objects.get_or_create(profile=profile, **values)
            if form.cleaned_data["copy_photo"]:
                profile.photo = bytes(revision.photo)
            profile.updated_by = request.user
            profile.save()
            audit(request.user, student, "Verified admission details imported")
        return redirect("student-profile", pk=pk)
    return render(request, "profiles/form.html", {"form": form, "title": f"Review admission details · {student}"})
