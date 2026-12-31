from django import template

register = template.Library()


@register.simple_tag
def unread_announcements(user):
    if not user.is_authenticated:
        return 0
    from portal.announcement_views import unread_count
    return unread_count(user)
