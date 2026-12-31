from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from portal import homework as service
from portal.models import Account, Enrollment, Homework, HomeworkWork, Offering, ReportRelease, Role


class Command(BaseCommand):
    help = "Prepare fictional SS1 Science homework for the local school demo."

    def handle(self, *args, **options):
        teacher = Account.objects.filter(username="teacher.ada", role=Role.TEACHER, is_active=True).first()
        if not teacher:
            raise CommandError("Prepare the fictional school demo first.")
        offering = Offering.objects.filter(section__level="SS1", section__stream="SCIENCE", term__current=True,
            teachers=teacher, subject__name="Mathematics").select_related("term", "section").first()
        if not offering:
            raise CommandError("Prepare the fictional SS1 Science school demo first.")
        if ReportRelease.objects.filter(section=offering.section, term=offering.term).exists():
            raise CommandError("This class already has published reports. Demo homework was not added.")
        if Homework.objects.filter(offering=offering, title="Demo · Algebra practice").exists():
            self.stdout.write("Demo homework already exists.")
            return
        item = service.create_homework(teacher, offering, "Demo · Algebra practice",
            "Solve 2x + 3 = 11 and show your working.", timezone.now()+timedelta(days=3), 10)
        students = Enrollment.objects.filter(section=offering.section, term=offering.term,
            student__username__startswith="SHIS/SS1/SCIENCE/", student__role=Role.STUDENT).select_related("student").order_by("pk")
        for index, enrollment in enumerate(students[:3]):
            attempt = service.submit(enrollment.student, item, enrollment, "2x = 8, so x = 4.", [], 0)
            work = HomeworkWork.objects.get(homework=item, enrollment=enrollment)
            if index < 2:
                service.grade_work(teacher, item, enrollment, work.revision, attempt.pk, 9-index,
                                   "Good working.", action="publish")
        self.stdout.write("Fictional homework is ready. Other students remain Pending.")
