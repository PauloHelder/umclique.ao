"""Servicos do Automation Engine: configuracao, disparo de eventos e execucoes."""

import hashlib
import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context

from .engine import MAX_CHAIN_DEPTH, current_depth, evaluate_condition  # noqa: F401
from .models import (
    Workflow,
    WorkflowExecution,
    WorkflowLog,
    WorkflowNode,
    WorkflowTrigger,
)

logger = logging.getLogger(__name__)

_ALLOWED_NODE_TYPES = {
    WorkflowNode.NodeType.TRIGGER,
    WorkflowNode.NodeType.CONDITION,
    WorkflowNode.NodeType.ACTION,
    WorkflowNode.NodeType.DELAY,
    WorkflowNode.NodeType.END,
}

ACTION_KEYS = (
    "send_message",
    "create_contact",
    "update_contact",
    "create_task",
    "assign_agent",
    "handoff_conversation",
    "change_status",
    "add_tag",
    "send_notification",
    "notify",
    "create_appointment",
    "run_ai_action",
)


def _resolve_membership(tenant, actor, membership=None):
    if membership is not None:
        return membership
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None
    return (
        Membership.objects.filter(
            organization__tenant_id=tenant.pk,
            user=actor,
            status=Membership.Status.ACTIVE,
        )
        .select_related("role", "organization", "tenant")
        .first()
    )


def _require_permission(tenant, actor, membership, key: str) -> None:
    with tenant_context(tenant):
        resolved = _resolve_membership(tenant, actor, membership)
        if not has_permission(actor, key, resolved):
            raise PermissionDenied("Nao tens permissao para gerir automacoes.")


def _assert_workflow(tenant, workflow) -> None:
    if workflow.tenant_id != tenant.pk:
        raise ValidationError("O workflow nao pertence a esta organizacao.")


def _clean_json(config, label: str) -> dict:
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise ValidationError(f"{label} tem de ser um objecto JSON.")
    return config


def _clean_node_payload(node_type: str, name: str, config: dict) -> tuple[str, str, dict]:
    node_type = str(node_type or "").strip()
    if node_type not in _ALLOWED_NODE_TYPES:
        raise ValidationError("Tipo de no invalido.")
    name = str(name or "").strip()
    if not name:
        raise ValidationError("O nome do no e obrigatorio.")
    config = _clean_json(config, "Configuracao do no")
    if node_type == WorkflowNode.NodeType.ACTION:
        action = str(config.get("action") or "").strip()
        if action not in ACTION_KEYS:
            raise ValidationError("A accao configurada nao e suportada.")
    return node_type, name[:80], config


# --- CRUD de workflows ------------------------------------------------------


@transaction.atomic
def create_workflow(
    *,
    tenant,
    actor,
    name: str,
    trigger_event_type: str,
    description: str = "",
    trigger_config: dict | None = None,
    max_executions_per_day: int = 1000,
    nodes=None,
    membership=None,
) -> Workflow:
    _require_permission(tenant, actor, membership, "automation.manage")
    name = (name or "").strip()
    if not name:
        raise ValidationError("O nome do workflow e obrigatorio.")
    if len(name) > 120:
        raise ValidationError("O nome do workflow nao pode ter mais de 120 caracteres.")
    if trigger_event_type not in WorkflowTrigger.EventType.values:
        raise ValidationError("Tipo de disparador invalido.")
    trigger_config = _clean_json(trigger_config, "Configuracao do disparador")
    try:
        max_executions_per_day = int(max_executions_per_day)
    except (TypeError, ValueError):
        raise ValidationError("O limite diario tem de ser numerico.") from None
    if max_executions_per_day < 1:
        raise ValidationError("O limite diario tem de ser pelo menos 1.")

    with tenant_context(tenant):
        from apps.billing.services import enforce_limit_if_subscribed

        enforce_limit_if_subscribed(
            tenant=tenant,
            limit_key="automations",
            current_count=Workflow.objects.filter(tenant=tenant).count(),
        )
        workflow = Workflow.objects.create(
            tenant=tenant,
            name=name,
            description=(description or "").strip(),
            max_executions_per_day=max_executions_per_day,
            created_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
        WorkflowTrigger.objects.create(
            tenant=tenant,
            workflow=workflow,
            event_type=trigger_event_type,
            config=trigger_config,
        )
        for item in nodes or []:
            if not isinstance(item, dict):
                raise ValidationError("Cada no tem de ser um objecto.")
            node_type, node_name, config = _clean_node_payload(
                item.get("node_type"), item.get("name"), item.get("config")
            )
            WorkflowNode.objects.create(
                tenant=tenant,
                workflow=workflow,
                node_type=node_type,
                name=node_name,
                config=config,
            )
        return workflow


@transaction.atomic
def update_workflow(
    *,
    tenant,
    workflow: Workflow,
    actor,
    name: str | None = None,
    description: str | None = None,
    max_executions_per_day: int | None = None,
    trigger_event_type: str | None = None,
    trigger_config: dict | None = None,
    membership=None,
) -> Workflow:
    _assert_workflow(tenant, workflow)
    _require_permission(tenant, actor, membership, "automation.manage")
    with tenant_context(tenant):
        current = Workflow.objects.select_for_update().get(pk=workflow.pk)
        update_fields = ["updated_at"]
        if name is not None:
            name = name.strip()
            if not name:
                raise ValidationError("O nome do workflow e obrigatorio.")
            if len(name) > 120:
                raise ValidationError("O nome do workflow nao pode ter mais de 120 caracteres.")
            current.name = name
            update_fields.append("name")
        if description is not None:
            current.description = description.strip()
            update_fields.append("description")
        if max_executions_per_day is not None:
            try:
                value = int(max_executions_per_day)
            except (TypeError, ValueError):
                raise ValidationError("O limite diario tem de ser numerico.") from None
            if value < 1:
                raise ValidationError("O limite diario tem de ser pelo menos 1.")
            current.max_executions_per_day = value
            update_fields.append("max_executions_per_day")
        current.save(update_fields=update_fields)

        if trigger_event_type is not None:
            if trigger_event_type not in WorkflowTrigger.EventType.values:
                raise ValidationError("Tipo de disparador invalido.")
            trigger = current.triggers.order_by("id").first()
            if trigger is None:
                trigger = WorkflowTrigger.objects.create(
                    tenant=tenant,
                    workflow=current,
                    event_type=trigger_event_type,
                    config={},
                )
            trigger.event_type = trigger_event_type
            if trigger_config is not None:
                trigger.config = _clean_json(trigger_config, "Configuracao do disparador")
            trigger.save(update_fields=["event_type", "config", "updated_at"])
        elif trigger_config is not None:
            trigger = current.triggers.order_by("id").first()
            if trigger is None:
                raise ValidationError("O workflow nao tem disparador.")
            trigger.config = _clean_json(trigger_config, "Configuracao do disparador")
            trigger.save(update_fields=["config", "updated_at"])
        return current


@transaction.atomic
def toggle_workflow(
    *, tenant, workflow: Workflow, actor, membership=None
) -> Workflow:
    _assert_workflow(tenant, workflow)
    _require_permission(tenant, actor, membership, "automation.manage")
    with tenant_context(tenant):
        current = Workflow.objects.select_for_update().get(pk=workflow.pk)
        if current.status == Workflow.Status.ACTIVE:
            current.status = Workflow.Status.PAUSED
        else:
            current.status = Workflow.Status.ACTIVE
            current.activated_at = timezone.now()
            current.version += 1
        current.save()
        return current


@transaction.atomic
def add_node(
    *,
    tenant,
    workflow: Workflow,
    actor,
    node_type: str,
    name: str,
    config: dict | None = None,
    membership=None,
) -> WorkflowNode:
    _assert_workflow(tenant, workflow)
    _require_permission(tenant, actor, membership, "automation.manage")
    node_type, name, config = _clean_node_payload(node_type, name, config)
    with tenant_context(tenant):
        node = WorkflowNode.objects.create(
            tenant=tenant,
            workflow=Workflow.objects.get(pk=workflow.pk),
            node_type=node_type,
            name=name,
            config=config,
        )
        Workflow.objects.filter(pk=workflow.pk).update(updated_at=timezone.now())
        return node


@transaction.atomic
def delete_node(
    *, tenant, workflow: Workflow, node: WorkflowNode, actor, membership=None
) -> None:
    _assert_workflow(tenant, workflow)
    _require_permission(tenant, actor, membership, "automation.manage")
    with tenant_context(tenant):
        WorkflowNode.objects.filter(pk=node.pk, workflow_id=workflow.pk).delete()


@transaction.atomic
def reprocess_execution(
    *, tenant, execution: WorkflowExecution, actor, membership=None
) -> WorkflowExecution:
    _require_permission(tenant, actor, membership, "automation.manage")
    if execution.tenant_id != tenant.pk:
        raise ValidationError("A execucao nao pertence a esta organizacao.")
    with tenant_context(tenant):
        current = WorkflowExecution.objects.select_for_update().select_related("workflow").get(
            pk=execution.pk
        )
        if current.status == WorkflowExecution.Status.RUNNING:
            raise ValidationError("A execucao ainda esta em curso.")
        current.status = WorkflowExecution.Status.PENDING
        current.attempt = 1
        current.started_at = None
        current.finished_at = None
        current.error_message = ""
        current.save()
        WorkflowLog.objects.create(
            tenant=tenant,
            execution=current,
            level=WorkflowLog.Level.INFO,
            message="Reprocessamento solicitado.",
        )
        from .tasks import run_workflow

        run_workflow.apply_async(
            kwargs={
                "tenant_id": tenant.pk,
                "workflow_id": current.workflow_id,
                "execution_id": current.pk,
                "idempotency_key": current.idempotency_key,
            }
        )
        current.refresh_from_db()
        return current


# --- Triggers / fila de execucoes ------------------------------------------


def _resolve_field(payload, key):
    value = payload
    for part in str(key).split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            return payload.get(key)
    return value


def _match_value(actual, expected) -> bool:
    if isinstance(expected, (list, tuple, set)):
        return any(_match_value(actual, item) for item in expected)
    if isinstance(actual, (list, tuple, set)):
        return any(_match_value(item, expected) for item in actual)
    if actual is None:
        return False
    if isinstance(actual, bool) or isinstance(expected, bool):
        return str(actual).strip().lower() == str(expected).strip().lower()
    return str(actual).strip().lower() == str(expected).strip().lower()


def trigger_matches(config, payload) -> bool:
    if not config:
        return True
    if not isinstance(config, dict):
        return False
    return all(_match_value(_resolve_field(payload, key), value) for key, value in config.items())


def _idempotency_key(raw: str) -> str:
    raw = str(raw or "").strip() or "event"
    if len(raw) <= 120:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"{raw[:80]}:{digest}"[:120]


def _day_start():
    local_now = timezone.localtime()
    start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start


def emit_event(
    *,
    tenant,
    event_type: str,
    event_key: str,
    payload: dict | None = None,
    source_entity_type: str = "",
    source_entity_id=None,
) -> list[WorkflowExecution]:
    """Dispara workflows activos cujo trigger corresponde ao evento.

    Devolve as execucoes criadas. Eventos repetidos com a mesma `event_key` nao
    criam execucoes duplicadas (idempotencia por workflow).
    """
    if event_type not in WorkflowTrigger.EventType.values:
        logger.warning("Evento de automacao desconhecido ignorado: %s", event_type)
        return []
    if current_depth() >= MAX_CHAIN_DEPTH:
        logger.warning(
            "Evento %s ignorado: limite de encadeamento de automacoes atingido.", event_type
        )
        return []
    payload = dict(payload or {})
    payload.setdefault("event_type", event_type)
    if source_entity_type:
        payload.setdefault("source_entity_type", source_entity_type)
    if source_entity_id is not None:
        payload.setdefault("source_entity_id", source_entity_id)

    created: list[WorkflowExecution] = []
    with tenant_context(tenant):
        triggers = (
            WorkflowTrigger.objects.filter(
                event_type=event_type,
                is_active=True,
                workflow__status=Workflow.Status.ACTIVE,
            )
            .select_related("workflow")
            .order_by("workflow_id", "id")
        )
        seen_workflows: set[int] = set()
        for trigger in triggers:
            workflow = trigger.workflow
            if workflow.pk in seen_workflows:
                continue
            if not trigger_matches(trigger.config, payload):
                continue
            seen_workflows.add(workflow.pk)
            idempotency = _idempotency_key(f"{event_key}:wf:{workflow.pk}")
            if WorkflowExecution.objects.filter(idempotency_key=idempotency).exists():
                continue

            day_count = (
                WorkflowExecution.objects.filter(
                    workflow=workflow, created_at__gte=_day_start()
                )
                .exclude(status=WorkflowExecution.Status.SKIPPED)
                .count()
            )
            if day_count >= workflow.max_executions_per_day:
                skipped = WorkflowExecution.objects.create(
                    tenant=tenant,
                    workflow=workflow,
                    trigger_event_type=event_type,
                    source_entity_type=source_entity_type[:30],
                    source_entity_id=source_entity_id,
                    status=WorkflowExecution.Status.SKIPPED,
                    idempotency_key=idempotency,
                    error_message="Limite diario de execucoes do workflow atingido.",
                    result={"event": payload},
                )
                WorkflowLog.objects.create(
                    tenant=tenant,
                    execution=skipped,
                    level=WorkflowLog.Level.WARNING,
                    message="Execucao ignorada: limite diario atingido.",
                )
                created.append(skipped)
                continue

            execution = WorkflowExecution.objects.create(
                tenant=tenant,
                workflow=workflow,
                trigger_event_type=event_type,
                source_entity_type=source_entity_type[:30],
                source_entity_id=source_entity_id,
                status=WorkflowExecution.Status.PENDING,
                idempotency_key=idempotency,
                result={"event": payload},
            )
            created.append(execution)
            from .tasks import run_workflow

            try:
                run_workflow.apply_async(
                    kwargs={
                        "tenant_id": tenant.pk,
                        "workflow_id": workflow.pk,
                        "execution_id": execution.pk,
                        "idempotency_key": execution.idempotency_key,
                    }
                )
                execution.refresh_from_db()
            except Exception:
                logger.exception(
                    "Falha ao enfileirar a execucao %s do workflow %s",
                    execution.pk,
                    workflow.pk,
                )
                execution.error_message = "Falha ao enfileirar a execucao."
                execution.save(update_fields=["error_message", "updated_at"])
    return created


def scan_overdue_tasks(*, tenant, now=None) -> list[WorkflowExecution]:
    """Dispara `task.overdue` para tarefas pendentes vencidas (idempotente por vencimento)."""
    from apps.crm.models import Task

    from .hooks import contact_payload

    now = now or timezone.now()
    executions: list[WorkflowExecution] = []
    with tenant_context(tenant):
        tasks = (
            Task.objects.filter(
                status__in=(Task.Status.PENDING, Task.Status.IN_PROGRESS),
                due_at__isnull=False,
                due_at__lt=now,
            )
            .select_related("contact", "assignee")
            .order_by("id")
        )
        for task in tasks:
            contact_data = contact_payload(task.contact) if task.contact else {}
            payload = {
                "task_id": str(task.public_id),
                "task": {
                    "title": task.title,
                    "status": task.status,
                    "priority": task.priority,
                    "due_at": task.due_at.isoformat() if task.due_at else None,
                    "assignee_id": task.assignee_id,
                },
                "contact_id": str(task.contact.public_id) if task.contact else None,
                "contact": contact_data,
                "title": task.title,
            }
            executions.extend(
                emit_event(
                    tenant=tenant,
                    event_type=WorkflowTrigger.EventType.TASK_OVERDUE,
                    event_key=f"task.overdue:{task.public_id}:{task.due_at.isoformat()}",
                    payload=payload,
                    source_entity_type="task",
                    source_entity_id=task.pk,
                )
            )
    return executions


def scan_unanswered_conversations(
    *, tenant, now=None, hours: int = 4
) -> list[WorkflowExecution]:
    """Dispara `conversation.no_response` para conversas abertas sem resposta ha N horas."""
    from datetime import timedelta

    from apps.whatsapp.models import Conversation, Message

    from .hooks import contact_payload

    now = now or timezone.now()
    cutoff = now - timedelta(hours=hours)
    executions: list[WorkflowExecution] = []
    with tenant_context(tenant):
        conversations = (
            Conversation.objects.filter(
                status__in=(Conversation.Status.OPEN, Conversation.Status.PENDING),
                is_unread=True,
                last_message_at__isnull=False,
                last_message_at__lt=cutoff,
            )
            .select_related("contact", "channel", "assigned_to")
            .order_by("id")
        )
        for conversation in conversations:
            answered = Message.objects.filter(
                conversation=conversation,
                direction=Message.Direction.OUTBOUND,
                created_at__gt=conversation.last_message_at,
            ).exists()
            if answered:
                continue
            contact_data = contact_payload(conversation.contact)
            payload = {
                "conversation_id": str(conversation.public_id),
                "conversation": {
                    "public_id": str(conversation.public_id),
                    "status": conversation.status,
                    "assigned_to_id": conversation.assigned_to_id,
                },
                "contact_id": str(conversation.contact.public_id),
                "contact": contact_data,
                "channel_id": conversation.channel_id,
            }
            executions.extend(
                emit_event(
                    tenant=tenant,
                    event_type=WorkflowTrigger.EventType.NO_RESPONSE,
                    event_key=(
                        f"conversation.no_response:{conversation.public_id}:"
                        f"{conversation.last_message_at.isoformat()}"
                    ),
                    payload=payload,
                    source_entity_type="conversation",
                    source_entity_id=conversation.pk,
                )
            )
    return executions
