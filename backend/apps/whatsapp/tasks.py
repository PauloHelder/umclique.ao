"""Tasks Celery do WhatsApp (contratos de eventos internos — API_SPECIFICATION.md §5)."""

import logging

from celery import shared_task
from django.db import IntegrityError
from django.utils import timezone

from apps.tenants.models import Tenant
from apps.tenants.tasks import TenantTask

from .models import Message, WhatsAppAccount
from .providers import ProviderError, get_provider
from .services import (
    build_outbound_message,
    mark_message_failed,
    mark_message_sent,
    process_webhook_event,
)

logger = logging.getLogger(__name__)


@shared_task(name="webhooks.process_meta_event", base=TenantTask, bind=True, max_retries=3)
def process_meta_event(self, *, webhook_event_id, tenant_id=None):
    """Processa um evento de webhook Meta/Evolution já persistido em `webhook_event`."""
    event = process_webhook_event(webhook_event_id, tenant_id=tenant_id)
    return {"webhook_event_id": webhook_event_id, "status": event.process_status if event else None}


@shared_task(name="webhooks.process_evolution_event", base=TenantTask, bind=True, max_retries=3)
def process_evolution_event(self, *, webhook_event_id, tenant_id=None):
    event = process_webhook_event(webhook_event_id, tenant_id=tenant_id)
    return {"webhook_event_id": webhook_event_id, "status": event.process_status if event else None}


@shared_task(name="conversations.send_message", base=TenantTask, bind=True, max_retries=3)
def send_conversation_message(self, *, tenant_id, conversation_id, message_id):
    """Envia ao provedor uma mensagem `queued` e actualiza o estado de entrega."""
    message = (
        Message.objects.select_related(
            "conversation__channel",
            "conversation__contact",
            "template",
            "sender",
        )
        .filter(pk=message_id, conversation_id=conversation_id)
        .first()
    )
    if message is None:
        logger.warning("Task de envio: mensagem %s não encontrada.", message_id)
        return {"status": "missing"}
    if message.status != Message.Status.QUEUED:
        return {"status": message.status, "provider_message_id": message.provider_message_id}

    tenant = Tenant._default_manager.get(pk=tenant_id)
    account = (
        WhatsAppAccount.objects.select_related("channel")
        .filter(channel_id=message.conversation.channel_id)
        .first()
    )
    if account is None:
        mark_message_failed(
            tenant=tenant,
            message=message,
            error_code="channel_not_configured",
            error_message="O canal não tem conta WhatsApp configurada.",
        )
        return {"status": Message.Status.FAILED}

    provider = get_provider(account)
    outbound = build_outbound_message(message)
    try:
        result = provider.send_message(account, outbound)
    except ProviderError as exc:
        if (
            exc.retryable
            and not getattr(self.request, "is_eager", False)
            and self.request.retries < self.max_retries
        ):
            countdown = min(30 * (2**self.request.retries), 600)
            logger.warning(
                "Envio WhatsApp %s falhou temporariamente (%s); nova tentativa em %ss.",
                message.public_id,
                exc.code or "provider_error",
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown) from exc
        mark_message_failed(
            tenant=tenant,
            message=message,
            error_code=exc.code or "provider_error",
            error_message=exc.message,
        )
        return {"status": Message.Status.FAILED}
    except Exception:
        logger.exception("Erro inesperado ao enviar a mensagem WhatsApp %s", message.public_id)
        mark_message_failed(
            tenant=tenant,
            message=message,
            error_code="internal_error",
            error_message="Erro interno ao enviar a mensagem.",
        )
        return {"status": Message.Status.FAILED}

    if not result.provider_message_id:
        mark_message_failed(
            tenant=tenant,
            message=message,
            error_code="invalid_response",
            error_message="O provedor não devolveu o identificador da mensagem.",
        )
        return {"status": Message.Status.FAILED}
    try:
        mark_message_sent(
            tenant=tenant,
            message=message,
            provider_message_id=result.provider_message_id[:80],
            status=result.status,
        )
    except IntegrityError:
        logger.exception("Identificador de mensagem do provedor duplicado.")
        mark_message_failed(
            tenant=tenant,
            message=message,
            error_code="duplicate_provider_id",
            error_message="O provedor devolveu um identificador de mensagem já existente.",
        )
        return {"status": Message.Status.FAILED}
    logger.info(
        "Mensagem WhatsApp %s enviada pelo provedor %s às %s.",
        message.public_id,
        account.provider,
        timezone.now().isoformat(),
    )
    return {"status": "sent", "provider_message_id": result.provider_message_id}
