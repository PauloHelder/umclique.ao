"""Tasks Celery do modulo Knowledge Base & AI."""

import logging

from celery import shared_task
from django.db import IntegrityError

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant
from apps.tenants.tasks import TenantTask
from apps.whatsapp.models import Conversation, Message

from . import services
from .models import AIAgent, AIAgentExecution, KnowledgeDocument

logger = logging.getLogger(__name__)


@shared_task(name="knowledge.process_document", base=TenantTask, bind=True, max_retries=3)
def process_document(self, *, tenant_id, document_id):
    tenant = Tenant._default_manager.get(pk=tenant_id)
    try:
        with tenant_context(tenant):
            document = KnowledgeDocument.objects.filter(pk=document_id).first()
            if document is None:
                return {"status": "missing", "document_id": document_id}
            result = services.process_document(tenant=tenant, document=document)
            return {"status": result.processing_status, "document_id": result.pk, "chunk_count": result.chunk_count}
    except Exception as exc:
        if not getattr(self.request, "is_eager", False) and self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=min(30 * (2 ** self.request.retries), 300)) from exc
        logger.exception("Falha ao processar documento %s (tenant %s)", document_id, tenant_id)
        return {"status": "failed", "document_id": document_id}


@shared_task(
    name="knowledge.process_inbound_agent_message",
    base=TenantTask,
    bind=True,
    max_retries=0,
)
def process_inbound_agent_message(
    self, *, tenant_id, agent_id, conversation_id, message_id
):
    """Gera uma resposta IA para uma mensagem inbound num canal com agente activo."""
    tenant = Tenant._default_manager.get(pk=tenant_id)
    with tenant_context(tenant):
        agent = AIAgent.objects.filter(
            pk=agent_id,
            tenant=tenant,
            is_active=True,
            auto_attendance=True,
            channel__is_active=True,
        ).first()
        conversation = (
            Conversation.objects.select_related("channel", "contact", "assigned_to")
            .filter(pk=conversation_id, tenant=tenant)
            .first()
        )
        message = Message.objects.filter(
            pk=message_id,
            tenant=tenant,
            direction=Message.Direction.INBOUND,
        ).first()

        if (
            agent is None
            or conversation is None
            or message is None
            or agent.channel_id != conversation.channel_id
            or conversation.assigned_to_id is not None
            or conversation.ai_paused
            or not message.body.strip()
        ):
            return {"status": "skipped"}

        # A mesma mensagem nunca deve gerar duas respostas, mesmo que a fila
        # entregue o job mais de uma vez.
        if AIAgentExecution.objects.filter(
            ai_agent=agent,
            message=message,
            trigger=AIAgentExecution.Trigger.INBOUND_MESSAGE,
        ).exists():
            return {"status": "duplicate"}

        try:
            execution = services.run_agent(
                tenant=tenant,
                agent=agent,
                actor=None,
                query=message.body,
                conversation=conversation,
                message=message,
                trigger=AIAgentExecution.Trigger.INBOUND_MESSAGE,
            )
        except IntegrityError:
            if AIAgentExecution.objects.filter(
                ai_agent=agent,
                message=message,
                trigger=AIAgentExecution.Trigger.INBOUND_MESSAGE,
            ).exists():
                return {"status": "duplicate"}
            logger.exception(
                "Conflito de integridade na resposta automática do agente %s "
                "(tenant %s, mensagem %s).",
                agent.pk,
                tenant.pk,
                message.pk,
            )
            return {"status": "failed"}
        except Exception:
            logger.exception(
                "Falha na resposta automática do agente %s (tenant %s, mensagem %s).",
                agent.pk,
                tenant.pk,
                message.pk,
            )
            return {"status": "failed"}
        return {
            "status": execution.status,
            "execution_id": str(execution.public_id),
        }
