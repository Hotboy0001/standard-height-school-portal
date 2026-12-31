from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (Account, Announcement, AnnouncementContact, AnnouncementDelivery, AnnouncementRead,
                     AnnouncementRevision, AuditEvent, ClassTeacher, Enrollment, Offering, Role, Section, Term)
from .operations import school_today


def publisher(user):
    return user.is_active and (user.is_superuser or user.role in (Role.PRINCIPAL, Role.ADMIN))


def teacher_sections(user, term):
    if not user.is_active or user.role != Role.TEACHER:
        return Section.objects.none()
    return Section.objects.filter(Q(pk__in=Offering.objects.filter(term=term, teachers=user).values("section_id")) |
        Q(pk__in=ClassTeacher.objects.filter(term=term, teacher=user).values("section_id"))).distinct()


def can_target(user, section, term, offering=None):
    if publisher(user):
        return True
    if not section or not term or not term.current or not teacher_sections(user, term).filter(pk=section.pk).exists():
        return False
    return not offering or Offering.objects.filter(pk=offering.pk, section=section, term=term, teachers=user).exists()


def can_edit(user, announcement):
    return publisher(user) or (announcement.creator_id == user.pk and
        can_target(user, announcement.section, announcement.term, announcement.offering))


def recipients(announcement):
    users = Account.objects.filter(is_active=True)
    if not announcement.section_id:
        return users
    section, term = announcement.section_id, announcement.term_id
    students = Enrollment.objects.filter(section_id=section, term_id=term).values("student_id")
    guardians = Account.objects.filter(role=Role.GUARDIAN, guardian_links__revoked_at__isnull=True,
        guardian_links__student_id__in=students).values("pk")
    teachers = Offering.objects.filter(section_id=section, term_id=term).values_list("teachers", flat=True)
    class_teachers = ClassTeacher.objects.filter(section_id=section, term_id=term).values("teacher_id")
    return users.filter(Q(pk__in=students, role=Role.STUDENT) | Q(pk__in=guardians, role=Role.GUARDIAN) |
        Q(pk__in=teachers, role=Role.TEACHER) | Q(pk__in=class_teachers, role=Role.TEACHER)).distinct()


def visible_announcements(user):
    if not user.is_active:
        return Announcement.objects.none()
    sections = Section.objects.none()
    current = Term.objects.filter(current=True).first()
    if current:
        if user.role == Role.STUDENT:
            sections = Section.objects.filter(enrollment__student=user, enrollment__term=current)
        elif user.role == Role.GUARDIAN:
            sections = Section.objects.filter(enrollment__student__role=Role.STUDENT, enrollment__student__is_active=True,
                enrollment__term=current, enrollment__student__student_guardian_links__guardian=user,
                enrollment__student__student_guardian_links__revoked_at__isnull=True).distinct()
        elif user.role == Role.TEACHER:
            sections = teacher_sections(user, current)
    return Announcement.objects.filter(published_revision__isnull=False).filter(
        Q(section__isnull=True) | Q(section__in=sections, term=current)).select_related(
            "published_revision", "section", "term", "offering", "published_revision__author")


def audit(actor, announcement, action):
    AuditEvent.objects.create(actor=actor, target=announcement.creator, action=f"Announcement {announcement.pk}: {action}")


@transaction.atomic
def save_revision(actor, announcement, data, submit):
    announcement = Announcement.objects.select_for_update().get(pk=announcement.pk)
    if not can_edit(actor, announcement):
        raise PermissionDenied
    latest = announcement.revisions.order_by("-number").first()
    if latest and latest.state in [AnnouncementRevision.State.DRAFT, AnnouncementRevision.State.SUBMITTED,
                                   AnnouncementRevision.State.REJECTED]:
        latest.state = AnnouncementRevision.State.SUPERSEDED
        latest.save(update_fields=["state"])
    revision = AnnouncementRevision.objects.create(announcement=announcement, number=latest.number + 1 if latest else 1,
        title=data["title"], body=data["body"], urgent=data["urgent"], expires=data["expires"], author=actor,
        state=AnnouncementRevision.State.SUBMITTED if submit else AnnouncementRevision.State.DRAFT)
    audit(actor, announcement, f"revision {revision.number} {'submitted' if submit else 'saved'}")
    return revision


@transaction.atomic
def approve(actor, revision_pk):
    if not publisher(actor):
        raise PermissionDenied
    revision = AnnouncementRevision.objects.select_related("announcement").get(pk=revision_pk)
    announcement = Announcement.objects.select_for_update().get(pk=revision.announcement_id)
    latest = announcement.revisions.order_by("-number").first()
    if announcement.section_id and not announcement.term.current:
        raise ValidationError("Class announcements must use the current term.")
    if latest.pk != revision.pk or revision.state != AnnouncementRevision.State.SUBMITTED:
        raise ValidationError("Only the latest submitted revision can be approved.")
    if revision.expires < school_today():
        raise ValidationError("The expiry date has passed.")
    revision.state = AnnouncementRevision.State.PUBLISHED
    revision.approved_by = actor
    revision.approved_at = timezone.now()
    revision.save(update_fields=["state", "approved_by", "approved_at"])
    announcement.published_revision = revision
    announcement.save(update_fields=["published_revision"])
    AnnouncementDelivery.objects.bulk_create([
        AnnouncementDelivery(revision=revision, recipient=user, channel=channel)
        for user in recipients(announcement) for channel in AnnouncementDelivery.Channel])
    audit(actor, announcement, f"revision {revision.number} published")
    return revision


@transaction.atomic
def reject(actor, revision_pk):
    if not publisher(actor):
        raise PermissionDenied
    revision = AnnouncementRevision.objects.select_related("announcement").get(pk=revision_pk)
    Announcement.objects.select_for_update().get(pk=revision.announcement_id)
    latest = revision.announcement.revisions.order_by("-number").first()
    if latest.pk != revision.pk or revision.state != AnnouncementRevision.State.SUBMITTED:
        raise ValidationError("Only the latest submitted revision can be returned.")
    revision.state = AnnouncementRevision.State.REJECTED
    revision.save(update_fields=["state"])
    audit(actor, revision.announcement, f"revision {revision.number} returned")
