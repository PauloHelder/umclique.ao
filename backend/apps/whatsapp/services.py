"""Serviços do WhatsApp Management (PRD Módulo 04).

Toda a escrita recebe o tenant explícito e corre dentro de `tenant_context` (camada 3 —
DATABASE_DESIGN.md §1.1). Tokens nunca são registados em logs nem devolvidos em erros.
"""

import logging
import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.crm.models import Activity, Contact
from apps.crm.services import create_contact, log_activity, normalize_phone
from apps.notifications.services import notify
from apps.organizations.models import Membership
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch
from apps.tenants.models import Tenant

from .models import (
    Channel,
    Conversation,
    Message,
    WebhookEvent,
    WhatsAppAccount,
    WhatsAppTemplate,
)
from .providers import OutboundMessage, ProviderError, get_provider
from .providers.base import ProviderUnsupportedError
from .signals import message_received

logger = logging.getLogger(__name__)

PROVIDER_EVENT_META = WebhookEvent.Provider.META_WHATSAPP
PROVIDER_EVENT_EVOLUTION = WebhookEvent.Provider.EVOLUTION_API

# Códigos de erro Meta/Evolution que indicam problema sistémico da conta/canal.
SYSTEMIC_FAILURE_CODES = {
    "131031",  # conta bloqueada
    "131042",  # problema de pagamento
    "131056",  # limite de envio
    "133010",  # número não registado
    "368",  # bloqueio temporário
    "401",
    "403",
}

TEMPLATE_PLACEHOLDER_RE = re.compile(r"\{\{\s*(\d+)\s*\}\}")


class MessageIdempotencyConflict(Exception):
    """`client_message_id` repetido com um conteúdo diferente."""


def _assert_tenant(tenant, obj, label: str = "O registo") -> None:
    if obj.tenant_id != tenant.pk:
        raise TenantMismatch(f"{label} não pertence ao tenant indicado.")


def _normalize_base_url(value: str) -> str:
    value = (value or "").strip().rstrip("/")
    if not value:
        return ""
    if not value.startswith(("http://", "https://")):
        raise ValidationError("A URL da Evolution API tem de começar por http:// ou https://.")
    return value


def _clean_display_phone(value: str) -> str:
    if not value:
        return ""
    try:
        return normalize_phone(value)
    except ValidationError as exc:
        raise ValidationError(" ".join(exc.messages)) from None


def _ensure_channel_name(tenant, name: str, *, exclude_pk=None) -> None:
    name = (name or "").strip()
    if not name:
        raise ValidationError("O nome do canal é obrigatório.")
    if len(name) > 80:
        raise ValidationError("O nome do canal não pode ter mais de 80 caracteres.")
    qs = Channel.objects.filter(type=Channel.Type.WHATSAPP, name=name)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        raise ValidationError("Já existe um canal com este nome na organização.")


def _ensure_account_identifiers(
    tenant,
    *,
    provider: str,
    phone_number_id: str = "",
    instance_name: str = "",
    waba_id: str = "",
    exclude_pk=None,
) -> None:
    if provider == WhatsAppAccount.Provider.META_CLOUD:
        if not phone_number_id:
            raise ValidationError("O canal Meta exige o Phone Number ID.")
        if len(phone_number_id) > 40:
            raise ValidationError("O Phone Number ID não pode ter mais de 40 caracteres.")
        qs = WhatsAppAccount.objects.unscoped().filter(
            provider=WhatsAppAccount.Provider.META_CLOUD, phone_number_id=phone_number_id
        )
        if exclude_pk is not None:
            qs = qs.exclude(pk=exclude_pk)
        if qs.exists():
            raise ValidationError(
                "Já existe um canal com este Phone Number ID. Um número só pode estar "
                "associado a uma organização."
            )
    elif provider == WhatsAppAccount.Provider.EVOLUTION_API:
        if not instance_name:
            raise ValidationError("O canal Evolution API exige o nome da instância.")
        if len(instance_name) > 60:
            raise ValidationError("O nome da instância não pode ter mais de 60 caracteres.")
        qs = WhatsAppAccount.objects.unscoped().filter(
            provider=WhatsAppAccount.Provider.EVOLUTION_API, instance_name=instance_name
        )
        if exclude_pk is not None:
            qs = qs.exclude(pk=exclude_pk)
        if qs.exists():
            raise ValidationError(
                "Já existe um canal Evolution API com esta instância. Uma instância só pode "
                "estar associada a uma organização."
            )
    else:
        raise ValidationError("Provedor WhatsApp não suportado.")
    if waba_id and len(waba_id) > 40:
        raise ValidationError("O WABA ID não pode ter mais de 40 caracteres.")


# --- Canais e contas -------------------------------------------------------


@transaction.atomic
def create_channel(
    *,
    tenant,
    name: str,
    provider: str,
    phone_number_id: str = "",
    waba_id: str = "",
    display_phone: str = "",
    business_name: str = "",
    base_url: str = "",
    instance_name: str = "",
    token: str = "",
    webhook_secret: str = "",
    provider_config: dict | None = None,
) -> Channel:
    """Cria o canal, a conta WhatsApp associada e guarda as credenciais cifradas."""
    with tenant_context(tenant):
        from apps.billing.services import enforce_limit_if_subscribed, require_feature_if_subscribed

        require_feature_if_subscribed(tenant=tenant, feature="whatsapp")
        enforce_limit_if_subscribed(
            tenant=tenant,
            limit_key="channels",
            current_count=Channel.objects.filter(tenant=tenant).count(),
        )
        name = (name or "").strip()
        phone_number_id = (phone_number_id or "").strip()
        waba_id = (waba_id or "").strip()
        instance_name = (instance_name or "").strip()
        token = (token or "").strip()
        webhook_secret = (webhook_secret or "").strip()
        _ensure_channel_name(tenant, name)
        _ensure_account_identifiers(
            tenant,
            provider=provider,
            phone_number_id=phone_number_id,
            instance_name=instance_name,
            waba_id=waba_id,
        )
        display_phone = _clean_display_phone(display_phone)
        base_url = _normalize_base_url(base_url)
        if provider == WhatsAppAccount.Provider.META_CLOUD:
            if not token and not getattr(settings, "META_ACCESS_TOKEN", ""):
                raise ValidationError("O token de acesso Meta é obrigatório.")
        elif provider == WhatsAppAccount.Provider.EVOLUTION_API:
            if not base_url:
                raise ValidationError("A URL da Evolution API é obrigatória.")
            if not token and not getattr(settings, "EVOLUTION_API_KEY", ""):
                raise ValidationError("O token da Evolution API é obrigatório.")

        channel = Channel.objects.create(
            tenant=tenant,
            type=Channel.Type.WHATSAPP,
            name=name,
            status=Channel.Status.PENDING,
            is_active=True,
        )
        account = WhatsAppAccount(
            tenant=tenant,
            channel=channel,
            provider=provider,
            phone_number_id=phone_number_id,
            waba_id=waba_id,
            display_phone=display_phone,
            business_name=(business_name or "").strip()[:150],
            base_url=base_url,
            instance_name=instance_name,
            provider_config=provider_config or {},
            token_source=(
                WhatsAppAccount.TokenSource.EVOLUTION_API
                if provider == WhatsAppAccount.Provider.EVOLUTION_API
                else WhatsAppAccount.TokenSource.PERMANENT
            ),
        )
        if token:
            account.access_token = token
        if webhook_secret:
            account.webhook_secret = webhook_secret
        account.save()
        return channel


@transaction.atomic
def update_channel(
    *,
    tenant,
    channel: Channel,
    name: str | None = None,
    phone_number_id: str | None = None,
    waba_id: str | None = None,
    display_phone: str | None = None,
    business_name: str | None = None,
    base_url: str | None = None,
    instance_name: str | None = None,
    token: str | None = None,
    webhook_secret: str | None = None,
    provider_config: dict | None = None,
) -> Channel:
    """Actualiza dados do canal/conta. Credenciais vazias mantêm as actuais."""
    _assert_tenant(tenant, channel)
    with tenant_context(tenant):
        channel = Channel.objects.select_for_update().get(pk=channel.pk)
        account = WhatsAppAccount.objects.select_for_update().get(channel=channel)

        if name is not None:
            name = name.strip()
            _ensure_channel_name(tenant, name, exclude_pk=channel.pk)
            channel.name = name
        if phone_number_id is not None:
            account.phone_number_id = phone_number_id.strip()
        if waba_id is not None:
            account.waba_id = waba_id.strip()
        if display_phone is not None:
            account.display_phone = _clean_display_phone(display_phone)
        if business_name is not None:
            account.business_name = business_name.strip()[:150]
        if base_url is not None:
            account.base_url = _normalize_base_url(base_url)
        if instance_name is not None:
            account.instance_name = instance_name.strip()
        if provider_config is not None:
            account.provider_config = provider_config
        _ensure_account_identifiers(
            tenant,
            provider=account.provider,
            phone_number_id=account.phone_number_id,
            instance_name=account.instance_name,
            waba_id=account.waba_id,
            exclude_pk=account.pk,
        )
        if account.provider == WhatsAppAccount.Provider.META_CLOUD and not account.phone_number_id:
            raise ValidationError("O canal Meta exige o Phone Number ID.")
        if account.provider == WhatsAppAccount.Provider.EVOLUTION_API:
            if not account.base_url:
                raise ValidationError("A URL da Evolution API é obrigatória.")
            if not account.instance_name:
                raise ValidationError("O canal Evolution API exige o nome da instância.")
        if token:
            account.access_token = token.strip()
        if webhook_secret:
            account.webhook_secret = webhook_secret.strip()

        channel.save()
        account.save()
        return channel


@transaction.atomic
def set_channel_active(*, tenant, channel: Channel, active: bool) -> Channel:
    """Activa ou desactiva um canal (desactivar mantém histórico e credenciais)."""
    _assert_tenant(tenant, channel)
    with tenant_context(tenant):
        channel = Channel.objects.select_for_update().get(pk=channel.pk)
        channel.is_active = bool(active)
        channel.status = Channel.Status.PENDING if active else Channel.Status.DISCONNECTED
        channel.save(update_fields=["is_active", "status", "updated_at"])
        return channel


def sync_channel_status(*, tenant, channel: Channel):
    """Consulta o estado da ligação ao provedor e actualiza conta/canal."""
    _assert_tenant(tenant, channel)
    with tenant_context(tenant):
        channel = Channel.objects.select_related("whatsapp_account").get(pk=channel.pk)
        account = channel.whatsapp_account
    provider = get_provider(account)
    try:
        result = provider.sync_status(account)
    except ProviderError as exc:
        logger.warning(
            "Falha ao sincronizar o estado do canal WhatsApp %s: %s",
            channel.public_id,
            exc.message,
        )
        with tenant_context(tenant):
            Channel.objects.filter(pk=channel.pk).update(
                status=Channel.Status.DEGRADED, updated_at=timezone.now()
            )
        raise

    now = timezone.now()
    with tenant_context(tenant):
        account = WhatsAppAccount.objects.select_related("channel").get(pk=account.pk)
        if result.display_phone:
            account.display_phone = result.display_phone[:20]
        if result.business_name:
            account.business_name = result.business_name[:150]
        if result.quality_rating is not None:
            account.quality_rating = str(result.quality_rating)[:20]
        if result.messaging_limit_tier is not None:
            account.messaging_limit_tier = result.messaging_limit_tier
        account.last_sync_at = now
        account.save()
        status = result.status if result.status in Channel.Status.values else "connected"
        channel = Channel.objects.get(pk=channel.pk)
        channel.status = status
        channel.save(update_fields=["status", "updated_at"])
        return result


def sync_templates(*, tenant, channel: Channel) -> dict:
    """Sincroniza templates aprovados/pendentes da Meta. Evolution → erro."""
    _assert_tenant(tenant, channel)
    with tenant_context(tenant):
        channel = Channel.objects.select_related("whatsapp_account").get(pk=channel.pk)
        account = channel.whatsapp_account
        if account.provider != WhatsAppAccount.Provider.META_CLOUD:
            raise ProviderUnsupportedError(
                "provider_unsupported: a Evolution API não suporta templates oficiais da Meta."
            )
        provider = get_provider(account)
        items = provider.list_templates(account)
        now = timezone.now()
        created = updated = 0
        for item in items:
            values = {
                "name": item.name[:100],
                "language": (item.language or "pt")[:10],
                "category": (
                    item.category
                    if item.category in WhatsAppTemplate.Category.values
                    else WhatsAppTemplate.Category.UTILITY
                ),
                "status": (
                    item.status
                    if item.status in WhatsAppTemplate.Status.values
                    else WhatsAppTemplate.Status.PENDING
                ),
                "body": item.body,
                "header": item.header,
                "footer": item.footer,
                "variables": item.variables or [],
                "rejected_reason": (item.rejected_reason or "")[:255],
                "synced_at": now,
            }
            template = WhatsAppTemplate.objects.filter(
                whatsapp_account=account, meta_template_id=item.meta_template_id
            ).first()
            if template is None:
                WhatsAppTemplate.objects.create(
                    tenant=tenant,
                    whatsapp_account=account,
                    meta_template_id=item.meta_template_id[:60],
                    **values,
                )
                created += 1
            else:
                for field, value in values.items():
                    setattr(template, field, value)
                template.save()
                updated += 1
        account.last_sync_at = now
        account.save(update_fields=["last_sync_at", "updated_at"])
        return {"created": created, "updated": updated, "total": len(items)}


# --- Envio de mensagens ----------------------------------------------------


def _template_variable_map(template: WhatsAppTemplate, template_variables) -> dict[str, str]:
    """Normaliza variáveis do template para `{"1": "valor"}` e valida as obrigatórias."""
    indexes = []
    for item in template.variables or []:
        if isinstance(item, dict) and item.get("index") is not None:
            indexes.append(str(item["index"]))
        elif isinstance(item, int):
            indexes.append(str(item))
    if isinstance(template_variables, dict):
        provided = {
            str(key): str(value)
            for key, value in template_variables.items()
            if value not in (None, "")
        }
    elif isinstance(template_variables, (list, tuple)):
        provided = {
            str(index): str(value)
            for index, value in enumerate(template_variables, start=1)
            if value not in (None, "")
        }
    else:
        provided = {}
    missing = [index for index in indexes if index not in provided]
    if missing:
        raise ValidationError(
            "Faltam variáveis do template: " + ", ".join(f"{{{{{index}}}}}" for index in missing)
        )
    return provided


def _render_template_body(template: WhatsAppTemplate, values: dict[str, str]) -> str:
    def replace(match):
        return values.get(match.group(1), match.group(0))

    return TEMPLATE_PLACEHOLDER_RE.sub(replace, template.body or "")


def _check_service_window(conversation: Conversation) -> None:
    hours = getattr(settings, "WHATSAPP_SERVICE_WINDOW_HOURS", 24)
    start = timezone.now() - timedelta(hours=hours)
    last_inbound = (
        Message.objects.filter(conversation=conversation, direction=Message.Direction.INBOUND)
        .order_by("-created_at")
        .first()
    )
    if last_inbound is None or last_inbound.created_at < start:
        raise ValidationError(
            f"A janela de atendimento de {hours} horas terminou. "
            "Usa um template aprovado para reabrir a conversa."
        )


def _preview(body: str, message_type: str) -> str:
    text = (body or "").strip()
    if not text:
        text = {
            Message.MessageType.IMAGE: "[Imagem]",
            Message.MessageType.DOCUMENT: "[Documento]",
            Message.MessageType.AUDIO: "[Áudio]",
            Message.MessageType.VIDEO: "[Vídeo]",
            Message.MessageType.LOCATION: "[Localização]",
            Message.MessageType.TEMPLATE: "[Template]",
            Message.MessageType.INTERACTIVE: "[Interactiva]",
        }.get(message_type, "[Mensagem]")
    return text[:255]


def send_message(
    *,
    tenant,
    conversation: Conversation,
    sender=None,
    body: str = "",
    message_type: str = Message.MessageType.TEXT,
    media_url: str = "",
    media_meta: dict | None = None,
    template: WhatsAppTemplate | None = None,
    template_name: str = "",
    template_language: str = "",
    template_variables=None,
    client_message_id: str = "",
    sender_type: str | None = None,
    enforce_window: bool = True,
) -> Message:
    """Regista a mensagem enviada e agenda o envio pelo provedor (task Celery)."""
    _assert_tenant(tenant, conversation, "A conversa")
    media_meta = media_meta or {}
    template_variables = template_variables or {}
    body = body or ""
    message_type = message_type or Message.MessageType.TEXT

    with tenant_context(tenant):
        conversation = (
            Conversation.objects.select_related("channel", "contact")
            .filter(pk=conversation.pk)
            .first()
        )
        if conversation is None:
            raise ValidationError("Conversa não encontrada na organização.")
        account = (
            WhatsAppAccount.objects.select_related("channel")
            .filter(channel=conversation.channel)
            .first()
        )
        if account is None:
            raise ValidationError("O canal não tem conta WhatsApp configurada.")
        if not conversation.channel.is_active:
            raise ValidationError("O canal está desactivado.")
        if conversation.status not in (
            Conversation.Status.OPEN,
            Conversation.Status.PENDING,
        ):
            raise ValidationError(
                "A conversa está fechada. Abre uma nova conversa para enviar mensagens."
            )

        from apps.billing.services import (
            enforce_limit_if_subscribed,
            get_current_subscription,
            require_feature_if_subscribed,
        )

        require_feature_if_subscribed(tenant=tenant, feature="whatsapp")
        subscription = get_current_subscription(tenant=tenant)
        if subscription is not None:
            has_period_outbound = Message.objects.filter(
                conversation=conversation,
                direction=Message.Direction.OUTBOUND,
                created_at__gte=subscription.current_period_start,
            ).exists()
            if not has_period_outbound:
                used_conversations = (
                    Message.objects.filter(
                        direction=Message.Direction.OUTBOUND,
                        created_at__gte=subscription.current_period_start,
                    )
                    .values("conversation_id")
                    .distinct()
                    .count()
                )
                enforce_limit_if_subscribed(
                    tenant=tenant,
                    limit_key="conversations_monthly",
                    current_count=used_conversations,
                )

        if sender_type is None:
            sender_type = (
                Message.SenderType.AGENT if sender is not None else Message.SenderType.SYSTEM
            )

        resolved_template = None
        if message_type == Message.MessageType.TEMPLATE or template or template_name:
            if account.provider != WhatsAppAccount.Provider.META_CLOUD:
                raise ProviderUnsupportedError(
                    "provider_unsupported: a Evolution API não suporta templates oficiais da Meta."
                )
            if template is None:
                qs = WhatsAppTemplate.objects.filter(whatsapp_account=account, name=template_name)
                if template_language:
                    qs = qs.filter(language=template_language)
                resolved_template = (
                    qs.filter(status=WhatsAppTemplate.Status.APPROVED)
                    .order_by("-synced_at", "id")
                    .first()
                )
                if resolved_template is None:
                    raise ValidationError("Template aprovado não encontrado para este canal.")
            else:
                _assert_tenant(tenant, template, "O template")
                resolved_template = WhatsAppTemplate.objects.filter(
                    pk=template.pk, whatsapp_account=account
                ).first()
                if resolved_template is None:
                    raise ValidationError("O template não pertence a este canal.")
                if resolved_template.status != WhatsAppTemplate.Status.APPROVED:
                    raise ValidationError("O template não está aprovado.")
            template_variables = _template_variable_map(resolved_template, template_variables)
            template = resolved_template
            message_type = Message.MessageType.TEMPLATE
            body = body or _render_template_body(resolved_template, template_variables)
        else:
            if message_type == Message.MessageType.TEXT:
                if not body.strip():
                    raise ValidationError("A mensagem não pode estar vazia.")
            elif message_type in (
                Message.MessageType.IMAGE,
                Message.MessageType.DOCUMENT,
                Message.MessageType.AUDIO,
                Message.MessageType.VIDEO,
            ):
                if not media_url and not media_meta.get("media_id") and not media_meta.get("id"):
                    raise ValidationError("Indica o URL ou identificador do ficheiro de media.")
            elif message_type == Message.MessageType.LOCATION:
                if media_meta.get("latitude") in (None, "") or media_meta.get("longitude") in (
                    None,
                    "",
                ):
                    raise ValidationError("Indica a latitude e a longitude da localização.")
            elif message_type not in Message.MessageType.values:
                raise ValidationError("Tipo de mensagem inválido.")
            if message_type != Message.MessageType.TEMPLATE and enforce_window:
                _check_service_window(conversation)

        client_message_id = (client_message_id or "").strip() or f"msg-{uuid.uuid4().hex}"
        existing = Message.objects.filter(client_message_id=client_message_id).first()
        if existing is not None:
            same = (
                existing.conversation_id == conversation.pk
                and existing.direction == Message.Direction.OUTBOUND
                and existing.message_type == message_type
                and existing.body == body
                and existing.media_url == media_url
                and existing.template_id == (template.pk if template else None)
            )
            if not same:
                raise MessageIdempotencyConflict(
                    "Já existe uma mensagem com este client_message_id e conteúdo diferente."
                )
            return existing

        now = timezone.now()
        with transaction.atomic():
            message = Message.objects.create(
                tenant=tenant,
                conversation=conversation,
                contact=conversation.contact,
                direction=Message.Direction.OUTBOUND,
                sender_type=sender_type,
                sender=sender,
                client_message_id=client_message_id[:80],
                message_type=message_type,
                body=body,
                media_url=media_url or "",
                media_meta=media_meta,
                template=template,
                template_variables=template_variables,
                status=Message.Status.QUEUED,
            )
            Conversation.objects.filter(pk=conversation.pk).update(
                last_message_at=now,
                last_message_preview=_preview(body, message_type),
                updated_at=now,
            )
            if conversation.first_response_at is None:
                Conversation.objects.filter(pk=conversation.pk).update(first_response_at=now)
            Contact.objects.filter(pk=conversation.contact_id).update(last_interaction_at=now)
            log_activity(
                tenant=tenant,
                contact=conversation.contact,
                type=Activity.Type.MESSAGE,
                description="Mensagem enviada via WhatsApp (em fila).",
                actor=sender,
                metadata={
                    "message_id": str(message.public_id),
                    "conversation_id": str(conversation.public_id),
                    "client_message_id": client_message_id,
                },
            )
        conversation_id = conversation.pk
        message_id = message.pk

    # Agenda o envio fora do contexto/atomic para o callback existir já em testes.
    try:
        from .tasks import send_conversation_message

        send_conversation_message.delay(
            tenant_id=tenant.pk, conversation_id=conversation_id, message_id=message_id
        )
    except Exception:
        logger.exception("Não foi possível agendar o envio da mensagem WhatsApp %s", message_id)
    with tenant_context(tenant):
        refreshed = Message.objects.filter(pk=message.pk).first()
        return refreshed or message


def build_outbound_message(message: Message) -> OutboundMessage:
    conversation = message.conversation
    template = message.template
    return OutboundMessage(
        to=conversation.contact.phone,
        message_type=message.message_type,
        body=message.body,
        media_url=message.media_url,
        media_meta=message.media_meta or {},
        template_name=template.name if template else "",
        template_language=template.language if template else "",
        template_variables=message.template_variables or {},
    )


# --- Notificações e falhas -------------------------------------------------


def _notify_channel_admins(*, tenant, title: str, body: str) -> None:
    memberships = (
        Membership.objects.filter(status=Membership.Status.ACTIVE, role__key__in=("owner", "admin"))
        .select_related("user")
        .distinct()
    )
    seen: set[int] = set()
    for membership in memberships:
        if membership.user_id in seen:
            continue
        seen.add(membership.user_id)
        try:
            notify(
                tenant=tenant,
                user=membership.user,
                type="whatsapp.channel",
                title=title[:120],
                body=body,
                link="/whatsapp/channels/",
            )
        except Exception:
            logger.exception(
                "Falha ao criar notificação de WhatsApp para membership %s", membership.pk
            )


def _mark_channel_degraded(*, tenant, channel_id, reason: str) -> None:
    if not channel_id:
        return
    channel = Channel.objects.filter(pk=channel_id).first()
    if channel is None or not channel.is_active:
        return
    if channel.status == Channel.Status.DEGRADED:
        return
    channel.status = Channel.Status.DEGRADED
    channel.save(update_fields=["status", "updated_at"])
    _notify_channel_admins(
        tenant=tenant,
        title="Canal WhatsApp degradado",
        body=f"O canal {channel.name} foi marcado como degradado: {reason}",
    )


def _sync_marketing_campaign_message(*, tenant, message: Message) -> None:
    """Propaga estados de entrega ao módulo Marketing sem acoplamento de import."""
    try:
        from apps.marketing.services import sync_recipient_from_message

        sync_recipient_from_message(tenant=tenant, message=message)
    except Exception:
        logger.exception("Falha ao sincronizar destinatario de campanha da mensagem %s", message.pk)


def _apply_failure_to_message(
    *,
    tenant,
    message: Message,
    error_code: str,
    error_message: str,
    notify_sender: bool = False,
) -> Message:
    code = (error_code or "provider_error")[:40]
    text = (error_message or "Falha no envio da mensagem.")[:1000]
    Message.objects.filter(pk=message.pk).update(
        status=Message.Status.FAILED, error_code=code, error_message=text
    )
    logger.warning(
        "Mensagem WhatsApp %s falhou (canal=%s, código=%s)",
        message.public_id,
        message.conversation.channel_id,
        code,
    )
    if code in SYSTEMIC_FAILURE_CODES or code in ("provider_error", "network_error"):
        _mark_channel_degraded(
            tenant=tenant, channel_id=message.conversation.channel_id, reason=text[:180]
        )
    if notify_sender and message.sender_id:
        try:
            notify(
                tenant=tenant,
                user=message.sender,
                type="whatsapp.message_failed",
                title="Mensagem WhatsApp não enviada",
                body=text[:500],
                link="/whatsapp/",
            )
        except Exception:
            logger.exception("Falha ao notificar o remetente da mensagem %s", message.pk)
    refreshed = Message.objects.filter(pk=message.pk).first()
    refreshed = refreshed or message
    _sync_marketing_campaign_message(tenant=tenant, message=refreshed)
    return refreshed


def mark_message_failed(
    *, tenant, message: Message, error_code: str, error_message: str
) -> Message:
    """Regista a falha de envio de uma mensagem (chamado pela task de envio)."""
    _assert_tenant(tenant, message, "A mensagem")
    with tenant_context(tenant):
        message = (
            Message.objects.select_related("conversation", "sender").filter(pk=message.pk).first()
        )
        if message is None:
            raise ValidationError("Mensagem não encontrada.")
        return _apply_failure_to_message(
            tenant=tenant,
            message=message,
            error_code=error_code,
            error_message=error_message,
            notify_sender=True,
        )


def mark_message_sent(
    *, tenant, message: Message, provider_message_id: str, status: str = "sent"
) -> Message:
    """Confirma o envio: guarda o id do provedor e o estado inicial."""
    _assert_tenant(tenant, message, "A mensagem")
    with tenant_context(tenant):
        message = Message.objects.filter(pk=message.pk).first()
        if message is None:
            raise ValidationError("Mensagem não encontrada.")
        new_status = status if status in (Message.Status.SENT, Message.Status.DELIVERED) else "sent"
        now = timezone.now()
        fields = {
            "provider_message_id": provider_message_id,
            "status": new_status,
            "sent_at": now,
            "error_code": "",
            "error_message": "",
        }
        if new_status == Message.Status.DELIVERED:
            fields["delivered_at"] = now
        Message.objects.filter(pk=message.pk).update(**fields)
        refreshed = Message.objects.get(pk=message.pk)
        _sync_marketing_campaign_message(tenant=tenant, message=refreshed)
        return refreshed


# --- Contas e templates a partir de webhooks -------------------------------


def _apply_account_update(*, tenant, account: WhatsAppAccount, update) -> None:
    changed: list[str] = []
    if update.quality_rating is not None and update.quality_rating != account.quality_rating:
        account.quality_rating = str(update.quality_rating)[:20]
        changed.append("qualidade")
    if (
        update.messaging_limit_tier is not None
        and update.messaging_limit_tier != account.messaging_limit_tier
    ):
        account.messaging_limit_tier = update.messaging_limit_tier
        changed.append("limite de envio")
    account.last_sync_at = timezone.now()
    account.save()

    channel = account.channel
    status = update.status if update.status in Channel.Status.values else None
    status_changed = False
    if status and channel.status != status:
        channel.status = status
        channel.save(update_fields=["status", "updated_at"])
        status_changed = True
        changed.append(f"estado {channel.get_status_display().lower()}")

    if status_changed or any(part in ("qualidade", "limite de envio") for part in changed):
        summary = ", ".join(changed) or "actualização de conta"
        _notify_channel_admins(
            tenant=tenant,
            title="Actualização da conta WhatsApp",
            body=f"Canal {channel.name}: {summary}.",
        )
    if status in (Channel.Status.DEGRADED, Channel.Status.DISCONNECTED):
        logger.warning("Conta WhatsApp do canal %s passou a %s", channel.pk, status)


def _apply_template_update(*, tenant, account: WhatsAppAccount, update) -> None:
    template = WhatsAppTemplate.objects.filter(
        whatsapp_account=account, meta_template_id=update.meta_template_id
    ).first()
    if template is None and update.name:
        qs = WhatsAppTemplate.objects.filter(whatsapp_account=account, name=update.name)
        if update.language:
            qs = qs.filter(language=update.language)
        template = qs.first()
    if template is None:
        logger.info(
            "Evento de template %s sem template correspondente na conta %s",
            update.meta_template_id,
            account.pk,
        )
        return
    if update.status in WhatsAppTemplate.Status.values:
        template.status = update.status
    if update.rejected_reason:
        template.rejected_reason = update.rejected_reason[:255]
    template.save(update_fields=["status", "rejected_reason", "updated_at"])


def _resolve_contact(*, tenant, phone: str, profile_name: str) -> Contact | None:
    try:
        normalized = normalize_phone(phone)
    except ValidationError:
        digits = re.sub(r"\D", "", phone or "")
        if not digits:
            logger.warning("Mensagem WhatsApp recebida sem telefone válido.")
            return None
        normalized = f"+{digits}"
    contact = Contact.objects.filter(phone=normalized).first()
    if contact is not None:
        return contact
    name = (profile_name or "").strip() or f"WhatsApp {normalized[-4:]}"
    parts = name.split(None, 1)
    first_name = parts[0][:80]
    last_name = parts[1][:80] if len(parts) > 1 else ""
    try:
        contact = create_contact(
            tenant=tenant,
            first_name=first_name,
            last_name=last_name,
            phone=normalized,
            source=Contact.Source.WHATSAPP,
        )
    except ValidationError:
        return Contact.objects.filter(phone=normalized).first()
    return contact


def _process_inbound_message(
    *, tenant, channel: Channel, inbound, webhook_event: WebhookEvent | None
) -> Message | None:
    contact = _resolve_contact(
        tenant=tenant, phone=inbound.from_phone, profile_name=inbound.profile_name
    )
    if contact is None:
        return None
    provider_id = (inbound.provider_message_id or "")[:80]
    if provider_id and Message.objects.filter(provider_message_id=provider_id).exists():
        return Message.objects.filter(provider_message_id=provider_id).first()

    now = timezone.now()
    received_at = inbound.timestamp or now
    message_type = (
        inbound.message_type
        if inbound.message_type in Message.MessageType.values
        else Message.MessageType.SYSTEM
    )
    preview = _preview(inbound.body, message_type)
    with transaction.atomic():
        active_statuses = [Conversation.Status.OPEN, Conversation.Status.PENDING]
        conversation = Conversation.objects.filter(
            channel=channel, contact=contact, status__in=active_statuses
        ).first()
        if conversation is None:
            # Reabertura pelo cliente: uma conversa resolvida volta a `open` em vez de
            # criar outra (PRD Módulo 05). Conversas `closed` exigem nova conversa.
            resolved = (
                Conversation.objects.filter(
                    channel=channel,
                    contact=contact,
                    status=Conversation.Status.RESOLVED,
                )
                .order_by("-resolved_at", "-id")
                .first()
            )
            if resolved is not None:
                try:
                    with transaction.atomic():
                        reopened = Conversation.objects.filter(
                            pk=resolved.pk, status=Conversation.Status.RESOLVED
                        ).update(
                            status=Conversation.Status.OPEN,
                            resolved_at=None,
                            closed_at=None,
                            is_unread=True,
                            updated_at=now,
                        )
                except IntegrityError:
                    reopened = 0
                if reopened:
                    resolved.status = Conversation.Status.OPEN
                    resolved.resolved_at = None
                    resolved.closed_at = None
                    resolved.is_unread = True
                    resolved.updated_at = now
                    conversation = resolved
                else:
                    conversation = Conversation.objects.filter(
                        channel=channel, contact=contact, status__in=active_statuses
                    ).first()
        if conversation is None:
            try:
                with transaction.atomic():
                    conversation = Conversation.objects.create(
                        tenant=tenant,
                        channel=channel,
                        contact=contact,
                        status=Conversation.Status.OPEN,
                        opened_at=received_at,
                        last_message_at=received_at,
                        last_message_preview=preview,
                        is_unread=True,
                    )
            except IntegrityError:
                conversation = Conversation.objects.get(
                    channel=channel,
                    contact=contact,
                    status__in=active_statuses,
                )
        try:
            with transaction.atomic():
                message = Message.objects.create(
                    tenant=tenant,
                    conversation=conversation,
                    contact=contact,
                    direction=Message.Direction.INBOUND,
                    sender_type=Message.SenderType.CONTACT,
                    provider_message_id=provider_id,
                    message_type=message_type,
                    body=inbound.body or "",
                    media_url=inbound.media_url or "",
                    media_meta=inbound.media_meta or {},
                    status=Message.Status.DELIVERED,
                    sent_at=received_at,
                    delivered_at=received_at,
                    webhook_event=webhook_event,
                )
        except IntegrityError:
            existing = Message.objects.filter(provider_message_id=provider_id).first()
            if existing is not None:
                return existing
            raise
        last_at = (
            max(conversation.last_message_at, received_at)
            if conversation.last_message_at
            else received_at
        )
        Conversation.objects.filter(pk=conversation.pk).update(
            last_message_at=last_at,
            last_message_preview=preview,
            is_unread=True,
            updated_at=now,
        )
        if contact.last_interaction_at is None or received_at > contact.last_interaction_at:
            Contact.objects.filter(pk=contact.pk).update(last_interaction_at=received_at)
        log_activity(
            tenant=tenant,
            contact=contact,
            type=Activity.Type.MESSAGE,
            description=f"Mensagem recebida via WhatsApp: {preview}",
            metadata={
                "message_id": str(message.public_id),
                "conversation_id": str(conversation.public_id),
            },
        )
    message_received.send(
        sender=Message,
        tenant_id=tenant.pk,
        conversation_id=conversation.pk,
        message_id=message.pk,
    )
    try:
        from apps.marketing.models import ContactConsent
        from apps.marketing.services import update_whatsapp_consent_from_keyword

        consent = update_whatsapp_consent_from_keyword(
            tenant=tenant,
            contact=contact,
            body=inbound.body,
        )
        if consent is not None:
            acknowledgement = (
                "As comunicacoes de marketing foram canceladas."
                if consent.status == ContactConsent.Status.OPTED_OUT
                else "Voltaste a autorizar comunicacoes de marketing."
            )
            try:
                send_message(
                    tenant=tenant,
                    conversation=conversation,
                    body=acknowledgement,
                    sender_type=Message.SenderType.SYSTEM,
                    client_message_id=f"consent-keyword-{message.pk}",
                )
            except Exception:
                logger.exception("Falha ao confirmar a alteracao de consentimento por WhatsApp.")
    except Exception:
        logger.exception("Falha ao processar palavra-chave de consentimento WhatsApp.")
    return message


STATUS_ORDER = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}


def _apply_status_update(*, tenant, status_update) -> Message | None:
    message = (
        Message.objects.select_related("conversation", "sender")
        .filter(provider_message_id=status_update.provider_message_id)
        .first()
    )
    if message is None:
        logger.info(
            "Actualização de estado para mensagem desconhecida: %s",
            status_update.provider_message_id,
        )
        return None
    current = message.status
    new = status_update.status
    if new == "failed":
        if current in (Message.Status.DELIVERED, Message.Status.READ):
            return message
    elif new in STATUS_ORDER:
        if current == Message.Status.FAILED:
            return message
        if STATUS_ORDER[new] <= STATUS_ORDER.get(current, -1):
            return message
    else:
        return message

    timestamp = status_update.timestamp or timezone.now()
    fields: dict = {"status": new}
    if new == "sent":
        fields["sent_at"] = timestamp
    elif new == "delivered":
        fields["delivered_at"] = timestamp
        if message.sent_at is None:
            fields["sent_at"] = timestamp
    elif new == "read":
        fields["read_at"] = timestamp
        if message.delivered_at is None:
            fields["delivered_at"] = timestamp
        if message.sent_at is None:
            fields["sent_at"] = timestamp
    elif new == "failed":
        fields["error_code"] = (status_update.error_code or "provider_error")[:40]
        fields["error_message"] = (status_update.error_message or "Falha reportada pelo provedor.")[
            :1000
        ]
    Message.objects.filter(pk=message.pk).update(**fields)

    if new == "failed":
        _mark_channel_degraded(
            tenant=tenant,
            channel_id=message.conversation.channel_id,
            reason=fields["error_message"][:180],
        )
    refreshed = Message.objects.filter(pk=message.pk).first()
    if refreshed is not None:
        _sync_marketing_campaign_message(tenant=tenant, message=refreshed)
    return refreshed


# --- Webhooks: ingestão, resolução e processamento -------------------------


def resolve_account_for_payload(provider_key: str, payload: dict, *, tenant=None):
    """Resolve a conta WhatsApp a partir dos identificadores do payload (sem tenant)."""
    if not isinstance(payload, dict):
        return None
    provider = get_provider(provider_key)
    lookup = provider.account_lookup(payload) or {}
    if not lookup:
        return None
    qs = WhatsAppAccount.objects.unscoped().select_related("channel", "tenant")
    if tenant is not None:
        qs = qs.filter(tenant_id=tenant.pk)
    if str(provider_key) in ("meta_cloud", "meta_whatsapp"):
        qs = qs.filter(provider=WhatsAppAccount.Provider.META_CLOUD)
        if lookup.get("phone_number_id"):
            # O phone_number_id identifica o número exacto; não se faz fallback para o
            # WABA quando ele existe (o WABA pode ter vários números/canais).
            return qs.filter(phone_number_id=lookup["phone_number_id"]).order_by("pk").first()
        if lookup.get("waba_id"):
            return qs.filter(waba_id=lookup["waba_id"]).order_by("pk").first()
        return None
    qs = qs.filter(provider=WhatsAppAccount.Provider.EVOLUTION_API)
    if lookup.get("instance_name"):
        return qs.filter(instance_name=lookup["instance_name"]).order_by("pk").first()
    return None


def record_rejected_webhook(
    *, provider_key: str, payload, event_type: str = "", error_message: str = ""
) -> WebhookEvent:
    """Regista um webhook rejeitado (assinatura/token inválidos) sem o associar a tenant."""
    event = WebhookEvent.objects.create(
        provider=provider_key,
        provider_event_id=None,
        event_type=event_type if event_type in WebhookEvent.EventType.values else "unknown",
        payload=payload if isinstance(payload, dict) else {"raw": str(payload)[:2000]},
        signature_valid=False,
        process_status=WebhookEvent.ProcessStatus.SKIPPED,
        error_message=(error_message or "Assinatura inválida.")[:1000],
        processed_at=timezone.now(),
    )
    logger.warning("Webhook %s rejeitado: %s", provider_key, error_message or "assinatura inválida")
    return event


def record_webhook_event(
    *,
    provider_key: str,
    event_id: str,
    event_type: str,
    payload: dict,
    account=None,
) -> tuple[WebhookEvent, bool]:
    """Persiste o evento antes de processar. Devolve `(evento, criado)`.

    Se `provider_event_id` já existir, devolve o existente (`criado=False`) — o evento
    duplicado não é processado novamente.
    """
    event_id = (event_id or "")[:80]
    if event_id:
        existing = WebhookEvent.objects.filter(
            provider=provider_key, provider_event_id=event_id
        ).first()
        if existing is not None:
            return existing, False
    try:
        with transaction.atomic():
            event = WebhookEvent.objects.create(
                provider=provider_key,
                provider_event_id=event_id or None,
                event_type=event_type if event_type in WebhookEvent.EventType.values else "unknown",
                payload=payload if isinstance(payload, dict) else {},
                signature_valid=True,
                tenant=account.tenant if account is not None else None,
                channel=account.channel if account is not None else None,
                process_status=WebhookEvent.ProcessStatus.RECEIVED,
            )
        return event, True
    except IntegrityError:
        existing = WebhookEvent.objects.filter(
            provider=provider_key, provider_event_id=event_id
        ).first()
        if existing is not None:
            return existing, False
        raise


def enqueue_webhook_event(event: WebhookEvent) -> None:
    """Envia o evento para a fila Celery respectiva (task estável por provedor)."""
    from .tasks import process_evolution_event, process_meta_event

    if event.tenant_id is None:
        WebhookEvent.objects.filter(pk=event.pk).update(
            process_status=WebhookEvent.ProcessStatus.SKIPPED,
            error_message="Conta WhatsApp não identificada para o evento.",
            processed_at=timezone.now(),
        )
        logger.warning("Webhook %s sem tenant resolvido — ignorado.", event.pk)
        return
    if event.provider == PROVIDER_EVENT_META:
        process_meta_event.delay(webhook_event_id=event.pk, tenant_id=event.tenant_id)
    else:
        process_evolution_event.delay(webhook_event_id=event.pk, tenant_id=event.tenant_id)


def process_webhook_event(
    webhook_event_id: int, *, tenant_id: int | None = None
) -> WebhookEvent | None:
    """Processa um `WebhookEvent` persistido (idempotente)."""
    event = WebhookEvent.objects.filter(pk=webhook_event_id).first()
    if event is None:
        logger.warning("WebhookEvent %s não existe.", webhook_event_id)
        return None
    if not event.signature_valid:
        return event
    if event.process_status in (
        WebhookEvent.ProcessStatus.PROCESSED,
        WebhookEvent.ProcessStatus.DUPLICATE,
        WebhookEvent.ProcessStatus.SKIPPED,
    ):
        return event
    if tenant_id is not None and event.tenant_id is None:
        WebhookEvent.objects.filter(pk=event.pk).update(tenant_id=tenant_id)

    try:
        account = None
        tenant_obj = None
        if event.tenant_id is not None:
            tenant_obj = Tenant._default_manager.filter(pk=event.tenant_id).first()
        if event.channel_id is not None:
            channel = (
                Channel.objects.unscoped()
                .select_related("whatsapp_account__tenant")
                .filter(pk=event.channel_id)
                .first()
            )
            if channel is not None and hasattr(channel, "whatsapp_account"):
                account = channel.whatsapp_account
        if account is None:
            account = resolve_account_for_payload(
                event.provider, event.payload or {}, tenant=tenant_obj
            )
            if account is not None:
                event.tenant_id = account.tenant_id
                event.channel_id = account.channel_id
                WebhookEvent.objects.filter(pk=event.pk).update(
                    tenant_id=event.tenant_id, channel_id=event.channel_id
                )
                tenant_obj = account.tenant
        if account is None or tenant_obj is None:
            WebhookEvent.objects.filter(pk=event.pk).update(
                process_status=WebhookEvent.ProcessStatus.SKIPPED,
                error_message="Conta WhatsApp não identificada para o evento.",
                processed_at=timezone.now(),
            )
            logger.warning("Webhook %s ignorado: conta WhatsApp não encontrada.", event.pk)
            return WebhookEvent.objects.get(pk=event.pk)

        account_id = account.pk
        channel_id = account.channel_id
        with tenant_context(tenant_obj):
            account = WhatsAppAccount.objects.select_related("channel").get(pk=account_id)
            channel = Channel.objects.get(pk=channel_id)
            provider = get_provider(account)
            parsed = provider.process_webhook(event.payload or {})
            if parsed.is_empty:
                # Eventos sem acções mapeadas (ex.: mensagens próprias/ecos) são aceites.
                pass
            for inbound in parsed.messages:
                _process_inbound_message(
                    tenant=tenant_obj, channel=channel, inbound=inbound, webhook_event=event
                )
            for status_update in parsed.statuses:
                _apply_status_update(tenant=tenant_obj, status_update=status_update)
            if parsed.account_update is not None:
                _apply_account_update(
                    tenant=tenant_obj, account=account, update=parsed.account_update
                )
            for template_update in parsed.template_updates:
                _apply_template_update(tenant=tenant_obj, account=account, update=template_update)
            WebhookEvent.objects.filter(pk=event.pk).update(
                process_status=WebhookEvent.ProcessStatus.PROCESSED,
                error_message="",
                processed_at=timezone.now(),
            )
    except Exception as exc:
        logger.exception("Falha ao processar o webhook %s", webhook_event_id)
        WebhookEvent.objects.filter(pk=event.pk).update(
            process_status=WebhookEvent.ProcessStatus.FAILED,
            error_message=str(exc)[:1000],
            processed_at=timezone.now(),
        )
    return WebhookEvent.objects.get(pk=event.pk)
