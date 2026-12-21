"""Relatorios reais da organizacao com filtro de periodo e ambito de papel."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db.models import Count
from django.utils import timezone

from apps.appointments.models import Appointment
from apps.crm.models import Contact, Lead
from apps.crm.services import scoped_contacts, scoped_leads
from apps.marketing.models import Campaign, CampaignRecipient
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context
from apps.whatsapp.inbox_services import visible_conversations
from apps.whatsapp.models import Conversation, Message


def _date_range(date_from=None, date_to=None):
    now = timezone.now()
    end = date_to or now
    start = date_from or (end - timedelta(days=30))
    if start > end:
        raise ValidationError("A data inicial tem de ser anterior ou igual a data final.")
    return start, end


def _scoped_conversations(*, actor, membership):
    qs = Conversation.objects.all()
    return visible_conversations(qs, actor, membership) if actor is not None else qs


def overview(*, tenant, date_from=None, date_to=None, actor=None, membership=None) -> dict:
    start, end = _date_range(date_from, date_to)
    with tenant_context(tenant, membership):
        contacts = Contact.objects.all()
        leads = Lead.objects.all()
        conversations = _scoped_conversations(actor=actor, membership=membership)
        appointments = Appointment.objects.all()
        messages = Message.objects.filter(created_at__gte=start, created_at__lte=end)
        if actor is not None and membership is not None and membership.role and membership.role.key == "agent" and not actor.is_platform_admin:
            contacts = scoped_contacts(contacts, actor, membership)
            leads = scoped_leads(leads, actor, membership)
            appointments = appointments.filter(contact__in=contacts)
            messages = messages.filter(conversation__in=conversations)
        return {
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "contacts_total": contacts.count(),
            "leads_total": leads.count(),
            "leads_converted": leads.filter(status=Lead.Status.CONVERTED).count(),
            "leads_lost": leads.filter(status=Lead.Status.LOST).count(),
            "conversations_open": conversations.filter(status=Conversation.Status.OPEN).count(),
            "messages_in_period": messages.count(),
            "appointments_in_period": appointments.filter(start_at__gte=start, start_at__lte=end).count(),
            "campaigns_sent": (
                Campaign.objects.filter(status=Campaign.Status.SENT, sent_at__gte=start, sent_at__lte=end).count()
                if actor is None or membership is None or has_permission(actor, "marketing.view", membership)
                else 0
            ),
        }


def attendance_report(*, tenant, date_from=None, date_to=None, actor=None, membership=None) -> dict:
    start, end = _date_range(date_from, date_to)
    with tenant_context(tenant, membership):
        all_visible_conversations = _scoped_conversations(actor=actor, membership=membership)
        conversations = all_visible_conversations.filter(opened_at__gte=start, opened_at__lte=end)
        messages = Message.objects.filter(
            created_at__gte=start,
            created_at__lte=end,
            direction=Message.Direction.OUTBOUND,
            sender__isnull=False,
        )
        if actor is not None and membership is not None and membership.role and membership.role.key == "agent" and not actor.is_platform_admin:
            messages = messages.filter(sender=actor, conversation__in=conversations)
        by_status = list(conversations.values("status").annotate(total=Count("id")).order_by("status"))
        by_agent = list(
            messages.values("sender__id", "sender__full_name")
            .annotate(total=Count("id"))
            .order_by("-total", "sender__full_name")
        )
        return {
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "conversations_by_status": by_status,
            "outbound_messages_by_agent": [
                {"user_id": row["sender__id"], "name": row["sender__full_name"], "total": row["total"]}
                for row in by_agent
            ],
            "unread_conversations": all_visible_conversations.filter(is_unread=True).count(),
        }


def commercial_report(*, tenant, date_from=None, date_to=None, actor=None, membership=None) -> dict:
    start, end = _date_range(date_from, date_to)
    with tenant_context(tenant, membership):
        leads = Lead.objects.filter(created_at__gte=start, created_at__lte=end)
        if actor is not None and membership is not None and membership.role and membership.role.key == "agent" and not actor.is_platform_admin:
            leads = scoped_leads(leads, actor, membership)
        converted = leads.filter(status=Lead.Status.CONVERTED).count()
        lost = leads.filter(status=Lead.Status.LOST).count()
        total = leads.count()
        appointments = Appointment.objects.filter(start_at__gte=start, start_at__lte=end)
        if actor is not None and membership is not None and membership.role and membership.role.key == "agent" and not actor.is_platform_admin:
            appointments = appointments.filter(contact__owner=actor)
        return {
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "leads_created": total,
            "leads_converted": converted,
            "leads_lost": lost,
            "conversion_rate": round((converted / total) * 100, 2) if total else 0.0,
            "appointments_total": appointments.count(),
            "appointments_completed": appointments.filter(status=Appointment.Status.COMPLETED).count(),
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
            "recipients_queued": recipients.filter(status=CampaignRecipient.Status.QUEUED).count(),
            "recipients_sent": recipients.filter(status__in=[CampaignRecipient.Status.SENT, CampaignRecipient.Status.DELIVERED, CampaignRecipient.Status.READ]).count(),
            "recipients_failed": recipients.filter(status=CampaignRecipient.Status.FAILED).count(),
            "recipients_skipped_opt_out": recipients.filter(status__in=[CampaignRecipient.Status.SKIPPED_OPTED_OUT, CampaignRecipient.Status.SKIPPED_NO_CONSENT]).count(),
        }
