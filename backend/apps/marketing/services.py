"""Servicos de Marketing & Campaigns, sempre com isolamento por tenant."""

import logging
import unicodedata

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.crm.models import Contact, ContactTag
from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch
from apps.tenants.models import Tenant

from .models import (
    Campaign,
    CampaignEvent,
    CampaignRecipient,
    ContactConsent,
    ContentItem,
    MarketingList,
    MarketingListMember,
    Segment,
)

logger = logging.getLogger(__name__)
_UNSET = object()
UNSUBSCRIBE_SALT = "umclique.marketing.unsubscribe"
_SEGMENT_FILTERS = {"status", "source", "category", "tag_ids", "has_email", "has_phone", "created_after", "created_before"}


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
    return (
        Membership.objects.unscoped()
        .filter(
            organization__tenant_id=tenant.pk,
            user=actor,
            status=Membership.Status.ACTIVE,
        )
        .select_related("role", "organization", "tenant")
        .first()
    )


def _require(tenant, actor, membership, key):
    resolved = _resolve_membership(tenant, actor, membership)
    if not has_permission(actor, key, resolved):
        raise PermissionDenied("Nao tens permissao para esta accao.")
    return resolved


def _validate_segment_filters(tenant, filters):
    if not isinstance(filters, dict):
        raise ValidationError("Os filtros do segmento devem ser um objecto JSON.")
    unknown = set(filters) - _SEGMENT_FILTERS
    if unknown:
        raise ValidationError(f"Filtros nao suportados: {', '.join(sorted(unknown))}.")
    if "status" in filters and filters["status"] not in Contact.Status.values:
        raise ValidationError("Estado de contacto invalido no segmento.")
    if "source" in filters and filters["source"] not in Contact.Source.values:
        raise ValidationError("Origem de contacto invalida no segmento.")
    for key in ("created_after", "created_before"):
        if filters.get(key) and parse_date(str(filters[key])) is None:
            raise ValidationError(f"{key} deve estar no formato AAAA-MM-DD.")
    for key in ("has_email", "has_phone"):
        if key in filters and not isinstance(filters[key], bool):
            raise ValidationError(f"{key} deve ser booleano.")
    tag_ids = filters.get("tag_ids", [])
    if not isinstance(tag_ids, list):
        raise ValidationError("tag_ids deve ser uma lista.")
    if tag_ids:
        try:
            normalized_ids = {int(tag_id) for tag_id in tag_ids}
        except (TypeError, ValueError) as exc:
            raise ValidationError("tag_ids contem um identificador invalido.") from exc
        valid_ids = set(
            ContactTag.objects.unscoped()
            .filter(tenant=tenant, pk__in=normalized_ids)
            .values_list("pk", flat=True)
        )
        if valid_ids != normalized_ids:
            raise TenantMismatch("Uma etiqueta indicada nao pertence a esta organizacao.")
        filters = {**filters, "tag_ids": sorted(normalized_ids)}
    return filters


def segment_contacts(*, tenant, segment: Segment):
    _assert_tenant(tenant, segment, "O segmento")
    if not segment.is_active:
        return Contact.objects.unscoped().none()
    filters = _validate_segment_filters(tenant, segment.filters or {})
    with tenant_context(tenant):
        qs = Contact.objects.unscoped().filter(tenant=tenant, is_active=True).exclude(status=Contact.Status.ARCHIVED)
        if filters.get("status"):
            qs = qs.filter(status=filters["status"])
        if filters.get("source"):
            qs = qs.filter(source=filters["source"])
        if filters.get("category"):
            qs = qs.filter(category=filters["category"])
        if filters.get("tag_ids"):
            qs = qs.filter(tags__id__in=filters["tag_ids"]).distinct()
        if "has_email" in filters:
            qs = qs.exclude(email="") if filters["has_email"] else qs.filter(email="")
        if "has_phone" in filters:
            qs = qs.exclude(phone="") if filters["has_phone"] else qs.filter(phone="")
        if filters.get("created_after"):
            qs = qs.filter(created_at__date__gte=parse_date(filters["created_after"]))
        if filters.get("created_before"):
            qs = qs.filter(created_at__date__lte=parse_date(filters["created_before"]))
        return qs.order_by("id")


def create_segment(*, tenant, actor, membership=None, name, filters=None, description=""):
    resolved = _require(tenant, actor, membership, "segments.manage")
    name = str(name or "").strip()
    if not name:
        raise ValidationError("O nome do segmento e obrigatorio.")
    validated_filters = _validate_segment_filters(tenant, filters or {})
    with tenant_context(tenant, resolved):
        return Segment.objects.create(
            tenant=tenant,
            name=name,
            description=str(description or "").strip(),
            filters=validated_filters,
            created_by=actor if getattr(actor, "is_authenticated", False) else None,
        )


def create_list(*, tenant, actor, membership=None, name, description=""):
    resolved = _require(tenant, actor, membership, "segments.manage")
    name = str(name or "").strip()
    if not name:
        raise ValidationError("O nome da lista e obrigatorio.")
    with tenant_context(tenant, resolved):
        return MarketingList.objects.create(
            tenant=tenant,
            name=name,
            description=str(description or "").strip(),
        )


def add_list_member(*, tenant, actor, membership=None, marketing_list: MarketingList, contact):
    _assert_tenant(tenant, marketing_list, "A lista")
    _assert_tenant(tenant, contact, "O contacto")
    _require(tenant, actor, membership, "segments.manage")
    if not contact.is_active or contact.status == Contact.Status.ARCHIVED:
        raise ValidationError("Contactos inactivos/arquivados nao podem ser adicionados a uma lista.")
    with tenant_context(tenant):
        obj, _ = MarketingListMember.objects.get_or_create(
            tenant=tenant, marketing_list=marketing_list, contact=contact
        )
        return obj


def set_consent(
    *, tenant, actor=None, membership=None, contact, channel="whatsapp",
    status=ContactConsent.Status.OPTED_OUT, source="manual", notes=""
):
    _assert_tenant(tenant, contact, "O contacto")
    if status not in ContactConsent.Status.values:
        raise ValidationError("Estado de consentimento invalido.")
    channel = str(channel or "").strip().lower()
    if channel not in {"whatsapp", "email"}:
        raise ValidationError("Canal de consentimento invalido.")
    if actor is not None:
        _require(tenant, actor, membership, "consent.manage")
    with tenant_context(tenant):
        return ContactConsent.objects.create(
            tenant=tenant,
            contact=contact,
            channel=channel,
            status=status,
            source=str(source or "manual")[:40],
            notes=str(notes or "")[:255],
        )


def latest_consent(*, tenant, contact, channel="whatsapp"):
    _assert_tenant(tenant, contact, "O contacto")
    with tenant_context(tenant):
        return (
            ContactConsent.objects.filter(tenant=tenant, contact=contact, channel=channel)
            .order_by("-changed_at", "-id")
            .first()
        )


def has_marketing_consent(*, tenant, contact, channel="whatsapp") -> bool:
    consent = latest_consent(tenant=tenant, contact=contact, channel=channel)
    return bool(consent and consent.status == ContactConsent.Status.OPTED_IN)


def is_opted_out(*, tenant, contact, channel="whatsapp") -> bool:
    consent = latest_consent(tenant=tenant, contact=contact, channel=channel)
    return bool(consent and consent.status == ContactConsent.Status.OPTED_OUT)


def unsubscribe_token(*, tenant, contact, channel="whatsapp") -> str:
    _assert_tenant(tenant, contact, "O contacto")
    return signing.dumps(
        {"tenant_id": tenant.pk, "contact_id": contact.pk, "channel": channel},
        salt=UNSUBSCRIBE_SALT,
    )


def unsubscribe_from_token(token: str):
    try:
        payload = signing.loads(token, salt=UNSUBSCRIBE_SALT)
        tenant = Tenant._default_manager.get(pk=int(payload["tenant_id"]))
        channel = str(payload["channel"])
        contact = Contact.objects.unscoped().get(
            pk=int(payload["contact_id"]), tenant_id=tenant.pk
        )
    except (signing.BadSignature, KeyError, TypeError, ValueError, Tenant.DoesNotExist, Contact.DoesNotExist) as exc:
        raise ValidationError("Ligacao de cancelamento invalida ou expirada.") from exc
    consent = latest_consent(tenant=tenant, contact=contact, channel=channel)
    if consent and consent.status == ContactConsent.Status.OPTED_OUT:
        return consent
    return set_consent(
        tenant=tenant,
        contact=contact,
        channel=channel,
        status=ContactConsent.Status.OPTED_OUT,
        source="unsubscribe_link",
        notes="Cancelamento solicitado pelo contacto.",
    )


def update_whatsapp_consent_from_keyword(*, tenant, contact, body):
    """Permite ao contacto parar ou reactivar comunicacoes com uma palavra-chave."""
    normalized = unicodedata.normalize("NFKD", str(body or "").strip().casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    stop_words = {"stop", "parar", "cancelar", "sair", "unsubscribe", "optout"}
    start_words = {"start", "comecar", "inscrever", "subscrever", "optin"}
    if normalized in stop_words:
        return set_consent(
            tenant=tenant,
            contact=contact,
            channel="whatsapp",
            status=ContactConsent.Status.OPTED_OUT,
            source="whatsapp_keyword",
            notes="Cancelamento solicitado pelo contacto via WhatsApp.",
        )
    if normalized in start_words:
        return set_consent(
            tenant=tenant,
            contact=contact,
            channel="whatsapp",
            status=ContactConsent.Status.OPTED_IN,
            source="whatsapp_keyword",
            notes="Consentimento solicitado pelo contacto via WhatsApp.",
        )
    return None


def _validate_channel(tenant, channel, whatsapp_channel):
    channel = str(channel or "whatsapp").strip().lower()
    if channel not in {"whatsapp", "email"}:
        raise ValidationError("Canal de campanha nao suportado.")
    if whatsapp_channel is not None:
        _assert_tenant(tenant, whatsapp_channel, "O canal WhatsApp")
        if channel != "whatsapp" or whatsapp_channel.type != whatsapp_channel.Type.WHATSAPP:
            raise ValidationError("O canal associado nao e um canal WhatsApp valido.")
        if not whatsapp_channel.is_active:
            raise ValidationError("O canal WhatsApp esta desactivado.")
    return channel


def create_campaign(
    *, tenant, actor, membership=None, name, content="", subject="", channel="whatsapp",
    marketing_list=None, segment=None, scheduled_at=None, template_name="",
    template_language="", template_variables=None, whatsapp_channel=None
):
    resolved = _require(tenant, actor, membership, "campaigns.manage")
    name = str(name or "").strip()
    if not name:
        raise ValidationError("O nome da campanha e obrigatorio.")
    if marketing_list is not None:
        _assert_tenant(tenant, marketing_list, "A lista")
        if not marketing_list.is_active:
            raise ValidationError("A lista seleccionada esta inactiva.")
    if segment is not None:
        _assert_tenant(tenant, segment, "O segmento")
        if not segment.is_active:
            raise ValidationError("O segmento seleccionado esta inactivo.")
    channel = _validate_channel(tenant, channel, whatsapp_channel)
    if scheduled_at is not None and timezone.is_naive(scheduled_at):
        scheduled_at = timezone.make_aware(scheduled_at, timezone.get_current_timezone())
    if scheduled_at is not None and scheduled_at <= timezone.now():
        raise ValidationError("A data de agendamento deve estar no futuro.")
    if not marketing_list and not segment:
        raise ValidationError("Selecciona uma lista ou um segmento para a campanha.")
    with tenant_context(tenant, resolved):
        campaign = Campaign.objects.create(
            tenant=tenant,
            name=name,
            content=str(content or ""),
            subject=str(subject or ""),
            channel=channel,
            marketing_list=marketing_list,
            segment=segment,
            whatsapp_channel=whatsapp_channel,
            scheduled_at=scheduled_at,
            template_name=str(template_name or "").strip(),
            template_language=str(template_language or "").strip(),
            template_variables=template_variables or {},
            status=Campaign.Status.SCHEDULED if scheduled_at else Campaign.Status.DRAFT,
            created_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
        CampaignEvent.objects.create(
            tenant=tenant,
            campaign=campaign,
            event_type="campaign_created",
            metadata={"status": campaign.status, "channel": campaign.channel},
        )
        return campaign


def schedule_campaign(*, tenant, campaign: Campaign, actor, membership=None, scheduled_at):
    _assert_tenant(tenant, campaign, "A campanha")
    _require(tenant, actor, membership, "campaigns.manage")
    if scheduled_at is None:
        raise ValidationError("A data de agendamento e obrigatoria.")
    if timezone.is_naive(scheduled_at):
        scheduled_at = timezone.make_aware(scheduled_at, timezone.get_current_timezone())
    if scheduled_at <= timezone.now():
        raise ValidationError("A data de agendamento deve estar no futuro.")
    with tenant_context(tenant):
        campaign = Campaign.objects.select_for_update().get(pk=campaign.pk)
        if campaign.status not in {Campaign.Status.DRAFT, Campaign.Status.SCHEDULED}:
            raise ValidationError("A campanha nao pode ser agendada neste estado.")
        campaign.scheduled_at = scheduled_at
        campaign.status = Campaign.Status.SCHEDULED
        campaign.save(update_fields=["scheduled_at", "status", "updated_at"])
        CampaignEvent.objects.create(
            tenant=tenant,
            campaign=campaign,
            event_type="campaign_scheduled",
            metadata={"scheduled_at": scheduled_at.isoformat()},
        )
        return campaign


def cancel_campaign(*, tenant, campaign: Campaign, actor, membership=None, reason=""):
    _assert_tenant(tenant, campaign, "A campanha")
    _require(tenant, actor, membership, "campaigns.manage")
    with tenant_context(tenant):
        campaign = Campaign.objects.select_for_update().get(pk=campaign.pk)
        if campaign.status in {Campaign.Status.SENT, Campaign.Status.FAILED, Campaign.Status.CANCELLED}:
            raise ValidationError("A campanha nao pode ser cancelada neste estado.")
        campaign.status = Campaign.Status.CANCELLED
        campaign.save(update_fields=["status", "updated_at"])
        CampaignEvent.objects.create(
            tenant=tenant,
            campaign=campaign,
            event_type="campaign_cancelled",
            metadata={"reason": str(reason or "")[:255]},
        )
        return campaign


def prepare_recipients(*, tenant, campaign: Campaign):
    _assert_tenant(tenant, campaign, "A campanha")
    with tenant_context(tenant):
        contact_ids = set()
        if campaign.marketing_list_id:
            contact_ids.update(
                MarketingListMember.objects.filter(marketing_list_id=campaign.marketing_list_id)
                .values_list("contact_id", flat=True)
            )
        if campaign.segment_id:
            contact_ids.update(segment_contacts(tenant=tenant, segment=campaign.segment).values_list("id", flat=True))
        created = 0
        for contact_id in sorted(contact_ids):
            _, was_created = CampaignRecipient.objects.get_or_create(
                tenant=tenant,
                campaign=campaign,
                contact_id=contact_id,
            )
            created += int(was_created)
        return created


def _record_recipient_event(tenant, recipient, event_type, metadata=None):
    CampaignEvent.objects.create(
        tenant=tenant,
        campaign=recipient.campaign,
        recipient=recipient,
        event_type=event_type,
        metadata=metadata or {},
    )


def _skip_recipient(*, tenant, recipient, status, reason):
    recipient.status = status
    recipient.reason = reason[:255]
    recipient.save(update_fields=["status", "reason", "updated_at"])
    _record_recipient_event(
        tenant,
        recipient,
        status,
        {"contact_id": recipient.contact_id, "reason": recipient.reason},
    )


def _dispatch_whatsapp(*, tenant, campaign, recipient):
    from apps.whatsapp.models import Channel, Conversation, Message, WhatsAppAccount
    from apps.whatsapp.services import send_message

    if not recipient.contact.phone:
        raise ValidationError("O contacto nao tem telefone para WhatsApp.")
    channel = campaign.whatsapp_channel
    if channel is None:
        if getattr(settings, "MARKETING_CAMPAIGN_SIMULATE", False):
            return None
        raise ValidationError("Selecciona um canal WhatsApp activo antes de enviar a campanha.")
    if channel.type != Channel.Type.WHATSAPP or not channel.is_active:
        raise ValidationError("O canal WhatsApp nao esta disponivel.")
    account = WhatsAppAccount.objects.filter(channel=channel).first()
    if account is None:
        raise ValidationError("O canal nao tem uma conta WhatsApp configurada.")

    active_statuses = [Conversation.Status.OPEN, Conversation.Status.PENDING]
    conversation = Conversation.objects.filter(
        tenant=tenant,
        channel=channel,
        contact=recipient.contact,
        status__in=active_statuses,
    ).first()
    if conversation is None:
        try:
            conversation = Conversation.objects.create(
                tenant=tenant,
                channel=channel,
                contact=recipient.contact,
                status=Conversation.Status.OPEN,
            )
        except IntegrityError:
            conversation = Conversation.objects.get(
                tenant=tenant,
                channel=channel,
                contact=recipient.contact,
                status__in=active_statuses,
            )

    if campaign.template_name:
        message_type = Message.MessageType.TEMPLATE
        message_body = campaign.content
    else:
        message_type = Message.MessageType.TEXT
        message_body = f"{campaign.content}\n\nResponde STOP para cancelar comunicacoes."
    return send_message(
        tenant=tenant,
        conversation=conversation,
        sender=campaign.created_by,
        sender_type=Message.SenderType.SYSTEM,
        body=message_body,
        message_type=message_type,
        template_name=campaign.template_name,
        template_language=campaign.template_language,
        template_variables=campaign.template_variables,
        client_message_id=f"campaign-{campaign.public_id.hex}-{recipient.pk}",
        enforce_window=True,
    )


def _dispatch_email(*, tenant, campaign, recipient):
    if not recipient.contact.email:
        raise ValidationError("O contacto nao tem email.")
    token = unsubscribe_token(tenant=tenant, contact=recipient.contact, channel="email")
    unsubscribe_path = reverse("marketing:unsubscribe", kwargs={"token": token})
    unsubscribe_url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}{unsubscribe_path}"
    body = (
        f"{campaign.content}\n\n"
        "Para deixar de receber comunicacoes, visita esta ligacao:\n"
        f"{unsubscribe_url}"
    )
    send_mail(
        subject=campaign.subject or campaign.name,
        message=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient.contact.email],
        fail_silently=False,
    )


def _recipient_status_from_message(message):
    from apps.whatsapp.models import Message

    return {
        Message.Status.QUEUED: CampaignRecipient.Status.QUEUED,
        Message.Status.SENT: CampaignRecipient.Status.SENT,
        Message.Status.DELIVERED: CampaignRecipient.Status.DELIVERED,
        Message.Status.READ: CampaignRecipient.Status.READ,
        Message.Status.FAILED: CampaignRecipient.Status.FAILED,
    }.get(message.status, CampaignRecipient.Status.QUEUED)


def _finalize_campaign(*, tenant, campaign_id):
    with tenant_context(tenant), transaction.atomic():
        campaign = Campaign.objects.select_for_update().filter(pk=campaign_id).first()
        if campaign is None or campaign.status == Campaign.Status.CANCELLED:
            return campaign
        qs = CampaignRecipient.objects.filter(campaign=campaign)
        outstanding = qs.filter(
            status__in=[
                CampaignRecipient.Status.PENDING,
                CampaignRecipient.Status.DISPATCHING,
                CampaignRecipient.Status.QUEUED,
            ]
        ).exists()
        if outstanding:
            campaign.status = Campaign.Status.SENDING
            campaign.save(update_fields=["status", "updated_at"])
            return campaign
        sent_count = qs.filter(
            status__in=[CampaignRecipient.Status.SENT, CampaignRecipient.Status.DELIVERED, CampaignRecipient.Status.READ]
        ).count()
        failed_count = qs.filter(status=CampaignRecipient.Status.FAILED).count()
        campaign.status = Campaign.Status.FAILED if failed_count and not sent_count else Campaign.Status.SENT
        campaign.sent_at = timezone.now()
        campaign.save(update_fields=["status", "sent_at", "updated_at"])
        if not campaign.events.filter(event_type="campaign_finished").exists():
            CampaignEvent.objects.create(
                tenant=tenant,
                campaign=campaign,
                event_type="campaign_finished",
                metadata={"sent": sent_count, "failed": failed_count},
            )
        return campaign


def _dispatch_campaign_recipient(*, tenant, recipient_id):
    with tenant_context(tenant), transaction.atomic():
        recipient = (
            CampaignRecipient.objects.select_for_update()
            .select_related("campaign", "contact")
            .filter(pk=recipient_id)
            .first()
        )
        if recipient is None:
            return {"status": "missing"}
        if recipient.status != CampaignRecipient.Status.PENDING:
            return {"status": recipient.status}
        campaign = recipient.campaign
        if campaign.status == Campaign.Status.CANCELLED:
            return {"status": "cancelled"}
        consent = latest_consent(tenant=tenant, contact=recipient.contact, channel=campaign.channel)
        if consent is None:
            _skip_recipient(
                tenant=tenant,
                recipient=recipient,
                status=CampaignRecipient.Status.SKIPPED_NO_CONSENT,
                reason="Nao existe consentimento explicito para este canal.",
            )
            return {"status": recipient.status}
        if consent.status != ContactConsent.Status.OPTED_IN:
            _skip_recipient(
                tenant=tenant,
                recipient=recipient,
                status=CampaignRecipient.Status.SKIPPED_OPTED_OUT,
                reason="O contacto cancelou as comunicacoes deste canal.",
            )
            return {"status": recipient.status}
        recipient.status = CampaignRecipient.Status.DISPATCHING
        recipient.reason = ""
        recipient.save(update_fields=["status", "reason", "updated_at"])

    try:
        with tenant_context(tenant):
            recipient = CampaignRecipient.objects.select_related("campaign", "contact").get(pk=recipient_id)
            campaign = recipient.campaign
            if campaign.channel == "whatsapp":
                message = _dispatch_whatsapp(tenant=tenant, campaign=campaign, recipient=recipient)
                if message is None:
                    recipient.message = None
                    recipient.status = CampaignRecipient.Status.SENT
                    recipient.sent_at = timezone.now()
                    recipient.reason = "provider_simulated"
                else:
                    recipient.message = message
                    recipient.status = _recipient_status_from_message(message)
                    recipient.sent_at = message.sent_at or (timezone.now() if recipient.status != CampaignRecipient.Status.QUEUED else None)
                    recipient.reason = message.error_message[:255] if message.status == "failed" else ""
            elif campaign.channel == "email":
                _dispatch_email(tenant=tenant, campaign=campaign, recipient=recipient)
                recipient.status = CampaignRecipient.Status.SENT
                recipient.sent_at = timezone.now()
                recipient.reason = ""
            else:
                raise ValidationError("Canal de campanha nao suportado.")
            recipient.save(update_fields=["message", "status", "sent_at", "reason", "updated_at"])
            _record_recipient_event(
                tenant,
                recipient,
                "recipient_queued" if recipient.status == CampaignRecipient.Status.QUEUED else "recipient_dispatched",
                {"status": recipient.status, "simulated": recipient.reason == "provider_simulated"},
            )
            if recipient.message_id:
                sync_recipient_from_message(tenant=tenant, message=recipient.message)
            else:
                _finalize_campaign(tenant=tenant, campaign_id=campaign.pk)
            return {"status": recipient.status}
    except Exception as exc:
        logger.exception("Falha ao enviar destinatario %s da campanha %s", recipient_id, campaign.pk)
        with tenant_context(tenant), transaction.atomic():
            recipient = CampaignRecipient.objects.select_for_update().filter(pk=recipient_id).first()
            if recipient is not None and recipient.status == CampaignRecipient.Status.DISPATCHING:
                recipient.status = CampaignRecipient.Status.FAILED
                recipient.reason = str(exc)[:255]
                recipient.save(update_fields=["status", "reason", "updated_at"])
                _record_recipient_event(tenant, recipient, "recipient_failed", {"reason": recipient.reason})
                _finalize_campaign(tenant=tenant, campaign_id=recipient.campaign_id)
        return {"status": CampaignRecipient.Status.FAILED, "reason": str(exc)[:255]}


def send_campaign(*, tenant, campaign: Campaign, actor=None, membership=None):
    _assert_tenant(tenant, campaign, "A campanha")
    if actor is not None:
        _require(tenant, actor, membership, "campaigns.manage")
    from apps.billing.services import require_feature_if_subscribed

    require_feature_if_subscribed(tenant=tenant, feature="marketing")
    with tenant_context(tenant), transaction.atomic():
        campaign = Campaign.objects.select_for_update().get(pk=campaign.pk)
        if campaign.status == Campaign.Status.CANCELLED:
            raise ValidationError("A campanha nao pode ser enviada neste estado.")
        if campaign.status in {Campaign.Status.SENT, Campaign.Status.FAILED}:
            return {**campaign_metrics(tenant=tenant, campaign=campaign), "sent": 0, "queued": 0}
        if campaign.scheduled_at and campaign.scheduled_at > timezone.now():
            raise ValidationError("A campanha esta agendada para uma data futura.")
        prepare_recipients(tenant=tenant, campaign=campaign)
        campaign.status = Campaign.Status.SENDING
        campaign.save(update_fields=["status", "updated_at"])
        CampaignEvent.objects.create(
            tenant=tenant, campaign=campaign, event_type="campaign_dispatch_started", metadata={}
        )
        recipient_ids = list(
            CampaignRecipient.objects.filter(campaign=campaign, status=CampaignRecipient.Status.PENDING)
            .order_by("id")
            .values_list("id", flat=True)
        )

    results = {"sent": 0, "queued": 0, "skipped_opted_out": 0, "skipped_no_consent": 0, "failed": 0}
    for recipient_id in recipient_ids:
        result = _dispatch_campaign_recipient(tenant=tenant, recipient_id=recipient_id)
        status_value = result.get("status")
        if status_value in {CampaignRecipient.Status.SENT, CampaignRecipient.Status.DELIVERED, CampaignRecipient.Status.READ}:
            results["sent"] += 1
        elif status_value == CampaignRecipient.Status.QUEUED:
            results["queued"] += 1
        elif status_value == CampaignRecipient.Status.SKIPPED_OPTED_OUT:
            results["skipped_opted_out"] += 1
        elif status_value == CampaignRecipient.Status.SKIPPED_NO_CONSENT:
            results["skipped_no_consent"] += 1
        elif status_value == CampaignRecipient.Status.FAILED:
            results["failed"] += 1
    _finalize_campaign(tenant=tenant, campaign_id=campaign.pk)
    return {**results, **campaign_metrics(tenant=tenant, campaign=campaign)}


def sync_recipient_from_message(*, tenant, message):
    """Sincroniza a entrega de WhatsApp com o destinatario/campanha associada."""
    with tenant_context(tenant), transaction.atomic():
        recipient = (
            CampaignRecipient.objects.select_for_update()
            .select_related("campaign")
            .filter(message_id=message.pk)
            .first()
        )
        if recipient is None:
            return None
        recipient.status = _recipient_status_from_message(message)
        recipient.sent_at = message.sent_at or recipient.sent_at
        recipient.reason = (message.error_message or "")[:255] if message.status == "failed" else ""
        recipient.save(update_fields=["status", "sent_at", "reason", "updated_at"])
        _record_recipient_event(
            tenant, recipient, "recipient_status_updated", {"status": recipient.status}
        )
        _finalize_campaign(tenant=tenant, campaign_id=recipient.campaign_id)
        return recipient


def campaign_metrics(*, tenant, campaign: Campaign) -> dict:
    _assert_tenant(tenant, campaign, "A campanha")
    with tenant_context(tenant):
        qs = CampaignRecipient.objects.filter(campaign=campaign)
        return {
            "total": qs.count(),
            "pending": qs.filter(status=CampaignRecipient.Status.PENDING).count(),
            "queued": qs.filter(status=CampaignRecipient.Status.QUEUED).count(),
            "sent": qs.filter(status=CampaignRecipient.Status.SENT).count(),
            "delivered": qs.filter(status=CampaignRecipient.Status.DELIVERED).count(),
            "read": qs.filter(status=CampaignRecipient.Status.READ).count(),
            "failed": qs.filter(status=CampaignRecipient.Status.FAILED).count(),
            "skipped_opted_out": qs.filter(status=CampaignRecipient.Status.SKIPPED_OPTED_OUT).count(),
            "skipped_no_consent": qs.filter(status=CampaignRecipient.Status.SKIPPED_NO_CONSENT).count(),
        }


def create_content_item(
    *, tenant, actor, membership=None, title, body="", channel="whatsapp",
    status=ContentItem.Status.IDEA, scheduled_for=None
):
    resolved = _require(tenant, actor, membership, "content.manage")
    title = str(title or "").strip()
    if not title:
        raise ValidationError("O titulo e obrigatorio.")
    if status not in ContentItem.Status.values:
        raise ValidationError("Estado de conteudo invalido.")
    if scheduled_for and timezone.is_naive(scheduled_for):
        scheduled_for = timezone.make_aware(scheduled_for, timezone.get_current_timezone())
    with tenant_context(tenant, resolved):
        return ContentItem.objects.create(
            tenant=tenant,
            title=title,
            body=str(body or ""),
            channel=channel,
            status=status,
            scheduled_for=scheduled_for,
            published_at=timezone.now() if status == ContentItem.Status.PUBLISHED else None,
        )


def update_content_item(*, tenant, actor, membership=None, content_item: ContentItem, **fields):
    _assert_tenant(tenant, content_item, "O conteudo")
    resolved = _require(tenant, actor, membership, "content.manage")
    with tenant_context(tenant, resolved):
        item = ContentItem.objects.get(pk=content_item.pk)
        for field in ("title", "body", "channel", "scheduled_for"):
            if field in fields and fields[field] is not _UNSET:
                setattr(item, field, fields[field])
        if "status" in fields and fields["status"] is not _UNSET:
            if fields["status"] not in ContentItem.Status.values:
                raise ValidationError("Estado de conteudo invalido.")
            item.status = fields["status"]
            item.published_at = timezone.now() if item.status == ContentItem.Status.PUBLISHED else None
        item.save()
        return item
