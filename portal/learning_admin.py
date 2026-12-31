from django.contrib import admin

from .models import AuditEvent, TeacherAvailability, TimetablePeriod
from .operations_admin import AcademicAdmin


@admin.register(TimetablePeriod)
class PeriodAdmin(AcademicAdmin):
    list_display = ["term", "weekday", "start", "end"]
    list_filter = ["term", "weekday"]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Timetable period saved {obj.pk}")


@admin.register(TeacherAvailability)
class AvailabilityAdmin(AcademicAdmin):
    list_display = ["teacher", "period"]
    list_filter = ["period__term"]

    def has_delete_permission(self, request, obj=None):
        return self.permitted(request)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditEvent.objects.create(actor=request.user, target=obj.teacher, action=f"Availability saved {obj.pk}")
