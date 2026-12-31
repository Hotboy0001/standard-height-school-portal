from django.core.exceptions import PermissionDenied
from django.http import Http404

from .models import ClassTeacher, ReportHold, ReportRelease, ReportSnapshot, Role
from .presentation import latest_snapshot


def staff_can_view(user, release):
    if not user.is_active:
        return False
    if user.role in (Role.PRINCIPAL, Role.ACADEMIC):
        return True
    return user.role == Role.TEACHER and ClassTeacher.objects.filter(
        teacher=user, section=release.section, term=release.term).exists()


def authorized_snapshot(user, release, student_id):
    from .models import Account
    if not user.is_active:
        raise PermissionDenied
    if user.role == Role.STUDENT:
        if user.pk != student_id:
            raise PermissionDenied
    elif user.role == Role.GUARDIAN:
        from .guardian_views import children
        if not children(user).filter(pk=student_id).exists():
            raise PermissionDenied
    elif not staff_can_view(user, release):
        raise PermissionDenied
    if user.role in (Role.STUDENT, Role.GUARDIAN) and ReportHold.objects.filter(
            student_id=student_id, term=release.term, released__isnull=True).exists():
        raise PermissionDenied("This report is on hold. Please check the fee account.")
    snapshot = latest_snapshot(release, student_id)
    if not snapshot:
        if ReportSnapshot.objects.filter(release=release, student_id=student_id).exists():
            raise PermissionDenied("This report version has been superseded.")
        raise Http404("This report is unavailable or has been superseded.")
    return snapshot


def releases_for(student):
    seen, releases = set(), []
    for release in ReportRelease.objects.filter(reportsnapshot__student=student).select_related(
            "term", "section").order_by("-version", "-published"):
        key = (release.section_id, release.term_id)
        if key not in seen:
            seen.add(key)
            releases.append(release)
    return releases
