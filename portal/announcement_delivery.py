import json
import re
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from .announcements import recipients
from .models import AnnouncementContact, AnnouncementDelivery as Delivery
from .operations import school_today


def secure_origin():
    origin = getattr(settings, "ANNOUNCEMENT_SITE_URL", "").rstrip("/")
    parsed = urlparse(origin)
    return origin if parsed.scheme == "https" and parsed.netloc and not parsed.username and not parsed.query and not parsed.fragment else ""


def channel_ready(channel, contact):
    if not contact or not secure_origin():
        return False
    if channel == Delivery.Channel.EMAIL:
        return bool(getattr(settings, "ANNOUNCEMENT_EMAIL_ENABLED", False)
            and getattr(settings, "ANNOUNCEMENT_EMAIL_ZERO_COST_VERIFIED", False)
            and getattr(settings, "EMAIL_HOST", "") and getattr(settings, "DEFAULT_FROM_EMAIL", "")
            and contact.email and contact.email_verified and contact.email_opt_in and contact.verified_by_id)
    if channel == Delivery.Channel.WHATSAPP:
        # A school operator must verify the exact template and destination market before enabling.
        try:
            valid_until = date.fromisoformat(getattr(settings, "ANNOUNCEMENT_WHATSAPP_VERIFIED_UNTIL", ""))
        except ValueError:
            return False
        market = getattr(settings, "ANNOUNCEMENT_WHATSAPP_FREE_PREFIX", "")
        return bool(getattr(settings, "ANNOUNCEMENT_WHATSAPP_ENABLED", False)
            and valid_until >= school_today() and re.fullmatch(r"\+[1-9]\d{7,14}", contact.whatsapp or "")
            and re.fullmatch(r"\+[1-9]\d{0,2}", market) and contact.whatsapp.startswith(market)
            and getattr(settings, "ANNOUNCEMENT_WHATSAPP_VERIFIED_TEMPLATE", "") == getattr(settings, "ANNOUNCEMENT_WHATSAPP_TEMPLATE", "")
            and getattr(settings, "ANNOUNCEMENT_WHATSAPP_TOKEN", "")
            and getattr(settings, "ANNOUNCEMENT_WHATSAPP_PHONE_ID", "").isdigit()
            and re.fullmatch(r"v\d+\.\d+", getattr(settings, "ANNOUNCEMENT_WHATSAPP_API_VERSION", ""))
            and re.fullmatch(r"[a-z0-9_]+", getattr(settings, "ANNOUNCEMENT_WHATSAPP_TEMPLATE", ""))
            and contact.whatsapp_verified and contact.whatsapp_opt_in and contact.verified_by_id)
    return False


def send_email(delivery, contact):
    revision = delivery.revision
    link = secure_origin() + "/portal/announcements/"
    send_mail("School announcement: " + revision.title, revision.body + "\n\nView in the portal: " + link,
        settings.DEFAULT_FROM_EMAIL, [contact.email], fail_silently=False)


def send_whatsapp(delivery, contact):
    # The approved template must accept title and short excerpt as body parameters.
    payload = {"messaging_product": "whatsapp", "to": contact.whatsapp.lstrip("+"), "type": "template",
        "template": {"name": settings.ANNOUNCEMENT_WHATSAPP_TEMPLATE,
            "language": {"code": getattr(settings, "ANNOUNCEMENT_WHATSAPP_LANGUAGE", "en")},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": delivery.revision.title},
                {"type": "text", "text": " ".join(delivery.revision.body.split())[:700]}]}]}}
    url = f"https://graph.facebook.com/{settings.ANNOUNCEMENT_WHATSAPP_API_VERSION}/{settings.ANNOUNCEMENT_WHATSAPP_PHONE_ID}/messages"
    request = Request(url, data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": "Bearer " + settings.ANNOUNCEMENT_WHATSAPP_TOKEN, "Content-Type": "application/json"})
    with urlopen(request, timeout=15) as response:
        result = json.load(response)
        if not result.get("messages"):
            raise ValueError("No acceptance receipt")


def process_delivery(pk):
    # Claim before network I/O. An interrupted send remains in SENDING for manual review.
    now = timezone.now()
    claimed = Delivery.objects.filter(pk=pk, state__in=[Delivery.State.PENDING, Delivery.State.DISABLED],
        next_attempt__lte=now, attempts__lt=3).update(state=Delivery.State.SENDING, updated=now)
    if not claimed:
        return
    delivery = Delivery.objects.select_related("revision__announcement", "recipient").get(pk=pk)
    revision = delivery.revision
    contact = AnnouncementContact.objects.filter(user=delivery.recipient).first()
    eligible = (revision.announcement.published_revision_id == revision.pk and revision.expires >= school_today()
        and recipients(revision.announcement).filter(pk=delivery.recipient_id).exists())
    if not eligible or not channel_ready(delivery.channel, contact):
        Delivery.objects.filter(pk=pk).update(state=Delivery.State.DISABLED)
        return
    Delivery.objects.filter(pk=pk).update(attempts=delivery.attempts + 1)
    try:
        (send_email if delivery.channel == Delivery.Channel.EMAIL else send_whatsapp)(delivery, contact)
    except HTTPError as exc:
        if exc.code == 429 and delivery.attempts < 2:
            Delivery.objects.filter(pk=pk).update(state=Delivery.State.PENDING, next_attempt=now + timedelta(minutes=5))
        else:
            Delivery.objects.filter(pk=pk).update(state=Delivery.State.FAILED)
    except (OSError, URLError, ValueError):
        # The provider may have accepted the message. Avoid automatic duplicate sends.
        Delivery.objects.filter(pk=pk).update(state=Delivery.State.UNKNOWN)
    else:
        Delivery.objects.filter(pk=pk).update(state=Delivery.State.SENT)
