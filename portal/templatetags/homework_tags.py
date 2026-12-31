from django import template

register = template.Library()


@register.simple_tag
def unread_homework(user):
    from portal.models import Role
    from portal.homework_views import visible_notices
    if not user.is_authenticated or user.role not in (Role.STUDENT, Role.GUARDIAN):
        return 0
    return visible_notices(user).filter(read_at__isnull=True).count()
