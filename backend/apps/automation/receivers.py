"""Receptor interno: mensagens recebidas -> evento `message.received`."""

import logging

from django.dispatch import receiver

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant
from apps.whatsapp.models import Conversation, Message
from apps.whatsapp.signals import message_received

from .hooks import contact_payload
from .models import WorkflowTrigger
from .services import emit_event

logger = logging.getLogger(__name__)


@receiver(message_received, dispatch_uid="automation.message_received")
def on_message_received(sender, tenant_id=None, conversation_id=None, message_id=None, **kwargs):
    if not tenant_id:
        return
    try:
        tenant = Tenant._default_manager.get(pk=tenant_id)
        with tenant_context(tenant):
            conversation = (
                Conversation.objects.select_related("channel", "contact")
                .filter(pk=conversation_id)
                .first()
            )
            message = Message.objects.filter(pk=message_id).first()
            if conversation is None or message is None:
                return
            contact = conversation.contact
            contact_data = contact_payload(contact)
            payload = {
                "channel_id": conversation.channel_id,
                "channel": {
                    "id": conversation.channel_id,
                    "name": conversation.channel.name,
                },
                "conversation_id": str(conversation.public_id),
                "conversation": {
                    "public_id": str(conversation.public_id),
                    "status": conversation.status,
                    "assigned_to_id": conversation.assigned_to_id,
                },
                "message_id": str(message.public_id),
                "message": {
                    "public_id": str(message.public_id),
                    "body": message.body,
                    "type": message.message_type,
                    "direction": message.direction,
                },
                "message_body": message.body,
                "contact_id": str(contact.public_id),
                "contact": contact_data,
                "assigned_to_id": conversation.assigned_to_id,
            }
            emit_event(
                tenant=tenant,
                event_type=WorkflowTrigger.EventType.MESSAGE_RECEIVED,
                event_key=f"message.received:{message.public_id}",
                payload=payload,
                source_entity_type="message",
                source_entity_id=message.pk,
            )
    except Exception:
        logger.exception("Falha ao processar evento message.received para automacoes.")
