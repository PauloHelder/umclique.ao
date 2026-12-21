"""Motor de execucao de workflows (PRD Modulo 07 / 7.3).

Grafo suportado: `WorkflowTrigger` + `WorkflowNode` + `WorkflowEdge`. Quando nao ha
ligacoes, os nos sao executados pela ordem de criacao (editor por formularios).
Execucoes idempotentes, com retries controlados e logs por no/execucao.
"""

import logging
import re
import uuid
from contextvars import ContextVar
from datetime import UTC

from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.tenants.context import tenant_context

from .models import Workflow, WorkflowExecution, WorkflowLog, WorkflowNode

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
MAX_STEPS = 100
MAX_CHAIN_DEPTH = 3

_execution_depth: ContextVar[int] = ContextVar("automation_execution_depth", default=0)

_TEMPLATE_RE = re.compile(r"{{\s*([\w.]+)\s*}}")


class WorkflowExecutionError(Exception):
    """Falha recuperavel durante a execucao (pode ser repetida)."""


class PermanentWorkflowError(WorkflowExecutionError):
    """Falha definitiva (configuracao invalida, ciclo, accao desconhecida)."""


# --- Utilidades de contexto / templates ------------------------------------


def current_depth() -> int:
    return _execution_depth.get()


def _resolve_path(context, path: str | None):
    if not path:
        return None
    value = context
    for part in str(path).split("."):
        if part == "":
            continue
        if isinstance(value, dict):
            if part not in value:
                return None
            value = value[part]
        elif isinstance(value, (list, tuple)):
            if not part.isdigit():
                return None
            index = int(part)
            if index >= len(value):
                return None
            value = value[index]
        else:
            return None
    return value


def _render(value, context):
    if not isinstance(value, str):
        return value

    def replace(match):
        resolved = _resolve_path(context, match.group(1))
        return "" if resolved is None else str(resolved)

    return _TEMPLATE_RE.sub(replace, value)


def _render_config(config: dict, context) -> dict:
    rendered = {}
    for key, value in (config or {}).items():
        if isinstance(value, dict):
            rendered[key] = _render_config(value, context)
        elif isinstance(value, list):
            rendered[key] = [
                _render_config(item, context) if isinstance(item, dict) else _render(item, context)
                for item in value
            ]
        else:
            rendered[key] = _render(value, context)
    return rendered


def _equal(left, right) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return str(left).strip().lower() == str(right).strip().lower()
    if left == right:
        return True
    return str(left).strip().lower() == str(right).strip().lower()


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# --- Condicoes -------------------------------------------------------------


def evaluate_condition(config, context) -> bool:
    """Avalia condicoes do editor por formularios.

    Formatos suportados:
    - `{"field": "contact.status", "operator": "equals", "value": "lead"}`
    - `{"all": [...]}` / `{"any": [...]}` / `{"not": {...}}`
    - `{"field": "hour", "operator": "time_between", "value": [9, 18]}`
    """
    if not config:
        return True
    if not isinstance(config, dict):
        raise PermanentWorkflowError("Configuracao de condicao invalida.")

    if "all" in config:
        return all(evaluate_condition(item, context) for item in config.get("all") or [])
    if "any" in config:
        return any(evaluate_condition(item, context) for item in config.get("any") or [])
    if "not" in config:
        return not evaluate_condition(config["not"], context)

    field = config.get("field")
    operator = str(config.get("operator") or "equals").strip().lower()
    expected = config.get("value")
    actual = _resolve_path(context, field) if field else None

    if operator == "time_between":
        if field:
            hour = _as_float(actual)
        else:
            hour = _as_float(context.get("hour"))
        if hour is None:
            hour = timezone.localtime().hour
        try:
            start, end = float(expected[0]), float(expected[1])
        except (TypeError, ValueError, IndexError):
            raise PermanentWorkflowError("Condicao de horario invalida.") from None
        if start <= end:
            return start <= hour < end
        return hour >= start or hour < end

    if operator in ("exists", "exists_not", "is_null", "not_null"):
        exists = actual is not None
        if operator in ("exists_not", "is_null"):
            return not exists
        return exists
    if operator == "equals":
        return _equal(actual, expected)
    if operator == "not_equals":
        return not _equal(actual, expected)
    if operator == "contains":
        if actual is None:
            return False
        if isinstance(actual, (list, tuple, set)):
            return any(_equal(item, expected) for item in actual)
        return str(expected).lower() in str(actual).lower()
    if operator == "not_contains":
        return not evaluate_condition(
            {"field": field, "operator": "contains", "value": expected}, context
        )
    if operator == "starts_with":
        return actual is not None and str(actual).lower().startswith(str(expected).lower())
    if operator == "ends_with":
        return actual is not None and str(actual).lower().endswith(str(expected).lower())
    if operator in ("in", "not_in"):
        values = expected if isinstance(expected, (list, tuple, set)) else [expected]
        matched = any(_equal(actual, item) for item in values)
        return not matched if operator == "not_in" else matched
    if operator in ("gt", "gte", "lt", "lte"):
        left, right = _as_float(actual), _as_float(expected)
        if left is None or right is None:
            left, right = str(actual or ""), str(expected or "")
        if operator == "gt":
            return left > right
        if operator == "gte":
            return left >= right
        if operator == "lt":
            return left < right
        return left <= right
    raise PermanentWorkflowError(f"Operador de condicao desconhecido: {operator}")


# --- Resolucao de entidades -------------------------------------------------


def _find_entity(model, raw):
    if raw is None or raw == "":
        return None
    if isinstance(raw, model):
        return raw
    if isinstance(raw, dict):
        raw = raw.get("public_id") or raw.get("id") or raw.get("pk")
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        public_id = uuid.UUID(text)
    except ValueError:
        public_id = None
    if public_id is not None:
        found = model.objects.filter(public_id=public_id).first()
        if found is not None:
            return found
    if text.isdigit():
        return model.objects.filter(pk=int(text)).first()
    return None


def _find_member(tenant, raw):
    from apps.organizations.models import Membership

    if raw is None or raw == "":
        return None
    if isinstance(raw, dict):
        raw = raw.get("email") or raw.get("public_id") or raw.get("id")
    if raw is None:
        return None
    membership_qs = (
        Membership.objects.filter(
            organization__tenant_id=tenant.pk, status=Membership.Status.ACTIVE
        )
        .select_related("user")
        .order_by("user_id")
    )
    text = str(raw).strip()
    if not text:
        return None
    try:
        public_id = uuid.UUID(text)
    except ValueError:
        public_id = None
    if public_id is not None:
        membership = membership_qs.filter(user__public_id=public_id).first()
        if membership is not None:
            return membership.user
    if "@" in text:
        membership = membership_qs.filter(user__email__iexact=text).first()
        if membership is not None:
            return membership.user
    if text.isdigit():
        membership = membership_qs.filter(user_id=int(text)).first()
        if membership is not None:
            return membership.user
    return None


def _actor_for_workflow(workflow):
    from apps.organizations.models import Membership

    if workflow.created_by_id:
        return workflow.created_by
    membership = (
        Membership.objects.filter(
            organization__tenant_id=workflow.tenant_id,
            status=Membership.Status.ACTIVE,
            role__key="owner",
        )
        .select_related("user")
        .first()
    )
    if membership is None:
        membership = (
            Membership.objects.filter(
                organization__tenant_id=workflow.tenant_id,
                status=Membership.Status.ACTIVE,
            )
            .select_related("user")
            .order_by("id")
            .first()
        )
    return membership.user if membership else None


def _nested_payload(payload: dict) -> dict:
    """Contexto disponivel para condicoes/templates.

    Inclui chaves planas e aninhadas (ex.: `contact.status`, `message.body`).
    """
    context = dict(payload or {})
    context.setdefault("now", timezone.now().isoformat())
    context.setdefault("hour", timezone.localtime().hour)
    return context


def _conversation_from(config, payload):
    from apps.whatsapp.models import Conversation

    raw = config.get("conversation") or config.get("conversation_id")
    if raw in (None, "") and isinstance(payload.get("conversation"), dict):
        raw = payload["conversation"].get("public_id") or payload["conversation"].get("id")
    if raw in (None, ""):
        raw = payload.get("conversation_id")
    return _find_entity(Conversation, raw)


def _contact_from(config, payload):
    from apps.crm.models import Contact

    raw = config.get("contact") or config.get("contact_id")
    if raw in (None, "") and isinstance(payload.get("contact"), dict):
        raw = payload["contact"].get("public_id") or payload["contact"].get("id")
    if raw in (None, ""):
        raw = payload.get("contact_id")
    return _find_entity(Contact, raw)


# --- Accoes -----------------------------------------------------------------


def _action_create_contact(config, payload, workflow, actor):
    from apps.crm import services as crm_services
    from apps.crm.models import Contact

    fields = {}
    for key in ("first_name", "last_name", "phone", "email", "company", "source", "category"):
        value = config.get(key)
        if value not in (None, ""):
            fields[key] = _render(str(value), payload)
    if not fields.get("first_name"):
        raise PermanentWorkflowError("Accao create_contact exige `first_name`.")
    if not fields.get("phone"):
        raise PermanentWorkflowError("Accao create_contact exige `phone`.")
    if not fields.get("source"):
        fields["source"] = Contact.Source.MANUAL
    contact = crm_services.create_contact(
        tenant=workflow.tenant, actor=actor, **fields
    )
    return {"contact_id": str(contact.public_id), "full_name": contact.full_name}


def _action_update_contact(config, payload, workflow, actor):
    from apps.crm import services as crm_services

    contact = _contact_from(config, payload)
    if contact is None:
        raise PermanentWorkflowError("Accao update_contact: contacto nao encontrado.")
    fields = {}
    for key in (
        "first_name",
        "last_name",
        "phone",
        "email",
        "company",
        "source",
        "category",
        "status",
    ):
        if key in config and config[key] not in (None, ""):
            fields[key] = _render(config[key], payload)
    if not fields:
        raise PermanentWorkflowError("Accao update_contact sem campos para actualizar.")
    updated = crm_services.update_contact(
        tenant=workflow.tenant, contact=contact, actor=actor, **fields
    )
    return {"contact_id": str(updated.public_id)}


def _action_create_task(config, payload, workflow, actor):
    from apps.crm import services as crm_services

    title = _render(config.get("title") or "", payload).strip()
    if not title:
        raise PermanentWorkflowError("Accao create_task exige `title`.")
    contact = _contact_from(config, payload)
    for key in ("contact", "contact_id"):
        if key in config and contact is None:
            raise PermanentWorkflowError("Accao create_task: contacto nao encontrado.")
    fields = {"title": title, "description": _render(config.get("description") or "", payload)}
    if contact is not None:
        fields["contact"] = contact
    for key in ("priority", "status"):
        if config.get(key):
            fields[key] = config[key]
    assignee_raw = config.get("assignee") or config.get("assignee_email")
    if assignee_raw:
        assignee = _find_member(workflow.tenant, _render(str(assignee_raw), payload))
        if assignee is None:
            raise PermanentWorkflowError("Accao create_task: responsavel invalido.")
        fields["assignee"] = assignee
    due_raw = config.get("due_at")
    if due_raw:
        due_text = _render(str(due_raw), payload).strip()
        due_at = parse_datetime(due_text)
        if due_at is None:
            raise PermanentWorkflowError("Accao create_task: `due_at` tem de ser ISO 8601.")
        if timezone.is_naive(due_at):
            due_at = timezone.make_aware(due_at, UTC)
        fields["due_at"] = due_at
    task = crm_services.create_task(tenant=workflow.tenant, actor=actor, **fields)
    return {"task_id": str(task.public_id), "title": task.title}


def _action_assign_agent(config, payload, workflow, actor, *, handoff=False):
    from apps.whatsapp import inbox_services

    conversation = _conversation_from(config, payload)
    if conversation is None:
        raise PermanentWorkflowError("Accao de atribuicao: conversa nao encontrada.")
    raw = config.get("user") or config.get("assigned_to") or config.get("agent")
    if raw in (None, ""):
        raw = config.get("email")
    target = _find_member(workflow.tenant, _render(str(raw), payload) if raw else None)
    if target is None:
        raise PermanentWorkflowError("Accao de atribuicao: utilizador invalido.")
    conversation = inbox_services.assign_conversation(
        tenant=workflow.tenant,
        conversation=conversation,
        actor=actor,
        to_user=target,
        required_permission=None,
    )
    if handoff:
        note = _render(config.get("note") or "Conversa encaminhada por automacao.", payload)
        inbox_services.add_internal_note(
            tenant=workflow.tenant,
            conversation=conversation,
            author=actor,
            body=note,
            enforce_permission=False,
        )
    return {"conversation_id": str(conversation.public_id), "assigned_to": target.email}


def _action_change_status(config, payload, workflow, actor):
    from apps.whatsapp import inbox_services

    conversation = _conversation_from(config, payload)
    if conversation is None:
        raise PermanentWorkflowError("Accao change_status: conversa nao encontrada.")
    target_status = str(config.get("status") or "").strip()
    if not target_status:
        raise PermanentWorkflowError("Accao change_status exige `status`.")
    try:
        conversation = inbox_services.transition_conversation(
            tenant=workflow.tenant,
            conversation=conversation,
            actor=actor,
            target_status=target_status,
            enforce_permission=False,
        )
    except ValidationError as exc:
        raise PermanentWorkflowError("; ".join(exc.messages)) from exc
    return {"conversation_id": str(conversation.public_id), "status": conversation.status}


def _action_add_tag(config, payload, workflow, actor):
    from apps.crm.models import ContactTag, ContactTagLink
    from apps.whatsapp.models import ConversationLabel

    name = _render(config.get("tag") or config.get("name") or "", payload).strip()
    if not name:
        raise PermanentWorkflowError("Accao add_tag exige o nome da etiqueta.")
    color = config.get("color") or "#174d43"
    conversation = _conversation_from(config, payload)
    contact = _contact_from(config, payload)
    if contact is None and conversation is not None:
        contact = conversation.contact
    if contact is None and conversation is None:
        raise PermanentWorkflowError("Accao add_tag: contacto ou conversa nao encontrado.")
    tag, _ = ContactTag.objects.get_or_create(
        tenant=workflow.tenant, name=name[:40], defaults={"color": color}
    )
    result = {"tag": tag.name}
    if contact is not None:
        ContactTagLink.objects.get_or_create(
            tenant=workflow.tenant, contact=contact, tag=tag
        )
        result["contact_id"] = str(contact.public_id)
    target = config.get("target") or ("conversation" if config.get("conversation") else "contact")
    if conversation is not None and target == "conversation":
        ConversationLabel.objects.get_or_create(
            tenant=workflow.tenant, conversation=conversation, tag=tag
        )
        result["conversation_id"] = str(conversation.public_id)
    return result


def _action_notify(config, payload, workflow, actor):
    from apps.notifications.services import notify

    raw = config.get("user") or config.get("user_email")
    if raw:
        rendered = _render(str(raw), payload).strip()
        if rendered == "actor":
            user = actor
        else:
            user = _find_member(workflow.tenant, rendered)
    else:
        user = actor
    if user is None:
        raise PermanentWorkflowError("Accao send_notification sem destinatario.")
    title = _render(config.get("title") or "Notificacao de automacao", payload).strip()[:120]
    body = _render(config.get("body") or "", payload)
    link = _render(config.get("link") or "/automation/", payload).strip()
    if not (link.startswith("/") and not link.startswith("//")):
        link = "/automation/"
    notification = notify(
        tenant=workflow.tenant,
        user=user,
        type="automation.notification",
        title=title,
        body=body[:500],
        link=link,
    )
    return {"notification_id": notification.pk, "user": user.email}


def _action_send_message(config, payload, workflow, actor):
    from apps.whatsapp import services as whatsapp_services
    from apps.whatsapp.models import Message

    conversation = _conversation_from(config, payload)
    if conversation is None:
        raise PermanentWorkflowError("Accao send_message: conversa nao encontrada.")
    body = _render(config.get("body") or config.get("text") or "", payload).strip()
    if not body:
        raise PermanentWorkflowError("Accao send_message exige `body`.")
    message = whatsapp_services.send_message(
        tenant=workflow.tenant,
        conversation=conversation,
        sender=actor,
        body=body,
        message_type=Message.MessageType.TEXT,
        client_message_id=(
            f"automation-{workflow.public_id}-{payload.get('_execution_id', '0')}"
        )[:80],
        sender_type=Message.SenderType.AUTOMATION,
    )
    return {"message_id": str(message.public_id), "status": message.status}


def _action_create_appointment(config, payload, workflow, actor):
    try:
        from apps.appointments import services as appointment_services
    except ImportError:
        raise PermanentWorkflowError("Accao create_appointment indisponivel nesta versao.") from None
    if not hasattr(appointment_services, "create_appointment_from_action"):
        raise PermanentWorkflowError("Accao create_appointment indisponivel nesta versao.")
    appointment = appointment_services.create_appointment_from_action(
        tenant=workflow.tenant, actor=actor, config=config, payload=payload
    )
    return {"appointment_id": str(appointment.public_id)}


def _action_run_ai(config, payload, workflow, actor):
    try:
        from apps.knowledge import services as ai_services
    except ImportError:
        raise PermanentWorkflowError("Accao run_ai_action indisponivel nesta versao.") from None
    if not hasattr(ai_services, "run_ai_action"):
        raise PermanentWorkflowError("Accao run_ai_action indisponivel nesta versao.")
    execution = ai_services.run_ai_action(
        tenant=workflow.tenant, actor=actor, config=config, payload=payload
    )
    if execution is None:
        return {"ai": "no_agent"}
    return {
        "ai_execution_id": str(getattr(execution, "public_id", execution)),
        "status": getattr(execution, "status", ""),
    }


ACTION_HANDLERS = {
    "send_message": _action_send_message,
    "create_contact": _action_create_contact,
    "update_contact": _action_update_contact,
    "create_task": _action_create_task,
    "assign_agent": _action_assign_agent,
    "handoff_conversation": lambda c, p, w, a: _action_assign_agent(c, p, w, a, handoff=True),
    "change_status": _action_change_status,
    "add_tag": _action_add_tag,
    "send_notification": _action_notify,
    "notify": _action_notify,
    "create_appointment": _action_create_appointment,
    "run_ai_action": _action_run_ai,
}

ACTION_LABELS = {
    "send_message": "Enviar mensagem",
    "create_contact": "Criar contacto",
    "update_contact": "Actualizar contacto",
    "create_task": "Criar tarefa",
    "assign_agent": "Atribuir atendente",
    "handoff_conversation": "Encaminhar conversa",
    "change_status": "Alterar estado",
    "add_tag": "Adicionar etiqueta",
    "send_notification": "Enviar notificacao",
    "create_appointment": "Criar marcacao",
    "run_ai_action": "Executar accao de IA",
}


def _execute_action(node, payload, execution, workflow, actor):
    config = _render_config(node.config or {}, payload)
    action = str(config.get("action") or "").strip()
    if not action:
        raise PermanentWorkflowError(f"No '{node.name}' sem `action` configurada.")
    handler = ACTION_HANDLERS.get(action)
    if handler is None:
        raise PermanentWorkflowError(f"Accao desconhecida: {action}")
    result = handler(config, payload, workflow, actor)
    return {"action": action, "label": ACTION_LABELS.get(action, action), "result": result}


# --- Grafo / logs -----------------------------------------------------------


def _log(execution, level, message, *, node=None, data=None):
    return WorkflowLog.objects.create(
        tenant_id=execution.tenant_id,
        execution=execution,
        node=node,
        level=level,
        message=message,
        data=data or {},
    )


def _run_node(node, payload, execution, workflow, actor, results):
    if node.node_type == WorkflowNode.NodeType.TRIGGER:
        _log(execution, WorkflowLog.Level.INFO, f"Disparador '{node.name}' processado.", node=node)
        return "true"
    if node.node_type == WorkflowNode.NodeType.END:
        _log(execution, WorkflowLog.Level.INFO, f"Fim '{node.name}'.", node=node)
        return None
    if node.node_type == WorkflowNode.NodeType.DELAY:
        _log(
            execution,
            WorkflowLog.Level.INFO,
            f"Espera '{node.name}' registada e continuada na execucao sincrona.",
            node=node,
            data={"config": node.config},
        )
        return "true"
    if node.node_type == WorkflowNode.NodeType.CONDITION:
        matched = evaluate_condition(node.config or {}, payload)
        branch = "true" if matched else "false"
        _log(
            execution,
            WorkflowLog.Level.INFO,
            f"Condicao '{node.name}': {branch}.",
            node=node,
            data={"matched": matched},
        )
        results.append(
            {"node_id": node.pk, "name": node.name, "type": "condition", "result": matched}
        )
        return branch
    if node.node_type == WorkflowNode.NodeType.ACTION:
        try:
            outcome = _execute_action(node, payload, execution, workflow, actor)
        except WorkflowExecutionError:
            raise
        except Exception as exc:
            _log(
                execution,
                WorkflowLog.Level.ERROR,
                f"Falha na accao '{node.name}': {exc}",
                node=node,
            )
            raise
        results.append(
            {
                "node_id": node.pk,
                "name": node.name,
                "type": "action",
                "action": outcome["action"],
                "result": outcome["result"],
            }
        )
        _log(
            execution,
            WorkflowLog.Level.INFO,
            f"Accao '{node.name}' ({outcome['label']}) executada.",
            node=node,
            data=outcome["result"] if isinstance(outcome["result"], dict) else {},
        )
        return "true"
    raise PermanentWorkflowError(f"Tipo de no desconhecido: {node.node_type}")


def _execute_graph(workflow, execution, payload, actor):
    nodes = list(workflow.nodes.all())
    if not nodes:
        raise PermanentWorkflowError("O workflow nao tem nos configurados.")
    edges = list(workflow.edges.all())
    results = []

    if edges:
        by_source: dict[int, list] = {}
        incoming: set[int] = set()
        for edge in edges:
            by_source.setdefault(edge.source_node_id, []).append(edge)
            incoming.add(edge.target_node_id)
        entries = [node for node in nodes if node.pk not in incoming]
        if not entries:
            raise PermanentWorkflowError("O workflow contem um ciclo sem inicio.")
        visited: set[int] = set()
        steps = 0
        for entry in entries:
            node = entry
            while node is not None:
                steps += 1
                if steps > MAX_STEPS or node.pk in visited:
                    raise PermanentWorkflowError(
                        "Limite de passos/ciclo detectado na execucao do workflow."
                    )
                visited.add(node.pk)
                branch = _run_node(node, payload, execution, workflow, actor, results)
                if branch is None:
                    node = None
                    continue
                next_edges = by_source.get(node.pk, [])
                matching = [edge for edge in next_edges if edge.branch_key == branch]
                if not matching and branch == "true":
                    matching = next_edges
                node = matching[0].target_node if matching else None
        return results

    # Sem arestas: sequencia linear pela ordem de criacao dos nos.
    for step, node in enumerate(nodes, start=1):
        if step > MAX_STEPS:
            raise PermanentWorkflowError("Limite de passos excedido na execucao do workflow.")
        branch = _run_node(node, payload, execution, workflow, actor, results)
        if node.node_type == WorkflowNode.NodeType.CONDITION and branch == "false":
            _log(
                execution,
                WorkflowLog.Level.INFO,
                "Condicao falsa: sequencia linear interrompida.",
                node=node,
            )
            break
    return results


def execute_execution(
    *, tenant, execution_id, dispatch_retry=True, max_attempts=MAX_ATTEMPTS
):
    """Executa uma `WorkflowExecution` com retries controlados e backoff."""
    with tenant_context(tenant):
        execution = (
            WorkflowExecution.objects.select_related("workflow")
            .filter(pk=execution_id, tenant=tenant)
            .first()
        )
        if execution is None:
            return None
        if execution.status in (
            WorkflowExecution.Status.SUCCESS,
            WorkflowExecution.Status.CANCELLED,
            WorkflowExecution.Status.SKIPPED,
        ):
            return execution

        workflow = Workflow.objects.prefetch_related("nodes", "edges").get(
            pk=execution.workflow_id
        )
        if workflow.status != Workflow.Status.ACTIVE:
            execution.status = WorkflowExecution.Status.SKIPPED
            execution.finished_at = timezone.now()
            execution.error_message = "Workflow inactivo no momento da execucao."
            execution.save()
            _log(execution, WorkflowLog.Level.WARNING, "Execucao ignorada: workflow inactivo.")
            return execution

        now = timezone.now()
        execution.status = WorkflowExecution.Status.RUNNING
        if execution.started_at is None:
            execution.started_at = now
        execution.finished_at = None
        execution.error_message = ""
        execution.save()
        _log(
            execution,
            WorkflowLog.Level.INFO,
            f"Execucao iniciada (tentativa {execution.attempt}).",
        )

        payload = _nested_payload((execution.result or {}).get("event") or {})
        payload.setdefault("_execution_id", execution.pk)
        actor = _actor_for_workflow(workflow)
        token = _execution_depth.set(_execution_depth.get() + 1)
        try:
            results = _execute_graph(workflow, execution, payload, actor)
        except PermanentWorkflowError as exc:
            error_text = str(exc)[:2000]
            execution.status = WorkflowExecution.Status.FAILED
            execution.finished_at = timezone.now()
            execution.error_message = error_text
            execution.save()
            _log(execution, WorkflowLog.Level.ERROR, f"Falha definitiva: {error_text}")
            return execution
        except Exception as exc:
            logger.exception("Falha temporaria na execucao do workflow %s", workflow.pk)
            error_text = f"{type(exc).__name__}: {exc}"[:2000]
            if dispatch_retry and execution.attempt < max_attempts:
                execution.attempt += 1
                execution.status = WorkflowExecution.Status.PENDING
                execution.error_message = error_text
                execution.save()
                _log(
                    execution,
                    WorkflowLog.Level.WARNING,
                    f"Falha temporaria ({error_text}). Nova tentativa {execution.attempt}/{max_attempts}.",
                    data={"error": error_text},
                )
                countdown = min(60, 5 * (2 ** (execution.attempt - 2)))
                from .tasks import run_workflow

                run_workflow.apply_async(
                    kwargs={
                        "tenant_id": tenant.pk,
                        "workflow_id": workflow.pk,
                        "execution_id": execution.pk,
                        "idempotency_key": execution.idempotency_key,
                    },
                    countdown=countdown,
                )
                return execution
            execution.status = WorkflowExecution.Status.FAILED
            execution.finished_at = timezone.now()
            execution.error_message = error_text
            execution.save()
            _log(
                execution,
                WorkflowLog.Level.ERROR,
                f"Falha apos {execution.attempt} tentativa(s): {error_text}",
                data={"error": error_text},
            )
            return execution
        finally:
            _execution_depth.reset(token)

        execution.status = WorkflowExecution.Status.SUCCESS
        execution.finished_at = timezone.now()
        execution.error_message = ""
        execution.result = {
            **(execution.result or {}),
            "actions": results,
        }
        execution.save()
        _log(
            execution,
            WorkflowLog.Level.INFO,
            f"Execucao concluida com sucesso ({len(results)} passo(s)).",
        )
        return execution
