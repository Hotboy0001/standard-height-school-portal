from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import AuditEvent, Role, ScheduleSlot, Syllabus
from .models import ClassTeacher, SchoolHoliday


class AcademicAdmin(admin.ModelAdmin):
    def permitted(self, request):
        return request.user.is_active and (request.user.is_superuser or request.user.role == Role.ACADEMIC)

    def has_module_permission(self, request):
        return self.permitted(request)

    def has_view_permission(self, request, obj=None):
        return self.permitted(request)

    has_add_permission = has_view_permission
    has_change_permission = has_view_permission

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ClassTeacher)
class ClassTeacherAdmin(AcademicAdmin):
    list_display = ["section", "term", "teacher"]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditEvent.objects.create(actor=request.user, target=obj.teacher, action=f"Class teacher assigned {obj.pk}")


@admin.register(SchoolHoliday)
class HolidayAdmin(AcademicAdmin):
    list_display = ["date", "name"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def delete_model(self, request, obj):
        AuditEvent.objects.create(actor=request.user, target=request.user, action=f"School holiday removed {obj.date}")
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for obj in queryset:
            self.delete_model(request, obj)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditEvent.objects.create(actor=request.user, target=request.user, action=f"School holiday saved {obj.date}")


@admin.register(ScheduleSlot)
class ScheduleAdmin(AcademicAdmin):
    list_display = ["offering", "weekday", "start", "end", "room"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Schedule slot saved {obj.pk}")


class SyllabusForm(forms.ModelForm):
    file = forms.FileField(help_text="Upload a PDF up to 5 MB.")

    class Meta:
        model = Syllabus
        fields = ["offering", "file"]

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > 5 * 1024 * 1024 or file.read(5) != b"%PDF-":
            raise ValidationError("Choose a PDF up to 5 MB.")
        file.seek(0)
        return file


@admin.register(Syllabus)
class SyllabusAdmin(AcademicAdmin):
    form = SyllabusForm
    fields = ["offering", "file"]
    list_display = ["offering", "publisher", "published"]

    def save_model(self, request, obj, form, change):
        obj.publisher = request.user
        obj.published = timezone.now()
        super().save_model(request, obj, form, change)
        AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Syllabus published {obj.pk}")
