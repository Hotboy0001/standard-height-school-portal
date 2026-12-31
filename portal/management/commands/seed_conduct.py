from django.core.management.base import BaseCommand, CommandError

from portal.conduct import TRAITS, latest_for, save_draft
from portal.models import ClassTeacher, Enrollment, Role, TermConduct


class Command(BaseCommand):
    help = "Add fictional conduct drafts to the existing SS1 Science demo only."

    def handle(self, *args, **options):
        assignment = ClassTeacher.objects.filter(teacher__username="teacher.ada", teacher__role=Role.TEACHER,
            section__level="SS1", section__stream="SCIENCE", term__name="2026/27 · First term").first()
        if not assignment:
            raise CommandError("Run the fictional school and attendance seeds first.")
        count = 0
        for i, enrollment in enumerate(Enrollment.objects.filter(section=assignment.section,
                term=assignment.term, student__username__startswith="SHIS/SS1/SCIENCE/").order_by("pk")):
            if TermConduct.objects.filter(enrollment=enrollment).exists() or latest_for(enrollment):
                continue
            ratings = {key: 3 + (i + j) % 3 for j, (key, _) in enumerate(TRAITS)}
            save_draft(assignment.teacher, enrollment, ratings, "Demo: participates well and works respectfully with peers.", 0)
            count += 1
        self.stdout.write(f"Created {count} fictional conduct drafts. Existing reports and drafts were left unchanged.")
