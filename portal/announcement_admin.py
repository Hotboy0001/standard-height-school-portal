import re

from django import forms
from django.contrib import admin

from .models import AnnouncementContact, AnnouncementDelivery, AuditEvent, Role


class ContactForm(forms.ModelForm):
    class Meta:
        model = AnnouncementContact
        fields = ["user", "email", "email_verified", "email_opt_in", "whatsapp", "whatsapp_verified", "whatsapp_opt_in"]

    def clean_whatsapp(self):
        value = self.cleaned_data["whatsapp"].strip()
        if value and not re.fullmatch(r"\+[1-9]\d{7,14}", value):
            raise forms.ValidationError("Enter an international number starting with + and the country code.")
        return value

    def clean(self):
        data = super().clean()
        if (data.get("email_verified") or data.get("email_opt_in")) and not data.get("email"):
            self.add_error("email", "Enter an email address first.")
        if (data.get("whatsapp_verified") or data.get("whatsapp_opt_in")) and not data.get("whatsapp"):
            self.add_error("whatsapp", "Enter a number first.")
        return data


@admin.register(AnnouncementContact)
class ContactAdmin(admin.ModelAdmin):
    form = ContactForm
    list_display = ["user", "email_verified", "email_opt_in", "whatsapp_verified", "whatsapp_opt_in"]
    search_fields = ["user__username"]

    def permitted(self, request):
        return request.user.is_active and (request.user.is_superuser or request.user.role == Role.REGISTRAR)

    def has_module_permission(self, request):
        return self.permitted(request)

    def has_view_permission(self, request, obj=None):
        return self.permitted(request)

    has_add_permission = has_view_permission
    has_change_permission = has_view_permission

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if change:
            from .models import CalendarPreference
            previous = AnnouncementContact.objects.get(pk=obj.pk)
            if previous.email != obj.email or not obj.email_verified:
                CalendarPreference.objects.filter(user_id=previous.user_id).update(email_opt_in=False)
            if previous.whatsapp != obj.whatsapp or not obj.whatsapp_verified:
                CalendarPreference.objects.filter(user_id=previous.user_id).update(whatsapp_opt_in=False)
        obj.verified_by = request.user
        super().save_model(request, obj, form, change)
        AuditEvent.objects.create(actor=request.user, target=obj.user, action="Announcement contact verified or updated")


@admin.register(AnnouncementDelivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = ["revision", "recipient", "channel", "state", "attempts"]
    list_filter = ["channel", "state"]

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
