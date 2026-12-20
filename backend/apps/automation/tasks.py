"""Tasks Celery do Automation Engine (API_SPECIFICATION.md 5)."""

import logging

from celery import shared_task
from django.utils import timezone

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant
from apps.tenants.tasks import TenantTask

from . import services
from .engine import execute_execution

logger = logging.getLogger(__name__)


@shared_task(name="automation.run_workflow", base=TenantTask, bind=True, max_retries=3)
def run_workflow(self, *, tenant_id, workflow_id, execution_id, idempotency_key):
    """Executa um workflow de forma idempotente (payload com `tenant_id` obrigatorio)."""
    tenant = Tenant._default_manager.get(pk=tenant_id)
    execution = execute_execution(tenant=tenant, execution_id=execution_id)
    if execution is None:
        logger.warning(
            "Execucao %s do workflow %s nao encontrada (idempotency_key=%s).",
            execution_id,
            workflow_id,
            idempotency_key,
        )
        return {"status": "missing", "execution_id": execution_id}
    return {
        "execution_id": execution.pk,
        "status": execution.status,
        "attempt": execution.attempt,
    }


@shared_task(name="automation.scan_due_events")
def scan_due_events():
    """Tarefa periodica (beat): tarefas vencidas e conversas sem resposta."""
    now = timezone.now()
    tasks_created = 0
    conversations_created = 0
    for tenant in Tenant._default_manager.filter(status=Tenant.Status.ACTIVE):
        with tenant_context(tenant):
            tasks_created += len(services.scan_overdue_tasks(tenant=tenant, now=now))
            conversations_created += len(
                services.scan_unanswered_conversations(tenant=tenant, now=now)
            )
    return {
        "task_overdue": tasks_created,
        "conversation_no_response": conversations_created,
    }
