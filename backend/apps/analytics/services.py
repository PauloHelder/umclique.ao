"""Analytics & Reporting services (Sprint 11)."""

from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from apps.crm.models import Contact, Lead, Task
from apps.marketing.models import Campaign, CampaignRecipient
from apps.tenants.context import tenant_context
from apps.whatsapp.models import Conversation, Message
from apps.appointments.models import Appointment


def _date_range(date_from=None, date_to=None):
    now = timezone.now()
    end = date_to or now
    start = date_from or (end - timedelta(days=30))
    return start, end


def overview(*, tenant, date_from=None, date_to=None) -> dict:
    start, end = _date_range(date_from, date_to)
    with tenant_context(tenant):
        return {
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "contacts_total": Contact.objects.count(),
            "leads_total": Lead.objects.count(),
            "leads_converted": Lead.objects.filter(status=Lead.Status.CONVERTED).count(),
            "leads_lost": Lead.objects.filter(status=Lead.Status.LOST).count(),
            "conversations_open": Conversation.objects.filter(status=Conversation.Status.OPEN).count(),
            "messages_in_period": Message.objects.filter(created_at__gte=start, created_at__lte=end).count(),
            "appointments_in_period": Appointment.objects.filter(start_at__gte=start, start_at__lte=end).count(),
            "campaigns_sent": Campaign.objects.filter(status=Campaign.Status.SENT).count(),
        }


def attendance_report(*, tenant, date_from=None, date_to=None) -> dict:
    start, end = _date_range(date_from, date_to)
    with tenant_context(tenant):
        by_status = list(Conversation.objects.values("status").annotate(total=Count("id")).order_by("status"))
        by_agent = list(
            Message.objects.filter(created_at__gte=start, created_at__lte=end, direction=Message.Direction.OUTBOUND, sender__isnull=False)
            .values("sender__id", "sender__full_name")
            .annotate(total=Count("id"))
            .order_by("-total")
        )
        return {
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "conversations_by_status": by_status,
            "outbound_messages_by_agent": [
                {"user_id": row["sender__id"], "name": row["sender__full_name"], "total": row["total"]} for row in by_agent
            ],
            "unread_conversations": Conversation.objects.filter(is_unread=True).count(),
        }


def commercial_report(*, tenant, date_from=None, date_to=None) -> dict:
    start, end = _date_range(date_from, date_to)
    with tenant_context(tenant):
        leads = Lead.objects.filter(created_at__gte=start, created_at__lte=end)
        won = leads.filter(status=Lead.Status.CONVERTED).count()
        lost = leads.filter(status=Lead.Status.LOST).count()
        total = leads.count()
        return {
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "leads_created": total,
            "leads_converted": won,
            "leads_lost": lost,
            "conversion_rate": round((won / total) * 100, 2) if total else 0.0,
            "appointments_total": Appointment.objects.filter(start_at__gte=start, start_at__lte=end).count(),
            "appointments_completed": Appointment.objects.filter(start_at__gte=start, start_at__lte=end, status=Appointment.Status.COMPLETED).count(),
        }


def marketing_report(*, tenant, date_from=None, date_to=None) -> dict:
    start, end = _date_range(date_from, date_to)
    with tenant_context(tenant):
        campaigns = Campaign.objects.filter(created_at__gte=start, created_at__lte=end)
        recipients = CampaignRecipient.objects.filter(campaign__in=campaigns)
        return {
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "campaigns_total": campaigns.count(),
            "campaigns_sent": campaigns.filter(status=Campaign.Status.SENT).count(),
            "recipients_total": recipients.count(),
            "recipients_sent": recipients.filter(status=CampaignRecipient.Status.SENT).count(),
            "recipients_skipped_opt_out": recipients.filter(status=CampaignRecipient.Status.SKIPPED_OPTED_OUT).count(),
        }
