"""Ligação entre mensagens inbound do WhatsApp e agentes IA associados ao canal."""

import logging
import unicodedata

from django.dispatch import receiver

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant
from apps.whatsapp.models import Message
from apps.whatsapp.signals import message_received

from .models import AIAgent
from .tasks import process_inbound_agent_message

logger = logging.getLogger(__name__)

_CONSENT_KEYWORDS = {
    "stop",
    "parar",
    "cancelar",
    "sair",
    "unsubscribe",
    "optout",
    "start",
    "comecar",
    "inscrever",
    "subscrever",
    "optin",
}


@receiver(message_received, dispatch_uid="knowledge.agent_message_received")
def on_message_received(
    sender,
    tenant_id=None,
    conversation_id=None,
    message_id=None,
    **kwargs,
):
    """Enfileira a resposta; chamadas aos providers nunca bloqueiam o webhook."""
    if not tenant_id or not conversation_id or not message_id:
        return
    try:
        tenant = Tenant._default_manager.get(pk=tenant_id)
        with tenant_context(tenant):
            message = (
                Message.objects.select_related("conversation", "conversation__channel")
                .filter(pk=message_id, direction=Message.Direction.INBOUND)
                .first()
            )
            if message is None or not message.body.strip():
                return
            normalized = unicodedata.normalize("NFKD", message.body.strip().casefold())
            normalized = "".join(
                character
                for character in normalized
                if not unicodedata.combining(character)
            )
            if normalized in _CONSENT_KEYWORDS:
                # O módulo de consentimento já responde a estas palavras-chave.
                return
            conversation = message.conversation
            if conversation.pk != conversation_id or conversation.assigned_to_id or conversation.ai_paused:
                return
            agent = (
                AIAgent.objects.filter(
                    tenant=tenant,
                    channel_id=conversation.channel_id,
                    channel__is_active=True,
                    is_active=True,
                    auto_attendance=True,
                )
                .order_by("created_at", "id")
                .first()
            )
            if agent is None:
                return
            process_inbound_agent_message.delay(
                tenant_id=tenant.pk,
                agent_id=agent.pk,
                conversation_id=conversation.pk,
                message_id=message.pk,
            )
    except Exception:
        logger.exception(
            "Falha ao enfileirar resposta do agente IA para mensagem inbound %s.",
            message_id,
        )
