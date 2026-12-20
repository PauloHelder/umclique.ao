"""Servicos de Marketing & Campaigns (Sprint 10)."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch

from .models import Campaign, CampaignEvent, CampaignRecipient, ContactConsent, ContentItem, MarketingList, MarketingListMember

_UNSET = object()


def _assert_tenant(tenant, obj, label="O registo"):
    if obj is None or getattr(obj, "tenant_id", None) != tenant.pk:
        raise TenantMismatch(f"{label} nao pertence a esta organizacao.")


def _resolve_membership(tenant, actor, membership=None):
    if membership is not None:
        if membership.tenant_id != tenant.pk or (actor and membership.user_id != actor.pk):
            raise PermissionDenied("Permissao invalida.")
        return membership
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None
    return Membership.objects.unscoped().filter(organization__tenant_id=tenant.pk, user=actor, status=Membership.Status.ACTIVE).select_related("role", "organization", "tenant").first()


def _require(tenant, actor, membership, key):
    resolved = _resolve_membership(tenant, actor, membership)
    if not has_permission(actor, key, resolved):
        raise PermissionDenied("Nao tens permissao para esta accao.")
    return resolved


def create_list(*, tenant, actor, membership=None, name, description=""):
    resolved = _require(tenant, actor, membership, "campaigns.manage")
    name = str(name or "").strip()
    if not name:
        raise ValidationError("O nome da lista e obrigatorio.")
    with tenant_context(tenant, resolved):
        return MarketingList.objects.create(tenant=tenant, name=name, description=str(description or "").strip())


def add_list_member(*, tenant, actor, membership=None, marketing_list: MarketingList, contact):
    _assert_tenant(tenant, marketing_list, "A lista")
    _assert_tenant(tenant, contact, "O contacto")
    _require(tenant, actor, membership, "campaigns.manage")
    with tenant_context(tenant):
        obj, _ = MarketingListMember.objects.get_or_create(tenant=tenant, marketing_list=marketing_list, contact=contact)
        return obj


def set_consent(*, tenant, actor=None, membership=None, contact, channel="whatsapp", status=ContactConsent.Status.OPTED_IN, source="manual", notes=""):
    _assert_tenant(tenant, contact, "O contacto")
    if actor is not None:
        _require(tenant, actor, membership, "campaigns.manage")
    with tenant_context(tenant):
        return ContactConsent.objects.create(tenant=tenant, contact=contact, channel=channel, status=status, source=source, notes=str(notes or "")[:255])


def is_opted_out(*, tenant, contact, channel="whatsapp") -> bool:
    with tenant_context(tenant):
        latest = ContactConsent.objects.filter(tenant=tenant, contact=contact, channel=channel).order_by("-changed_at", "-id").first()
        return bool(latest and latest.status == ContactConsent.Status.OPTED_OUT)


def create_campaign(*, tenant, actor, membership=None, name, content="", subject="", channel="whatsapp", marketing_list=None, scheduled_at=None, template_name=""):
    resolved = _require(tenant, actor, membership, "campaigns.manage")
    name = str(name or "").strip()
    if not name:
        raise ValidationError("O nome da campanha e obrigatorio.")
    if marketing_list is not None:
        _assert_tenant(tenant, marketing_list, "A lista")
    status = Campaign.Status.SCHEDULED if scheduled_at else Campaign.Status.DRAFT
    with tenant_context(tenant, resolved):
        campaign = Campaign.objects.create(
            tenant=tenant, name=name, content=str(content or ""), subject=str(subject or ""), channel=channel,
            marketing_list=marketing_list, scheduled_at=scheduled_at, template_name=str(template_name or ""),
            status=status, created_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
        CampaignEvent.objects.create(tenant=tenant, campaign=campaign, event_type="campaign_created", metadata={"status": campaign.status})
        return campaign


def prepare_recipients(*, tenant, campaign: Campaign):
    _assert_tenant(tenant, campaign, "A campanha")
    if campaign.marketing_list_id is None:
        return 0
    with tenant_context(tenant):
        members = MarketingListMember.objects.filter(marketing_list=campaign.marketing_list).select_related("contact")
        created = 0
        for member in members:
            _, was_created = CampaignRecipient.objects.get_or_create(tenant=tenant, campaign=campaign, contact=member.contact)
            created += int(was_created)
        return created


@transaction.atomic
def send_campaign(*, tenant, campaign: Campaign, actor=None, membership=None):
    _assert_tenant(tenant, campaign, "A campanha")
    if actor is not None:
        _require(tenant, actor, membership, "campaigns.manage")
    with tenant_context(tenant):
        campaign = Campaign.objects.select_for_update().get(pk=campaign.pk)
        if campaign.status in (Campaign.Status.CANCELLED, Campaign.Status.SENT):
            raise ValidationError("A campanha nao pode ser enviada neste estado.")
        prepare_recipients(tenant=tenant, campaign=campaign)
        campaign.status = Campaign.Status.SENDING
        campaign.save(update_fields=["status", "updated_at"])
        recipients = list(CampaignRecipient.objects.filter(campaign=campaign).select_related("contact"))
        sent = skipped = failed = 0
        for recipient in recipients:
            if is_opted_out(tenant=tenant, contact=recipient.contact, channel=campaign.channel):
                recipient.status = CampaignRecipient.Status.SKIPPED_OPTED_OUT
                recipient.reason = "Contacto sem consentimento para comunicacoes."
                recipient.save(update_fields=["status", "reason", "updated_at"])
                CampaignEvent.objects.create(tenant=tenant, campaign=campaign, recipient=recipient, event_type="skipped_opt_out", metadata={"contact_id": recipient.contact_id})
                skipped += 1
                continue
            # Envio simulado/registado (integracao real com WhatsApp pode ser ligada depois).
            recipient.status = CampaignRecipient.Status.SENT
            recipient.sent_at = timezone.now()
            recipient.save(update_fields=["status", "sent_at", "updated_at"])
            CampaignEvent.objects.create(tenant=tenant, campaign=campaign, recipient=recipient, event_type="sent", metadata={"contact_id": recipient.contact_id})
            sent += 1
        campaign.status = Campaign.Status.SENT
        campaign.sent_at = timezone.now()
        campaign.save(update_fields=["status", "sent_at", "updated_at"])
        CampaignEvent.objects.create(tenant=tenant, campaign=campaign, event_type="campaign_sent", metadata={"sent": sent, "skipped_opted_out": skipped, "failed": failed})
        return {"sent": sent, "skipped_opted_out": skipped, "failed": failed}


def campaign_metrics(*, tenant, campaign: Campaign) -> dict:
    _assert_tenant(tenant, campaign, "A campanha")
    with tenant_context(tenant):
        qs = CampaignRecipient.objects.filter(campaign=campaign)
        return {
            "total": qs.count(),
            "sent": qs.filter(status=CampaignRecipient.Status.SENT).count(),
            "delivered": qs.filter(status=CampaignRecipient.Status.DELIVERED).count(),
            "read": qs.filter(status=CampaignRecipient.Status.READ).count(),
            "failed": qs.filter(status=CampaignRecipient.Status.FAILED).count(),
            "skipped_opted_out": qs.filter(status=CampaignRecipient.Status.SKIPPED_OPTED_OUT).count(),
        }


def create_content_item(*, tenant, actor, membership=None, title, body="", channel="whatsapp", status=ContentItem.Status.IDEA, scheduled_for=None):
    resolved = _require(tenant, actor, membership, "campaigns.manage")
    title = str(title or "").strip()
    if not title:
        raise ValidationError("O titulo e obrigatorio.")
    with tenant_context(tenant, resolved):
        return ContentItem.objects.create(tenant=tenant, title=title, body=str(body or ""), channel=channel, status=status, scheduled_for=scheduled_for)
