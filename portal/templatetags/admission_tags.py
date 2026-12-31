from django import template

from portal import admissions

register = template.Library()


@register.simple_tag
def admissions_workspace(user):
    return admissions.can_review(user) or admissions.registrar(user)
