from uuid import uuid4

from django.contrib import admin, messages
from django.contrib.auth.models import Group
from django.db import transaction

from .forms import RegistrationForm
from .models import AccessCode, Account, AuditEvent, Enrollment, Offering, Role, Section, Subject, Term
from . import operations_admin
from . import learning_admin
from . import announcement_admin


def registrar(user):
    return user.is_active and (user.is_superuser or user.role == Role.REGISTRAR)


class SetupAdmin(admin.ModelAdmin):
    def has_module_permission(self, request):
        return registrar(request.user)

    def has_view_permission(self, request, obj=None):
        return registrar(request.user)

    has_add_permission = has_view_permission
    has_change_permission = has_view_permission

    def has_delete_permission(self, request, obj=None):
        return False

    def get_model_perms(self, request):
        return {"add": registrar(request.user), "view": registrar(request.user),
                "change": self.has_change_permission(request), "delete": False}


@admin.register(Account)
class AccountAdmin(SetupAdmin):
    actions = ["deactivate", "reactivate"]

    def has_manage_accounts_permission(self, request):
        return registrar(request.user)

    def change_status(self, request, queryset, active):
        with transaction.atomic():
            for account in queryset.filter(is_staff=False, is_superuser=False).exclude(is_active=active):
                account.is_active = active
                account.save(update_fields=["is_active"])
                AccessCode.objects.filter(account=account).delete()
                AuditEvent.objects.create(actor=request.user, target=account,
                                          action="Account reactivated" if active else "Account deactivated")

    @admin.action(permissions=["manage_accounts"], description="Deactivate selected students or teachers")
    def deactivate(self, request, queryset):
        self.change_status(request, queryset, False)

    @admin.action(permissions=["manage_accounts"], description="Reactivate selected students or teachers")
    def reactivate(self, request, queryset):
        self.change_status(request, queryset, True)

    list_display = ["username", "first_name", "last_name", "role"]
    search_fields = ["username", "first_name", "last_name"]
    readonly_fields = ["username", "first_name", "last_name", "role"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        return qs.filter(role__in=[Role.STUDENT, Role.TEACHER], is_superuser=False, is_staff=False)

    def has_change_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields if obj else []

    def get_fields(self, request, obj=None):
        if obj:
            return self.readonly_fields
        return ["first_name", "last_name", "role", "staff_username", "entry_section", "entry_term"]

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs["form"] = RegistrationForm
        return super().get_form(request, obj, **kwargs)

    def save_model(self, request, obj, form, change):
        obj.set_unusable_password()
        obj.username = uuid4().hex if obj.role == Role.STUDENT else form.cleaned_data["staff_username"]
        super().save_model(request, obj, form, change)
        if obj.role == Role.STUDENT:
            section = form.cleaned_data["entry_section"]
            prefix = f"SHIS/{section.level.upper()}/{section.stream.upper()}/"
            serial = obj.pk
            while Account.objects.filter(username=f"{prefix}{serial:04d}").exists():
                serial += 1
            obj.username = f"{prefix}{serial:04d}"
            obj.save(update_fields=["username"])
            Enrollment.objects.create(student=obj, section=section, term=form.cleaned_data["entry_term"])
        AuditEvent.objects.create(actor=request.user, target=obj, action="Account registered")
        self.message_user(request, f"Login identifier: {obj.username}", messages.SUCCESS)


@admin.register(Enrollment)
class EnrollmentAdmin(SetupAdmin):
    def get_readonly_fields(self, request, obj=None):
        return ("student", "term", "section") if obj else ()


@admin.register(Offering)
class OfferingAdmin(SetupAdmin):
    def get_readonly_fields(self, request, obj=None):
        return ("section", "term", "subject") if obj else ()


for model in (Section, Subject, Term):
    admin.site.register(model, SetupAdmin)


@admin.register(AuditEvent)
class AuditAdmin(admin.ModelAdmin):
    list_display = ["created", "actor", "action", "target"]

    def has_add_permission(self, request, obj=None):
        return False

    has_change_permission = has_add_permission
    has_delete_permission = has_add_permission


admin.site.unregister(Group)
admin.site.site_header = "Standard Height · School setup"
admin.site.site_title = "School setup"
admin.site.site_url = "/portal/"
