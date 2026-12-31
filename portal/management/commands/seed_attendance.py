from datetime import timedelta, time

from django.core.management.base import BaseCommand
from django.db import transaction

from portal.attendance import save_attendance
from portal.models import Account, AttendanceEntry, ClassTeacher, Enrollment, SchoolHoliday, Term
from portal.operations import school_today


class Command(BaseCommand):
    help = "Assign fictional class teachers and create a sample attendance register."

    @transaction.atomic
    def handle(self, *args, **options):
        term = Term.objects.get(current=True)
        teachers = list(Account.objects.filter(username__in=["teacher.ada", "teacher.tomi"], role="teacher").order_by("username"))
        if len(teachers) != 2:
            raise ValueError("Run seed_school first and retain the demo teachers.")
        sections = Enrollment.objects.filter(term=term, student__username__startswith="SHIS/").values_list("section_id", flat=True).distinct()
        for index, section_id in enumerate(sections):
            ClassTeacher.objects.get_or_create(section_id=section_id, term=term, defaults={"teacher": teachers[index % 2]})
        day = school_today() - timedelta(days=1)
        while day.weekday() >= 5 or SchoolHoliday.objects.filter(date=day).exists():
            day -= timedelta(days=1)
        assignment = ClassTeacher.objects.filter(section__level="SS1", section__stream="SCIENCE", term=term).first()
        if assignment and assignment.teacher.role == "teacher":
            students = Enrollment.objects.filter(section=assignment.section, term=term,
                                                 student__username__startswith="SHIS/").order_by("pk")[:8]
            for index, student in enumerate(students):
                if AttendanceEntry.objects.filter(enrollment=student, date=day).exists():
                    continue
                status = ["present", "absent", "late", "pending"][index % 4]
                save_attendance(assignment.teacher, student, day, status, time(8, 10) if status == "late" else None,
                                "Medical appointment" if status == "pending" else "", "", 0)
        self.stdout.write(f"Fictional class teacher assignments and sample register for {day} are ready.")
