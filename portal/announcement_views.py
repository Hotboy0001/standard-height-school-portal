from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import announcements as service
from .models import Announcement, AnnouncementRead, AnnouncementRevision, Offering, Role, Section, Term
from .operations import school_today


class TargetForm(forms.Form):
    whole_school = forms.BooleanField(required=False, label="Whole school")
    section = forms.ModelChoiceField(queryset=Section.objects.none(), required=False, label="Class")
    offering = forms.ModelChoiceField(queryset=Offering.objects.none(), required=False, label="Subject assignment")

    def __init__(self, user, term, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user, self.term = user, term
        self.fields["section"].queryset = Section.objects.all() if service.publisher(user) else service.teacher_sections(user, term)
        offerings = Offering.objects.filter(term=term).select_related("section", "subject", "term")
        self.fields["offering"].queryset = offerings if service.publisher(user) else offerings.filter(teachers=user)
        self.fields["whole_school"].disabled = not service.publisher(user)

    def clean(self):
        data = super().clean()
        whole, section, offering = data.get("whole_school"), data.get("section"), data.get("offering")
        if whole and (section or offering):
            raise forms.ValidationError("Choose the whole school or a class, then clear the other fields.")
        if not whole and (not section or not self.term):
            raise forms.ValidationError("Choose a class in the current term.")
        if offering and (not section or offering.section_id != section.pk):
            self.add_error("offering", "Choose a subject for the selected class.")
        if not whole and section and not service.can_target(self.user, section, self.term, offering):
            raise forms.ValidationError("You are not assigned to this class or subject.")
        return data


class RevisionForm(forms.Form):
    title = forms.CharField(max_length=160)
    body = forms.CharField(max_length=5000, widget=forms.Textarea)
    urgent = forms.BooleanField(required=False)
    expires = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    def clean_title(self):
        title = self.cleaned_data["title"]
        if "\n" in title or "\r" in title:
            raise forms.ValidationError("Use a single line for the title.")
        return title

    def clean_expires(self):
        value = self.cleaned_data["expires"]
        if value < school_today():
            raise forms.ValidationError("Expiry must be today or later.")
        return value


def feed_rows(user, history=False):
    query = service.visible_announcements(user)
    if not history:
        query = query.filter(published_revision__expires__gte=school_today())
    reads = AnnouncementRead.objects.filter(user=user, revision_id=OuterRef("published_revision_id"))
    return query.annotate(read=Exists(reads)).order_by("-published_revision__urgent", "-published_revision__approved_at")


def unread_count(user):
    return feed_rows(user).filter(read=False).count()


@never_cache
@login_required
def feed(request):
    history = request.GET.get("history") == "1"
    return render(request, "announcements/feed.html", {"items": feed_rows(request.user, history),
        "history": history, "can_manage": service.publisher(request.user) or request.user.role == Role.TEACHER})


@never_cache
@login_required
@require_POST
def mark_read(request, pk):
    item = get_object_or_404(feed_rows(request.user, history=True), pk=pk)
    AnnouncementRead.objects.get_or_create(user=request.user, revision=item.published_revision)
    return redirect("announcement-feed")


@never_cache
@login_required
def manage(request):
    if service.publisher(request.user):
        items = Announcement.objects.all()
    elif request.user.role == Role.TEACHER:
        own = Announcement.objects.filter(creator=request.user).select_related("section", "term", "offering")
        items = Announcement.objects.filter(pk__in=[item.pk for item in own if service.can_edit(request.user, item)])
    else:
        raise PermissionDenied
    items = items.select_related("section", "term", "published_revision").prefetch_related("revisions").order_by("-created")
    rows = [{"item": item, "latest": max(item.revisions.all(), key=lambda r: r.number, default=None)} for item in items]
    return render(request, "announcements/manage.html", {"rows": rows, "publisher": service.publisher(request.user)})


@never_cache
@login_required
def create(request):
    if not (service.publisher(request.user) or request.user.role == Role.TEACHER):
        raise PermissionDenied
    term = Term.objects.filter(current=True).first()
    data = request.POST if request.method == "POST" else None
    target = TargetForm(request.user, term, data)
    form = RevisionForm(data)
    if request.method == "POST" and target.is_valid() and form.is_valid():
        with transaction.atomic():
            section = target.cleaned_data.get("section")
            item = Announcement.objects.create(creator=request.user, section=section,
                term=term if section else None, offering=target.cleaned_data.get("offering"))
            service.save_revision(request.user, item, form.cleaned_data, request.POST.get("action") == "submit")
        messages.success(request, "Announcement saved.")
        return redirect("announcement-manage")
    return render(request, "announcements/form.html", {"target": target, "form": form, "term": term})


@never_cache
@login_required
def edit(request, pk):
    item = get_object_or_404(Announcement.objects.select_related("section", "term", "offering"), pk=pk)
    if not service.can_edit(request.user, item):
        raise PermissionDenied
    latest = item.revisions.order_by("-number").first()
    initial = {key: getattr(latest, key) for key in ("title", "body", "urgent", "expires")} if latest else {}
    form = RevisionForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        service.save_revision(request.user, item, form.cleaned_data, request.POST.get("action") == "submit")
        messages.success(request, "Revision saved.")
        return redirect("announcement-manage")
    return render(request, "announcements/form.html", {"form": form, "item": item})


@never_cache
@login_required
def review(request, pk):
    if not service.publisher(request.user):
        raise PermissionDenied
    revision = get_object_or_404(AnnouncementRevision.objects.select_related("announcement__section", "author"), pk=pk)
    return render(request, "announcements/review.html", {"revision": revision})


@never_cache
@login_required
@require_POST
def decide(request, pk):
    if not service.publisher(request.user):
        raise PermissionDenied
    get_object_or_404(AnnouncementRevision, pk=pk)
    try:
        if request.POST.get("action") == "approve":
            service.approve(request.user, pk)
        elif request.POST.get("action") == "reject":
            service.reject(request.user, pk)
        else:
            raise PermissionDenied
        messages.success(request, "Review saved.")
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    return redirect("announcement-manage")
