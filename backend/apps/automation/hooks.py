"""Pontes seguras entre os modulos de dominio e o Automation Engine.

Qualquer falha ao disparar automacoes e registada em log e nunca quebra a operacao
principal (ex.: receber uma mensagem ou criar um contacto).
"""

import logging

from django.utils import timezone

from apps.tenants.context import tenant_context

from .models import WorkflowTrigger
from .services import emit_event

logger = logging.getLogger(__name__)


def _safe(callback):
    try:
        return callback()
    except Exception:
        logger.exception("Falha ao disparar evento de automacao.")
        return []


def contact_payload(contact) -> dict:
    return {
        "public_id": str(contact.public_id),
        "full_name": contact.full_name,
        "first_name": contact.first_name,
        "last_name": contact.last_name,
        "phone": contact.phone,
        "email": contact.email,
        "company": contact.company,
        "source": contact.source,
        "status": contact.status,
        "category": contact.category,
        "owner_id": contact.owner_id,
        "tags": list(contact.tags.values_list("name", flat=True)),
    }


def contact_created(contact):
    def run():
        with tenant_context(contact.tenant):
            data = contact_payload(contact)
            payload = {
                "contact_id": data["public_id"],
                "contact": data,
                "source": data["source"],
                "status": data["status"],
            }
            return emit_event(
                tenant=contact.tenant,
                event_type=WorkflowTrigger.EventType.CONTACT_CREATED,
                event_key=f"contact.created:{contact.public_id}",
                payload=payload,
                source_entity_type="contact",
                source_entity_id=contact.pk,
            )

    return _safe(run)


def lead_created(lead):
    def run():
        with tenant_context(lead.tenant):
            contact = lead.contact
            contact_data = contact_payload(contact) if contact is not None else {}
            payload = {
                "lead": {
                    "public_id": str(lead.public_id),
                    "title": lead.title,
                    "status": lead.status,
                    "origin": lead.origin,
                    "priority": lead.priority,
                    "interest_level": lead.interest_level,
                    "contact_id": str(contact.public_id) if contact else None,
                },
                "lead_id": str(lead.public_id),
                "status": lead.status,
                "origin": lead.origin,
                "contact_id": str(contact.public_id) if contact else None,
                "contact": contact_data,
            }
            return emit_event(
                tenant=lead.tenant,
                event_type=WorkflowTrigger.EventType.LEAD_CREATED,
                event_key=f"lead.created:{lead.public_id}",
                payload=payload,
                source_entity_type="lead",
                source_entity_id=lead.pk,
            )

    return _safe(run)


def entity_status_changed(*, tenant, entity_type: str, entity, from_status: str, to_status: str):
    def run():
        with tenant_context(tenant):
            entity_id = getattr(entity, "public_id", None) or entity.pk
            payload = {
                "entity_type": entity_type,
                "entity_id": str(entity_id),
                "from_status": from_status,
                "to_status": to_status,
                "status": to_status,
                "old_status": from_status,
            }
            if entity_type == "contact":
                data = contact_payload(entity)
                payload.update(
                    contact=data,
                    contact_id=data["public_id"],
                    source=data["source"],
                )
            elif entity_type == "lead":
                contact = entity.contact
                contact_data = contact_payload(contact) if contact is not None else {}
                payload.update(
                    lead={
                        "public_id": str(entity.public_id),
                        "title": entity.title,
                        "status": entity.status,
                        "origin": entity.origin,
                        "priority": entity.priority,
                    },
                    lead_id=str(entity.public_id),
                    contact_id=str(contact.public_id) if contact else None,
                    contact=contact_data,
                )
            elif entity_type == "conversation":
                from apps.whatsapp.models import Conversation

                conversation = (
                    Conversation.objects.select_related("contact", "channel")
                    .filter(pk=entity.pk)
                    .first()
                    or entity
                )
                contact = conversation.contact
                contact_data = contact_payload(contact) if contact is not None else {}
                payload.update(
                    conversation={
                        "public_id": str(conversation.public_id),
                        "status": conversation.status,
                        "assigned_to_id": conversation.assigned_to_id,
                        "channel_id": conversation.channel_id,
                    },
                    conversation_id=str(conversation.public_id),
                    contact_id=str(contact.public_id) if contact else None,
                    contact=contact_data,
                    channel_id=conversation.channel_id,
                    assigned_to_id=conversation.assigned_to_id,
                )
            elif entity_type == "task":
                contact = getattr(entity, "contact", None)
                contact_data = contact_payload(contact) if contact is not None else {}
                payload.update(
                    task={
                        "public_id": str(entity.public_id),
                        "title": entity.title,
                        "status": entity.status,
                        "priority": entity.priority,
                        "assignee_id": entity.assignee_id,
                    },
                    task_id=str(entity.public_id),
                    contact_id=str(contact.public_id) if contact else None,
                    contact=contact_data,
                )
            else:
                payload["entity"] = {"id": str(entity_id), "status": to_status}
            event_key = (
                f"entity.status_changed:{entity_type}:{entity_id}:{from_status}:{to_status}:"
                f"{timezone.now().isoformat()}"
            )
            return emit_event(
                tenant=tenant,
                event_type=WorkflowTrigger.EventType.STATUS_CHANGED,
                event_key=event_key,
                payload=payload,
                source_entity_type=entity_type,
                source_entity_id=getattr(entity, "pk", None),
            )

    return _safe(run)


def appointment_created(appointment):
    def run():
        with tenant_context(appointment.tenant):
            payload = {
                "appointment_id": str(appointment.public_id),
                "appointment": {
                    "public_id": str(appointment.public_id),
                    "status": appointment.status,
                    "service_id": getattr(appointment, "service_id", None),
                    "professional_id": getattr(appointment, "professional_id", None),
                    "start_at": (
                        appointment.start_at.isoformat()
                        if getattr(appointment, "start_at", None)
                        else None
                    ),
                },
                "contact_id": (
                    str(appointment.contact.public_id)
                    if getattr(appointment, "contact", None) is not None
                    else None
                ),
                "contact": (
                    contact_payload(appointment.contact)
                    if getattr(appointment, "contact", None) is not None
                    else {}
                ),
            }
            return emit_event(
                tenant=appointment.tenant,
                event_type=WorkflowTrigger.EventType.APPOINTMENT_CREATED,
                event_key=f"appointment.created:{appointment.public_id}",
                payload=payload,
                source_entity_type="appointment",
                source_entity_id=appointment.pk,
            )

    return _safe(run)


def subscription_changed(subscription, from_status: str, to_status: str):
    def run():
        with tenant_context(subscription.tenant):
            payload = {
                "entity_type": "subscription",
                "entity_id": str(subscription.pk),
                "from_status": from_status,
                "to_status": to_status,
                "status": to_status,
                "subscription_id": str(subscription.pk),
                "organization_id": subscription.organization_id,
                "plan_id": getattr(subscription, "plan_id", None),
            }
            return emit_event(
                tenant=subscription.tenant,
                event_type=WorkflowTrigger.EventType.SUBSCRIPTION_CHANGED,
                event_key=(
                    f"subscription.changed:{subscription.pk}:{from_status}:{to_status}:"
                    f"{timezone.now().isoformat()}"
                ),
                payload=payload,
                source_entity_type="subscription",
                source_entity_id=subscription.pk,
            )

    return _safe(run)


def scheduled_event(*, tenant, event_key: str, payload: dict | None = None):
    return _safe(
        lambda: emit_event(
            tenant=tenant,
            event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
            event_key=event_key,
            payload=payload or {},
            source_entity_type="schedule",
        )
    )
