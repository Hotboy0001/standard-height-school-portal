import hashlib
import io
import json
import re
import zipfile
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import PurePosixPath

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from .models import (Account, AuditEvent, Enrollment, Homework, HomeworkAttempt, HomeworkFile, HomeworkGrade,
                     HomeworkNote, HomeworkNotice, HomeworkRevision, HomeworkWork, Offering, Role, Score)

MAX_BYTES = 5 * 1024 * 1024
EXTENSIONS = {"jpg", "jpeg", "png", "pdf", "docx"}


def teacher_for(user, offering):
    return user.is_active and user.role == Role.TEACHER and offering.teachers.filter(pk=user.pk).exists()


def require_teacher(user, offering):
    if not teacher_for(user, offering):
        raise PermissionDenied


def require_enrollment(enrollment, offering):
    if enrollment.section_id != offering.section_id or enrollment.term_id != offering.term_id:
        raise PermissionDenied


def mark_value(value, maximum):
    try:
        value = Decimal(str(value))
        if not value.is_finite() or value < 0 or value > maximum or value * 2 != (value * 2).to_integral_value():
            raise ValueError
    except (ValueError, ArithmeticError):
        raise ValidationError("Enter whole or half marks within the available marks.")
    return value


def validate_uploads(files):
    if len(files) > 5 or sum(f.size for f in files) > MAX_BYTES:
        raise ValidationError("Upload up to five files totaling 5 MB.")
    validated = []
    for f in files:
        name = re.sub(r"[\x00-\x1f\x7f]", "", PurePosixPath(f.name.replace("\\", "/")).name)
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if not name or len(name) > 160 or ext not in EXTENSIONS or not f.size:
            raise ValidationError("Use JPG, PNG, PDF or DOCX files with names up to 160 characters.")
        try:
            f.seek(0)
            if ext in {"jpg", "jpeg", "png"}:
                with Image.open(io.BytesIO(f.read())) as image:
                    if image.format != ("PNG" if ext == "png" else "JPEG") or image.width * image.height > 12_000_000:
                        raise ValueError
                    image.verify()
            elif ext == "pdf":
                header = f.read(5)
                f.seek(max(0, f.size - 2048))
                if header != b"%PDF-" or b"%%EOF" not in f.read():
                    raise ValueError
            else:
                with zipfile.ZipFile(f) as archive:
                    items = archive.infolist()
                    names = {i.filename for i in items}
                    if (len(items) > 2000 or sum(i.file_size for i in items) > 25 * 1024 * 1024 or
                        not {"[Content_Types].xml", "word/document.xml"}.issubset(names) or
                        any(i.flag_bits & 1 or ".." in PurePosixPath(i.filename).parts or
                            "vbaproject" in i.filename.lower() for i in items)):
                        raise ValueError
        except (ValueError, OSError, SyntaxError, OverflowError, UnidentifiedImageError, Image.DecompressionBombError, zipfile.BadZipFile):
            raise ValidationError(f"{name} does not match a supported file format.")
        finally:
            f.seek(0)
        validated.append((f, name, ext))
    return validated


def audience(homework, student_id=None):
    offering = homework.offering
    enrollments = Enrollment.objects.filter(section_id=offering.section_id, term_id=offering.term_id,
        student__is_active=True, student__role=Role.STUDENT)
    if student_id:
        enrollments = enrollments.filter(student_id=student_id)
    students = enrollments.values("student_id")
    parents = Account.objects.filter(role=Role.GUARDIAN, is_active=True,
        guardian_links__revoked_at__isnull=True, guardian_links__student_id__in=students)
    return set(students.values_list("student_id", flat=True)) | set(parents.values_list("pk", flat=True))


def notify(homework, key, message, student_id=None, available=None):
    for uid in audience(homework, student_id):
        HomeworkNotice.objects.get_or_create(recipient_id=uid, key=key,
            defaults={"homework": homework, "message": message, "available": available or timezone.now()})


def record_revision(item, actor):
    HomeworkRevision.objects.create(homework=item, number=item.revision, actor=actor, data={
        "title": item.title, "instructions": item.instructions, "due": item.due.isoformat(),
        "possible": str(item.possible)})


@transaction.atomic
def create_homework(actor, offering, title, instructions, due, possible):
    require_teacher(actor, offering)
    if not offering.term.current:
        raise ValidationError("Create homework in the current term.")
    possible = mark_value(possible, Decimal("99999.9"))
    if possible <= 0 or not title.strip() or len(title.strip()) > 160 or not instructions.strip() or len(instructions) > 5000:
        raise ValidationError("Enter a title, instructions and positive possible marks.")
    if timezone.is_naive(due) or due <= timezone.now():
        raise ValidationError("Choose a future deadline with a time zone.")
    item = Homework.objects.create(offering=offering, title=title.strip(), instructions=instructions.strip(),
        due=due, possible=possible, author=actor)
    record_revision(item, actor)
    notify(item, f"new:{item.pk}", "New homework")
    notify(item, f"deadline:{item.pk}", "Homework deadline approaching", available=max(timezone.now(), due-timedelta(hours=24)))
    AuditEvent.objects.create(actor=actor, target=actor, action=f"Homework {item.pk} published")
    return item


@transaction.atomic
def edit_homework(actor, pk, expected, title, instructions, due):
    item = Homework.objects.select_for_update().select_related("offering").get(pk=pk)
    require_teacher(actor, item.offering)
    if item.revision != expected:
        raise ValidationError("Homework changed. Reload before editing.")
    if (not title.strip() or len(title.strip()) > 160 or not instructions.strip() or len(instructions) > 5000
            or timezone.is_naive(due) or due <= timezone.now()):
        raise ValidationError("Enter a title, instructions and a future deadline.")
    item.title, item.instructions, item.due = title.strip(), instructions.strip(), due
    item.revision += 1
    item.save()
    record_revision(item, actor)
    notify(item, f"edit:{item.pk}:{item.revision}", "Homework updated")
    HomeworkNotice.objects.filter(homework=item, key=f"deadline:{item.pk}").update(
        available=max(timezone.now(), due-timedelta(hours=24)), read_at=None)
    AuditEvent.objects.create(actor=actor, target=actor, action=f"Homework {item.pk} updated")
    return item


def work_for(homework, enrollment):
    require_enrollment(enrollment, homework.offering)
    return HomeworkWork.objects.select_for_update().get_or_create(homework=homework, enrollment=enrollment)[0]


@transaction.atomic
def submit(actor, homework, enrollment, text, files, expected):
    require_enrollment(enrollment, homework.offering)
    if not actor.is_active or actor.role != Role.STUDENT or actor.pk != enrollment.student_id:
        raise PermissionDenied
    text = text.strip()
    if len(text) > 10000 or not (text or files):
        raise ValidationError("Enter an answer or attach a file.")
    uploads = validate_uploads(files)
    work = work_for(homework, enrollment)
    attempts = work.attempts.count()
    if work.revision != expected or (attempts and not work.allow_attempt):
        raise ValidationError("This work changed or another attempt is not open.")
    attempt = HomeworkAttempt.objects.create(work=work, number=attempts+1, text=text,
        late=timezone.now() > homework.due)
    saved = []
    try:
        for f, name, ext in uploads:
            record = HomeworkFile(attempt=attempt, name=name, size=f.size)
            record.file.save(f"upload.{ext}", f, save=False)
            saved.append(record.file.name)
            record.save()
        work.allow_attempt = False
        work.revision += 1
        work.save(update_fields=["allow_attempt", "revision"])
        AuditEvent.objects.create(actor=actor, target=actor, action=f"Homework {homework.pk} submitted")
    except Exception:
        for name in saved:
            HomeworkFile._meta.get_field("file").storage.delete(name)
        raise
    return attempt


@transaction.atomic
def open_attempt(actor, homework, enrollment, expected):
    require_teacher(actor, homework.offering)
    work = work_for(homework, enrollment)
    if work.revision != expected or not work.attempts.exists() or work.allow_attempt:
        raise ValidationError("Reload the work before opening another attempt.")
    work.allow_attempt = True
    work.revision += 1
    work.save(update_fields=["allow_attempt", "revision"])
    AuditEvent.objects.create(actor=actor, target=enrollment.student, action=f"Homework {homework.pk} attempt opened")


@transaction.atomic
def grade_work(actor, homework, enrollment, expected, attempt_id, score, feedback, reason="", action="draft"):
    require_teacher(actor, homework.offering)
    work = work_for(homework, enrollment)
    if work.revision != expected:
        raise ValidationError("The work changed. Reload before grading.")
    if action not in {"draft", "publish", "missing"}:
        raise ValidationError("Choose a grading action.")
    if action == "missing":
        if work.attempts.exists():
            raise ValidationError("A submission exists. Grade the attempt instead.")
        attempt, score, feedback = None, Decimal("0"), ""
    else:
        attempt = work.attempts.filter(pk=attempt_id).first()
        if not attempt:
            raise ValidationError("Choose an existing submission attempt.")
        score = mark_value(score, homework.possible)
    if len(feedback) > 2000 or len(reason) > 300:
        raise ValidationError("Feedback or reason is too long.")
    previous = work.grades.order_by("-number").first()
    if action != "draft":
        if work.grades.filter(attempt=attempt).exists() and not reason.strip():
            raise ValidationError("Give a reason for correcting a published grade.")
        grade = HomeworkGrade.objects.create(work=work, attempt=attempt, score=score, feedback=feedback.strip(),
            reason=reason.strip(), actor=actor, number=(previous.number if previous else 0)+1)
        notify(homework, f"grade:{grade.pk}", "Homework grade published", enrollment.student_id)
        work.draft_attempt = None
        work.draft_score = None
        work.draft_feedback = ""
        AuditEvent.objects.create(actor=actor, target=enrollment.student, action=f"Homework grade {grade.pk} published")
    else:
        work.draft_attempt, work.draft_score, work.draft_feedback = attempt, score, feedback.strip()
    work.revision += 1
    work.save()
    return work


def note_states(enrollments, offerings):
    """Calculate all current proposals in batches. Published grades are immutable."""
    assignments = {}
    for item in Homework.objects.filter(offering__in=offerings).order_by("pk"):
        assignments.setdefault(item.offering_id, []).append(item)
    if not assignments:
        return {}
    works = {(w.homework_id, w.enrollment_id): w for w in HomeworkWork.objects.filter(
        homework_id__in=[h.pk for group in assignments.values() for h in group], enrollment__in=enrollments)}
    grades = {}
    for g in HomeworkGrade.objects.filter(work__in=works.values()).order_by("work_id", "-attempt__number", "-number"):
        grades.setdefault(g.work_id, g)
    latest_attempts = {}
    for attempt in HomeworkAttempt.objects.filter(work__in=works.values()).order_by("work_id", "-number"):
        latest_attempts.setdefault(attempt.work_id, attempt.pk)
    confirmations = {}
    for n in HomeworkNote.objects.filter(enrollment__in=enrollments, offering__in=offerings).order_by("-pk"):
        confirmations.setdefault((n.enrollment_id, n.offering_id), n)
    states = {}
    for enrollment in enrollments:
        for offering in offerings:
            items = assignments.get(offering.pk, [])
            if not items or enrollment.section_id != offering.section_id or enrollment.term_id != offering.term_id:
                continue
            rows, payload = [], []
            earned, possible, complete = Decimal("0"), Decimal("0"), True
            for item in items:
                work = works.get((item.pk, enrollment.pk))
                grade = grades.get(work.pk) if work else None
                latest_attempt = latest_attempts.get(work.pk) if work else None
                resolved = bool(grade and (not latest_attempt or grade.attempt_id == latest_attempt))
                payload.append([item.pk, str(item.possible), latest_attempt, grade.pk if grade else None,
                                str(grade.score) if grade else None])
                rows.append({"title": item.title, "possible": str(item.possible),
                             "score": str(grade.score) if resolved else None})
                possible += item.possible
                if resolved:
                    earned += grade.score
                else:
                    complete = False
            fingerprint = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
            value = ((earned * 10 / possible * 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP) / 2
                     if complete and possible else None)
            confirmation = confirmations.get((enrollment.pk, offering.pk))
            states[enrollment.pk, offering.pk] = {"rows": rows, "complete": complete,
                "score": str(value.quantize(Decimal("0.1"))) if value is not None else None,
                "fingerprint": fingerprint, "confirmed": bool(confirmation and confirmation.fingerprint == fingerprint)}
    return states


def note_state(enrollment, offering):
    return note_states([enrollment], [offering]).get((enrollment.pk, offering.pk))


def note_ready(state, score):
    return bool(state and state["complete"] and state["confirmed"] and score and
                score.note is not None and score.note == Decimal(state["score"]))


@transaction.atomic
def confirm_note(actor, enrollment, offering, expected, reason=""):
    from .models import ReportRelease
    from .report_views import save_mark
    require_teacher(actor, offering)
    require_enrollment(enrollment, offering)
    state = note_state(enrollment, offering)
    if not state or not state["complete"] or state["fingerprint"] != expected:
        raise ValidationError("Homework changed or is pending. Reload the calculation.")
    if state["confirmed"]:
        raise ValidationError("This calculation is already confirmed.")
    if ReportRelease.objects.filter(section_id=enrollment.section_id, term_id=enrollment.term_id).exists() and not reason.strip():
        raise ValidationError("Give a reason for correcting published term marks.")
    if len(reason) > 300:
        raise ValidationError("The reason is too long.")
    old = Score.objects.filter(enrollment=enrollment, offering=offering).first()
    save_mark(actor, enrollment, offering, {"test": old.test if old else None, "exam": old.exam if old else None,
        "note": Decimal(state["score"]), "reason": reason.strip() or "Homework Note confirmed"}, from_homework=True)
    HomeworkNote.objects.create(enrollment=enrollment, offering=offering, score=state["score"],
        fingerprint=state["fingerprint"], actor=actor)
