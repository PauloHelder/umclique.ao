"""Sprint 07 — Automation Engine: modelo, motor, triggers, condições, acções,
retries/backoff, logs, histórico, reprocessamento, permissões, isolamento tenant,
interface web por formulários e API REST."""

import json
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.automation import engine, services
from apps.automation.models import (
    Workflow,
    WorkflowEdge,
    WorkflowExecution,
    WorkflowLog,
    WorkflowNode,
    WorkflowTrigger,
)
from apps.automation.tasks import scan_due_events
from apps.crm import services as crm_services
from apps.crm.models import Contact, ContactTagLink, Lead, Task
from apps.notifications.models import Notification
from apps.tenants.context import tenant_context
from apps.whatsapp import services as whatsapp_services
from apps.whatsapp.models import (
    Conversation,
    ConversationAssignment,
    ConversationLabel,
    InternalNote,
    Message,
    WhatsAppAccount,
)
from apps.whatsapp.providers import http
from apps.whatsapp.providers.http import HttpResponseData
from apps.whatsapp.signals import message_received
from tests.factories import add_user_to, open_session

pytestmark = pytest.mark.django_db


# --- Helpers -----------------------------------------------------------------


def fake_meta_response(message_id="wamid.out-1"):
    return HttpResponseData(200, {"messages": [{"id": message_id}]}, json.dumps({}))


@pytest.fixture
def meta_send(monkeypatch):
    """Substitui a chamada HTTP à Meta por respostas simuladas."""
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return fake_meta_response(f"wamid.out-{len(calls)}")

    monkeypatch.setattr(http, "request_json", fake_request)
    return calls


def api_auth(user, workspace):
    token, _ = Token.objects.get_or_create(user=user)
    return {
        "HTTP_AUTHORIZATION": f"Token {token.key}",
        "HTTP_X_ORGANIZATION_ID": str(workspace.public_id),
    }


def make_channel(workspace, *, name="Atendimento", phone_number_id="111222333444555"):
    return whatsapp_services.create_channel(
        tenant=workspace.tenant,
        name=name,
        provider=WhatsAppAccount.Provider.META_CLOUD,
        phone_number_id=phone_number_id,
        token="token-secreto-de-teste",
        display_phone="+244923456789",
    )


def make_conversation(
    workspace,
    *,
    channel,
    first_name="Ana",
    phone="+244923456001",
    assigned_to=None,
):
    with tenant_context(workspace.tenant):
        contact = crm_services.create_contact(
            tenant=workspace.tenant,
            first_name=first_name,
            last_name="Silva",
            phone=phone,
            email="ana@cliente.ao",
            company="Empresa Cliente",
        )
        conversation = Conversation.objects.create(
            tenant=workspace.tenant,
            channel=channel,
            contact=contact,
            status=Conversation.Status.OPEN,
            assigned_to=assigned_to,
            is_unread=True,
            last_message_at=timezone.now(),
            last_message_preview="Olá, preciso de ajuda",
        )
        return contact, conversation


def add_inbound_message(workspace, conversation, body="Olá, preciso de ajuda"):
    with tenant_context(workspace.tenant):
        return Message.objects.create(
            tenant=workspace.tenant,
            conversation=conversation,
            contact=conversation.contact,
            direction=Message.Direction.INBOUND,
            sender_type=Message.SenderType.CONTACT,
            message_type=Message.MessageType.TEXT,
            body=body,
            provider_message_id=f"wamid.in-{conversation.pk}",
        )


def create_workflow(
    workspace,
    *,
    event_type=WorkflowTrigger.EventType.CONTACT_CREATED,
    nodes=None,
    activate=True,
    max_executions_per_day=1000,
    trigger_config=None,
    name="Workflow de teste",
):
    workflow = services.create_workflow(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name=name,
        trigger_event_type=event_type,
        trigger_config=trigger_config or {},
        max_executions_per_day=max_executions_per_day,
        nodes=nodes or [],
    )
    if activate:
        workflow = services.toggle_workflow(
            tenant=workspace.tenant, workflow=workflow, actor=workspace.owner
        )
    return workflow


def action_node(name, **config):
    return {"node_type": WorkflowNode.NodeType.ACTION, "name": name, "config": config}


def condition_node(name, **config):
    return {"node_type": WorkflowNode.NodeType.CONDITION, "name": name, "config": config}


# --- Modelo, criação, execução, histórico e idempotência ---------------------


def test_criar_activar_executar_workflow_por_contacto_e_consultar_historico(workspace):
    workflow = create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.CONTACT_CREATED,
        nodes=[
            condition_node(
                "Origem manual",
                field="contact.source",
                operator="equals",
                value="manual",
            ),
            action_node(
                "Criar seguimento",
                action="create_task",
                title="Seguimento {{contact.first_name}}",
                priority="high",
            ),
            action_node("Etiquetar VIP", action="add_tag", tag="VIP"),
            action_node(
                "Notificar responsável",
                action="send_notification",
                title="Novo contacto {{contact.full_name}}",
                body="Origem: {{contact.source}}",
                user=workspace.owner.email,
            ),
        ],
    )
    with tenant_context(workspace.tenant):
        assert workflow.status == Workflow.Status.ACTIVE
        assert workflow.activated_at is not None
        workflow.refresh_from_db()
        assert workflow.status == Workflow.Status.ACTIVE

    contact = crm_services.create_contact(
        tenant=workspace.tenant,
        first_name="Ana",
        last_name="Silva",
        phone="+244923000111",
        email="ana@example.com",
        source="manual",
    )

    with tenant_context(workspace.tenant):
        executions = list(WorkflowExecution.objects.filter(workflow=workflow))
        assert len(executions) == 1
        execution = executions[0]
        assert execution.status == WorkflowExecution.Status.SUCCESS
        assert execution.trigger_event_type == "contact.created"
        assert execution.source_entity_type == "contact"
        assert execution.attempt == 1
        assert execution.started_at is not None
        assert execution.finished_at is not None
        assert execution.duration_seconds is not None
        assert execution.idempotency_key.startswith("contact.created:")
        actions = execution.result["actions"]
        assert [item.get("action") for item in actions if item["type"] == "action"] == [
            "create_task",
            "add_tag",
            "send_notification",
        ]
        logs = list(execution.logs.order_by("id"))
        assert any(log.level == WorkflowLog.Level.INFO for log in logs)
        assert any("concluida" in log.message.lower() for log in logs)

        task = Task.objects.get(title="Seguimento Ana")
        assert task.contact_id == contact.pk
        assert task.priority == Task.Priority.HIGH
        assert task.created_by_id == workspace.owner.pk
        tag_link = ContactTagLink.objects.get(contact=contact)
        assert tag_link.tag.name == "VIP"
        notifications = Notification.objects.filter(user=workspace.owner)
        assert notifications.filter(title="Novo contacto Ana Silva").exists()


def test_condicao_falsa_interrompe_sequencia_linear(workspace):
    create_workflow(
        workspace,
        nodes=[
            condition_node(
                "Só WhatsApp",
                field="contact.source",
                operator="equals",
                value="whatsapp",
            ),
            action_node("Etiquetar", action="add_tag", tag="WhatsApp"),
        ],
    )
    contact = crm_services.create_contact(
        tenant=workspace.tenant,
        first_name="Bruno",
        phone="+244923000222",
        source="manual",
    )
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get()
        assert execution.status == WorkflowExecution.Status.SUCCESS
        assert not ContactTagLink.objects.filter(contact=contact).exists()
        assert execution.logs.filter(message__icontains="interrompida").exists()


def test_grafo_com_ramificacao_true_e_false_por_arestas(workspace):
    workflow = create_workflow(
        workspace, event_type=WorkflowTrigger.EventType.CONTACT_CREATED, activate=False
    )
    with tenant_context(workspace.tenant):
        condition = WorkflowNode.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            node_type=WorkflowNode.NodeType.CONDITION,
            name="É WhatsApp?",
            config={"field": "contact.source", "operator": "equals", "value": "whatsapp"},
        )
        true_node = WorkflowNode.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            node_type=WorkflowNode.NodeType.ACTION,
            name="Avisar WhatsApp",
            config={
                "action": "send_notification",
                "title": "Veio do WhatsApp",
                "user": workspace.owner.email,
            },
        )
        false_node = WorkflowNode.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            node_type=WorkflowNode.NodeType.ACTION,
            name="Etiquetar manual",
            config={"action": "add_tag", "tag": "Manual"},
        )
        WorkflowEdge.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            source_node=condition,
            target_node=true_node,
            branch_key="true",
        )
        WorkflowEdge.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            source_node=condition,
            target_node=false_node,
            branch_key="false",
        )
    services.toggle_workflow(
        tenant=workspace.tenant, workflow=workflow, actor=workspace.owner
    )

    wa_contact = crm_services.create_contact(
        tenant=workspace.tenant,
        first_name="Wa",
        phone="+244923000333",
        source="whatsapp",
    )
    manual_contact = crm_services.create_contact(
        tenant=workspace.tenant,
        first_name="Manual",
        phone="+244923000444",
        source="manual",
    )
    with tenant_context(workspace.tenant):
        assert Notification.objects.filter(
            user=workspace.owner, title="Veio do WhatsApp"
        ).count() == 1
        assert ContactTagLink.objects.filter(
            contact=manual_contact, tag__name="Manual"
        ).exists()
        assert not ContactTagLink.objects.filter(contact=wa_contact).exists()
        assert WorkflowExecution.objects.filter(
            workflow=workflow, status=WorkflowExecution.Status.SUCCESS
        ).count() == 2


def test_ciclo_no_grafo_falha_de_forma_controlada(workspace):
    workflow = create_workflow(
        workspace, event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT, activate=False
    )
    with tenant_context(workspace.tenant):
        first = WorkflowNode.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            node_type=WorkflowNode.NodeType.CONDITION,
            name="Sempre verdadeiro",
            config={"field": "source", "operator": "equals", "value": "manual"},
        )
        second = WorkflowNode.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            node_type=WorkflowNode.NodeType.ACTION,
            name="Notificar",
            config={
                "action": "send_notification",
                "title": "Ciclo",
                "user": workspace.owner.email,
            },
        )
        WorkflowEdge.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            source_node=first,
            target_node=second,
            branch_key="true",
        )
        WorkflowEdge.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            source_node=second,
            target_node=first,
            branch_key="true",
        )
    services.toggle_workflow(
        tenant=workspace.tenant, workflow=workflow, actor=workspace.owner
    )
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="ciclo-1",
        payload={"source": "manual"},
    )
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get(workflow=workflow)
        assert execution.status == WorkflowExecution.Status.FAILED
        assert "ciclo" in execution.error_message.lower()
        assert execution.logs.filter(level=WorkflowLog.Level.ERROR).exists()


def test_idempotencia_do_evento_e_limite_diario_de_execucoes(workspace):
    workflow = create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        max_executions_per_day=1,
        nodes=[
            action_node(
                "Notificar",
                action="send_notification",
                title="Evento agendado",
                user="{{user_email}}",
            )
        ],
    )
    payload = {"user_email": workspace.owner.email}
    first = services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="evento-1",
        payload=payload,
    )
    assert len(first) == 1
    repeated = services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="evento-1",
        payload=payload,
    )
    assert repeated == []
    second = services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="evento-2",
        payload=payload,
    )
    assert len(second) == 1
    with tenant_context(workspace.tenant):
        executions = list(
            WorkflowExecution.objects.filter(workflow=workflow).order_by("id")
        )
        assert len(executions) == 2
        assert executions[0].status == WorkflowExecution.Status.SUCCESS
        assert executions[1].status == WorkflowExecution.Status.SKIPPED
        assert "limite" in executions[1].error_message.lower()
        assert Notification.objects.filter(
            user=workspace.owner, title="Evento agendado"
        ).count() == 1


def test_trigger_config_filtra_eventos(workspace):
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.CONTACT_CREATED,
        trigger_config={"source": "whatsapp"},
        nodes=[
            action_node(
                "Notificar",
                action="send_notification",
                title="Novo WhatsApp",
                user=workspace.owner.email,
            )
        ],
    )
    crm_services.create_contact(
        tenant=workspace.tenant, first_name="Sem", phone="+244923000555", source="manual"
    )
    crm_services.create_contact(
        tenant=workspace.tenant,
        first_name="Com",
        phone="+244923000556",
        source="whatsapp",
    )
    with tenant_context(workspace.tenant):
        assert WorkflowExecution.objects.count() == 1
        assert Notification.objects.filter(title="Novo WhatsApp").count() == 1


# --- Retries, backoff, falhas e reprocessamento ------------------------------


def test_retry_com_backoff_recupera_de_falha_temporaria(workspace, monkeypatch):
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        nodes=[
            action_node(
                "Tarefa",
                action="create_task",
                title="Tarefa após retry",
            )
        ],
    )
    original = engine._execute_action
    calls = {"count": 0}

    def flaky(node, payload, execution, workflow, actor):
        calls["count"] += 1
        if calls["count"] < 3:
            raise RuntimeError("falha temporária simulada")
        return original(node, payload, execution, workflow, actor)

    monkeypatch.setattr(engine, "_execute_action", flaky)
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="retry-1",
        payload={},
    )
    assert calls["count"] == 3
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get()
        assert execution.status == WorkflowExecution.Status.SUCCESS
        assert execution.attempt == 3
        assert Task.objects.filter(title="Tarefa após retry").count() == 1
        warnings = execution.logs.filter(level=WorkflowLog.Level.WARNING)
        assert warnings.count() == 2
        assert any("tentativa" in log.message.lower() for log in warnings)


def test_falha_apos_tentativas_fica_falhada_e_reprocessamento_recupera(
    workspace, monkeypatch
):
    workflow = create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        nodes=[action_node("Tarefa", action="create_task", title="Recuperável")],
    )
    original = engine._execute_action
    calls = {"count": 0}

    def broken(*args, **kwargs):
        calls["count"] += 1
        raise RuntimeError("falha permanente simulada")

    monkeypatch.setattr(engine, "_execute_action", broken)
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="falha-1",
        payload={},
    )
    assert calls["count"] == engine.MAX_ATTEMPTS
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get(workflow=workflow)
        assert execution.status == WorkflowExecution.Status.FAILED
        assert execution.attempt == engine.MAX_ATTEMPTS
        assert "falha permanente simulada" in execution.error_message
        assert execution.logs.filter(level=WorkflowLog.Level.ERROR).exists()
        assert not Task.objects.filter(title="Recuperável").exists()

    monkeypatch.setattr(engine, "_execute_action", original)
    with tenant_context(workspace.tenant):
        supervisor = add_user_to(workspace, "sup@example.com", "supervisor").user
        with pytest.raises(PermissionDenied):
            services.reprocess_execution(
                tenant=workspace.tenant, execution=execution, actor=supervisor
            )
        reprocessed = services.reprocess_execution(
            tenant=workspace.tenant, execution=execution, actor=workspace.owner
        )
        assert reprocessed.status == WorkflowExecution.Status.SUCCESS
        assert reprocessed.attempt == 1
        assert Task.objects.filter(title="Recuperável").count() == 1
        assert reprocessed.logs.filter(message__icontains="reprocessamento").exists()


# --- Acções ------------------------------------------------------------------


def test_trigger_message_received_e_accoes_de_conversa_e_mensagem(
    workspace, meta_send
):
    agent_membership = add_user_to(workspace, "agente@example.com", "agent")
    channel = make_channel(workspace)
    contact, conversation = make_conversation(workspace, channel=channel)
    message = add_inbound_message(workspace, conversation, body="Quero saber preços")

    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.MESSAGE_RECEIVED,
        nodes=[
            action_node(
                "Etiquetar conversa",
                action="add_tag",
                tag="Atendido",
                target="conversation",
            ),
            action_node(
                "Atribuir atendente",
                action="assign_agent",
                user=agent_membership.user.email,
            ),
            action_node("Alterar estado", action="change_status", status="pending"),
            action_node(
                "Responder",
                action="send_message",
                body="Olá {{contact.first_name}}, já estamos a atender.",
            ),
            action_node(
                "Notificar responsável",
                action="send_notification",
                title="Mensagem recebida",
                body="{{message_body}}",
                user=workspace.owner.email,
            ),
        ],
    )
    message_received.send(
        sender=Message,
        tenant_id=workspace.tenant.pk,
        conversation_id=conversation.pk,
        message_id=message.pk,
    )
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get()
        assert execution.status == WorkflowExecution.Status.SUCCESS, execution.error_message
        conversation.refresh_from_db()
        assert conversation.status == Conversation.Status.PENDING
        assert conversation.assigned_to_id == agent_membership.user_id
        assert ConversationLabel.objects.filter(
            conversation=conversation, tag__name="Atendido"
        ).exists()
        assert ContactTagLink.objects.filter(
            contact=contact, tag__name="Atendido"
        ).exists()
        assert ConversationAssignment.objects.filter(
            conversation=conversation, action="assigned"
        ).exists()
        outbound = Message.objects.get(
            conversation=conversation, direction=Message.Direction.OUTBOUND
        )
        assert outbound.body == "Olá Ana, já estamos a atender."
        assert outbound.sender_type == Message.SenderType.AUTOMATION
        assert outbound.status == Message.Status.SENT
        assert Notification.objects.filter(
            user=workspace.owner, title="Mensagem recebida", body="Quero saber preços"
        ).exists()
        assert Notification.objects.filter(
            user=agent_membership.user, type="conversation.assigned"
        ).exists()
    assert len(meta_send) == 1
    assert meta_send[0][2]["json_body"]["text"]["body"] == "Olá Ana, já estamos a atender."


def test_handoff_conversation_atribui_e_regista_nota_interna(workspace):
    agent = add_user_to(workspace, "destino@example.com", "agent").user
    channel = make_channel(workspace)
    _, conversation = make_conversation(workspace, channel=channel)
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        nodes=[
            action_node(
                "Encaminhar",
                action="handoff_conversation",
                conversation="{{conversation_id}}",
                user=agent.email,
                note="Encaminhada pela automação.",
            )
        ],
    )
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key=f"handoff-{conversation.pk}",
        payload={"conversation_id": str(conversation.public_id)},
    )
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get()
        assert execution.status == WorkflowExecution.Status.SUCCESS, execution.error_message
        conversation.refresh_from_db()
        assert conversation.assigned_to_id == agent.pk
        note = InternalNote.objects.get(conversation=conversation)
        assert note.body == "Encaminhada pela automação."
        assert note.author_id == workspace.owner.pk


def test_accoes_create_e_update_contact_e_lead_created(workspace):
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        trigger_config={"origem": "criar"},
        nodes=[
            action_node(
                "Criar contacto",
                action="create_contact",
                first_name="Maria",
                last_name="Cliente",
                phone="+244923000777",
                source="web",
            )
        ],
    )
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="criar-contacto-1",
        payload={"origem": "criar"},
    )
    with tenant_context(workspace.tenant):
        contact = Contact.objects.get(first_name="Maria")
        execution = WorkflowExecution.objects.get()
        assert execution.status == WorkflowExecution.Status.SUCCESS, execution.error_message
        assert execution.result["actions"][0]["result"]["contact_id"] == str(contact.public_id)

    update_workflow = create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        trigger_config={"origem": "actualizar"},
        nodes=[
            action_node(
                "Actualizar contacto",
                action="update_contact",
                status="customer",
                category="VIP",
            )
        ],
    )
    assert update_workflow.pk
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="actualizar-contacto-1",
        payload={"origem": "actualizar", "contact_id": str(contact.public_id)},
    )
    with tenant_context(workspace.tenant):
        contact.refresh_from_db()
        assert contact.status == Contact.Status.CUSTOMER
        assert contact.category == "VIP"

    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.LEAD_CREATED,
        trigger_config={"origin": "criar-lead"},
        nodes=[
            action_node(
                "Notificar lead",
                action="send_notification",
                title="Novo lead: {{lead.title}}",
                user=workspace.owner.email,
            )
        ],
    )
    lead = crm_services.create_lead(
        tenant=workspace.tenant,
        contact=contact,
        title="Proposta comercial",
        origin="criar-lead",
        priority="high",
    )
    with tenant_context(workspace.tenant):
        assert Notification.objects.filter(
            user=workspace.owner, title="Novo lead: Proposta comercial"
        ).exists()
        assert lead.status == Lead.Status.NEW


def test_entity_status_changed_dispara_por_alteracao_de_lead(workspace):
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.STATUS_CHANGED,
        trigger_config={"entity_type": "lead", "to_status": "qualified"},
        nodes=[
            action_node(
                "Tarefa de qualificação",
                action="create_task",
                title="Contactar lead {{lead.title}}",
                assignee=workspace.owner.email,
            )
        ],
    )
    contact = crm_services.create_contact(
        tenant=workspace.tenant, first_name="Lead", phone="+244923000888"
    )
    lead = crm_services.create_lead(
        tenant=workspace.tenant, contact=contact, title="Oportunidade", origin="site"
    )
    crm_services.update_lead(tenant=workspace.tenant, lead=lead, status="contacted")
    crm_services.update_lead(tenant=workspace.tenant, lead=lead, status="qualified")
    with tenant_context(workspace.tenant):
        executions = list(WorkflowExecution.objects.order_by("id"))
        assert len(executions) == 1
        assert executions[0].status == WorkflowExecution.Status.SUCCESS
        task = Task.objects.get(title="Contactar lead Oportunidade")
        assert task.contact_id == contact.pk
        assert task.assignee_id == workspace.owner.pk


def test_accao_create_appointment_falha_controladamente_com_configuracao_invalida(workspace):
    # create_appointment ja existe (Sprint 08), mas falha de forma controlada
    # quando a configuracao nao permite resolver o contacto/agendamento.
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        nodes=[
            action_node(
                "Criar marcacao",
                action="create_appointment",
                contact="{{contact_id}}",
            )
        ],
    )
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="appointment-config-invalida",
        payload={},
    )
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get()
        assert execution.status == WorkflowExecution.Status.FAILED
        assert "contacto" in execution.error_message.lower()


def test_accao_run_ai_action_invoca_agente_knowledge(workspace):
    from apps.knowledge import services as knowledge_services
    from apps.knowledge.models import AIAgentExecution

    knowledge_base = knowledge_services.create_knowledge_base(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="FAQ automacao",
    )
    document = knowledge_services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=knowledge_base,
        title="Horario",
        source_type="text",
        content_text="A loja abre de segunda a sexta das 09:00 as 17:00.",
    )
    knowledge_services.process_document(tenant=workspace.tenant, document=document)
    agent = knowledge_services.create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Agente workflow",
        knowledge_base_ids=[knowledge_base.pk],
    )
    workflow = create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        nodes=[
            action_node(
                "Consultar FAQ",
                action="run_ai_action",
                agent_id=agent.pk,
                query="Qual o horario da loja?",
            )
        ],
    )

    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="run-ai-action",
        payload={},
    )

    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get(workflow=workflow)
        ai_execution = AIAgentExecution.objects.get(ai_agent=agent)
        assert execution.status == WorkflowExecution.Status.SUCCESS
        assert ai_execution.status == AIAgentExecution.Status.SUCCESS
        assert "09:00" in ai_execution.result_summary


def test_reprocessamento_autorizado_e_historico_de_logs(workspace):
    workflow = create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        nodes=[
            action_node(
                "Notificar",
                action="send_notification",
                title="Reprocessável",
                user=workspace.owner.email,
            )
        ],
    )
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="reprocesso-1",
        payload={},
    )
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get(workflow=workflow)
        assert execution.status == WorkflowExecution.Status.SUCCESS
        services.reprocess_execution(
            tenant=workspace.tenant, execution=execution, actor=workspace.owner
        )
        assert Notification.objects.filter(title="Reprocessável").count() == 2
        assert execution.logs.count() >= 3


# --- Triggers agendados ------------------------------------------------------


def test_scan_overdue_tasks_e_conversacao_sem_resposta(workspace):
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.TASK_OVERDUE,
        nodes=[
            action_node(
                "Avisar tarefa vencida",
                action="send_notification",
                title="Vencida: {{title}}",
                user=workspace.owner.email,
            )
        ],
    )
    contact = crm_services.create_contact(
        tenant=workspace.tenant, first_name="Carlos", phone="+244923000999"
    )
    crm_services.create_task(
        tenant=workspace.tenant,
        actor=workspace.owner,
        title="Ligar ao cliente",
        contact=contact,
        due_at=timezone.now() - timedelta(hours=1),
    )
    services.scan_overdue_tasks(tenant=workspace.tenant)
    services.scan_overdue_tasks(tenant=workspace.tenant)
    with tenant_context(workspace.tenant):
        assert Notification.objects.filter(
            user=workspace.owner, title="Vencida: Ligar ao cliente"
        ).count() == 1

    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.NO_RESPONSE,
        nodes=[
            action_node(
                "Tarefa sem resposta",
                action="create_task",
                title="Retomar conversa de {{contact.first_name}}",
            )
        ],
    )
    channel = make_channel(workspace)
    _, conversation = make_conversation(
        workspace, channel=channel, first_name="Inês", phone="+244923000121"
    )
    with tenant_context(workspace.tenant):
        old = timezone.now() - timedelta(hours=6)
        Conversation.objects.filter(pk=conversation.pk).update(
            last_message_at=old, is_unread=True
        )
    services.scan_unanswered_conversations(
        tenant=workspace.tenant, hours=4, now=timezone.now()
    )
    with tenant_context(workspace.tenant):
        assert Task.objects.filter(title="Retomar conversa de Inês").exists()


def test_scan_due_events_percorre_tenants_activos(workspace):
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.TASK_OVERDUE,
        nodes=[
            action_node(
                "Avisar",
                action="send_notification",
                title="Vencida beat",
                user=workspace.owner.email,
            )
        ],
    )
    contact = crm_services.create_contact(
        tenant=workspace.tenant, first_name="Beat", phone="+244923000131"
    )
    crm_services.create_task(
        tenant=workspace.tenant,
        actor=workspace.owner,
        title="Tarefa beat",
        contact=contact,
        due_at=timezone.now() - timedelta(minutes=5),
    )
    result = scan_due_events()
    assert result["task_overdue"] >= 1
    with tenant_context(workspace.tenant):
        assert Notification.objects.filter(title="Vencida beat").exists()


# --- Permissões e isolamento multi-tenant ------------------------------------


def test_permissoes_web_por_papel_e_isolamento_tenant(client, workspace, other_workspace):
    workflow = create_workflow(
        workspace,
        name="Workflow A",
        nodes=[action_node("Notificar", action="send_notification", title="A")],
    )
    detail_url = reverse("automation:workflow_detail", args=[workflow.public_id])
    create_url = reverse("automation:workflow_create")
    toggle_url = reverse("automation:workflow_toggle", args=[workflow.public_id])
    list_url = reverse("automation:workflow_list")
    executions_url = reverse("automation:execution_list")
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.create(
            tenant=workspace.tenant,
            workflow=workflow,
            trigger_event_type="contact.created",
            status=WorkflowExecution.Status.FAILED,
            idempotency_key="perm-test",
        )
    reprocess_url = reverse(
        "automation:execution_reprocess", args=[execution.public_id]
    )
    payload = {
        "name": "Novo",
        "description": "",
        "trigger_event_type": "contact.created",
        "trigger_config": "{}",
        "max_executions_per_day": "10",
    }

    supervisor = add_user_to(workspace, "supervisor@example.com", "supervisor").user
    open_session(client, supervisor, workspace)
    assert client.get(list_url).status_code == 200
    assert client.get(detail_url).status_code == 200
    assert client.get(executions_url).status_code == 200
    assert "Novo workflow" not in client.get(list_url).content.decode()
    assert client.post(create_url, payload).status_code == 403
    assert client.post(toggle_url).status_code == 403
    assert client.post(reprocess_url).status_code == 403

    analyst = add_user_to(workspace, "analyst@example.com", "analyst").user
    open_session(client, analyst, workspace)
    assert client.get(list_url).status_code == 200
    assert client.post(toggle_url).status_code == 403

    agent = add_user_to(workspace, "agent-ui@example.com", "agent").user
    open_session(client, agent, workspace)
    assert client.get(list_url).status_code == 403
    assert client.get(detail_url).status_code == 403
    home = client.get(reverse("core:home"))
    if home.status_code == 200:
        assert "Automações" not in home.content.decode()

    marketing = add_user_to(workspace, "marketing@example.com", "marketing_manager").user
    open_session(client, marketing, workspace)
    assert client.get(create_url).status_code == 200
    response = client.post(create_url, {**payload, "name": "Criado pelo marketing"})
    assert response.status_code == 302
    assert client.post(toggle_url).status_code == 302
    with tenant_context(workspace.tenant):
        assert Workflow.objects.filter(name="Criado pelo marketing").exists()

    other_client = Client()
    open_session(other_client, other_workspace.owner, other_workspace)
    assert other_client.get(detail_url).status_code == 404
    assert "Workflow A" not in other_client.get(list_url).content.decode()


def test_interface_web_por_formularios_criacao_edicao_toggle_e_historico(
    client, workspace
):
    open_session(client, workspace.owner, workspace)
    list_url = reverse("automation:workflow_list")
    create_url = reverse("automation:workflow_create")
    response = client.get(list_url)
    assert response.status_code == 200
    html = response.content.decode()
    assert "Automações" in html
    assert "Novo workflow" in html

    invalid = client.post(
        create_url,
        {
            "name": "Config inválida",
            "description": "",
            "trigger_event_type": "contact.created",
            "trigger_config": "{nao-e-json",
            "max_executions_per_day": "10",
        },
    )
    assert invalid.status_code == 200
    assert "JSON" in invalid.content.decode()
    with tenant_context(workspace.tenant):
        assert not Workflow.objects.filter(name="Config inválida").exists()

    response = client.post(
        create_url,
        {
            "name": "Boas-vindas",
            "description": "Automação de boas-vindas",
            "trigger_event_type": "contact.created",
            "trigger_config": '{"source": "manual"}',
            "max_executions_per_day": "25",
        },
    )
    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        workflow = Workflow.objects.get(name="Boas-vindas")
        assert workflow.status == Workflow.Status.DRAFT
        assert workflow.triggers.get().config == {"source": "manual"}

    # Adicionar nó por formulário.
    node_url = reverse("automation:node_create", args=[workflow.public_id])
    response = client.post(
        node_url,
        {
            "node_type": "condition",
            "name": "Origem manual",
            "config": '{"field": "contact.source", "operator": "equals", "value": "manual"}',
        },
    )
    assert response.status_code == 302
    response = client.post(
        node_url,
        {
            "node_type": "action",
            "name": "Criar tarefa",
            "config": '{"action": "create_task", "title": "Ligar amanhã"}',
        },
    )
    assert response.status_code == 302
    response = client.post(
        node_url,
        {
            "node_type": "action",
            "name": "Acção inválida",
            "config": '{"action": "explodir"}',
        },
        follow=True,
    )
    assert response.status_code == 200
    with tenant_context(workspace.tenant):
        assert workflow.nodes.count() == 2

    # Editar workflow.
    response = client.post(
        reverse("automation:workflow_update", args=[workflow.public_id]),
        {
            "name": "Boas-vindas actualizado",
            "description": "Descrição nova",
            "trigger_event_type": "contact.created",
            "trigger_config": '{"source": "manual"}',
            "max_executions_per_day": "30",
        },
    )
    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        workflow.refresh_from_db()
        assert workflow.name == "Boas-vindas actualizado"
        assert workflow.max_executions_per_day == 30

    # Activar e executar via contacto.
    toggle_url = reverse("automation:workflow_toggle", args=[workflow.public_id])
    response = client.post(toggle_url)
    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        workflow.refresh_from_db()
        assert workflow.status == Workflow.Status.ACTIVE
    contact = crm_services.create_contact(
        tenant=workspace.tenant,
        first_name="Eva",
        phone="+244923000141",
        source="manual",
    )
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get(workflow=workflow)
        assert execution.status == WorkflowExecution.Status.SUCCESS
        assert Task.objects.filter(contact=contact, title="Ligar amanhã").exists()

    # Histórico de execuções e detalhe com logs.
    executions_url = reverse("automation:execution_list")
    response = client.get(executions_url)
    assert response.status_code == 200
    history_html = response.content.decode()
    assert "Boas-vindas actualizado" in history_html
    assert "Concluida" in history_html
    detail_execution_url = reverse(
        "automation:execution_detail", args=[execution.public_id]
    )
    response = client.get(detail_execution_url)
    assert response.status_code == 200
    execution_html = response.content.decode()
    assert "Registos" in execution_html
    assert "Reprocessar execução" in execution_html
    assert "Ligar amanhã" in execution_html or "create_task" in execution_html

    # Reprocessar e pausar (desactivar).
    response = client.post(
        reverse("automation:execution_reprocess", args=[execution.public_id])
    )
    assert response.status_code == 302
    response = client.post(toggle_url)
    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        workflow.refresh_from_db()
        assert workflow.status == Workflow.Status.PAUSED
    crm_services.create_contact(
        tenant=workspace.tenant,
        first_name="Pausado",
        phone="+244923000142",
        source="manual",
    )
    with tenant_context(workspace.tenant):
        assert WorkflowExecution.objects.filter(workflow=workflow).count() == 1

    # Remover nó.
    with tenant_context(workspace.tenant):
        node = workflow.nodes.first()
    response = client.post(
        reverse("automation:node_delete", args=[workflow.public_id, node.pk])
    )
    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        assert workflow.nodes.count() == 1

    # Workflow de outro tenant não aparece e detalhe devolve 404.
    response = client.get(reverse("automation:workflow_list"))
    assert "Boas-vindas actualizado" in response.content.decode()


def test_detalhe_de_execucao_de_outro_tenant_devolve_404(
    client, workspace, other_workspace
):
    create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        nodes=[action_node("Notificar", action="send_notification", title="X")],
    )
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="isolado",
        payload={},
    )
    execution = WorkflowExecution.objects.unscoped().get()
    open_session(client, other_workspace.owner, other_workspace)
    assert (
        client.get(
            reverse("automation:execution_detail", args=[execution.public_id])
        ).status_code
        == 404
    )


# --- API REST ----------------------------------------------------------------


def test_api_workflows_criar_listar_editar_toggle_e_execucoes(api_client, workspace):
    assert api_client.get("/api/v1/workflows/").status_code == 401

    auth = api_auth(workspace.owner, workspace)
    response = api_client.post(
        "/api/v1/workflows/",
        {
            "name": "API Workflow",
            "description": "Criado pela API",
            "trigger_event_type": "contact.created",
            "trigger_config": {"source": "manual"},
            "max_executions_per_day": 5,
            "nodes": [
                {
                    "node_type": "condition",
                    "name": "Manual",
                    "config": {
                        "field": "contact.source",
                        "operator": "equals",
                        "value": "manual",
                    },
                },
                {
                    "node_type": "action",
                    "name": "Tarefa API",
                    "config": {"action": "create_task", "title": "Tarefa via API"},
                },
            ],
        },
        format="json",
        **auth,
    )
    assert response.status_code == 201, response.data
    data = response.data
    assert data["name"] == "API Workflow"
    assert data["status"] == "draft"
    assert data["triggers"][0]["event_type"] == "contact.created"
    assert data["triggers"][0]["config"] == {"source": "manual"}
    assert len(data["nodes"]) == 2
    public_id = data["public_id"]

    response = api_client.get("/api/v1/workflows/", **auth)
    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["public_id"] == public_id

    response = api_client.get(f"/api/v1/workflows/{public_id}/", **auth)
    assert response.status_code == 200

    response = api_client.patch(
        f"/api/v1/workflows/{public_id}/",
        {"name": "API Workflow editado", "max_executions_per_day": 10},
        format="json",
        **auth,
    )
    assert response.status_code == 200, response.data
    assert response.data["name"] == "API Workflow editado"
    assert response.data["max_executions_per_day"] == 10

    response = api_client.post(
        "/api/v1/workflows/",
        {"name": "Sem trigger"},
        format="json",
        **auth,
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "validation_error"

    response = api_client.post(f"/api/v1/workflows/{public_id}/toggle/", {}, **auth)
    assert response.status_code == 200
    assert response.data["status"] == "active"

    crm_services.create_contact(
        tenant=workspace.tenant,
        first_name="API",
        phone="+244923000151",
        source="manual",
    )
    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get(workflow__public_id=public_id)
        assert execution.status == WorkflowExecution.Status.SUCCESS
        execution_public_id = str(execution.public_id)

    response = api_client.get(
        f"/api/v1/workflows/{public_id}/executions/", **auth
    )
    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["status"] == "success"

    response = api_client.get(f"/api/v1/executions/{execution_public_id}/logs/", **auth)
    assert response.status_code == 200
    assert response.data["count"] >= 1
    assert any(
        item["message"] == "Execucao concluida com sucesso (2 passo(s))."
        or "concluida" in item["message"].lower()
        for item in response.data["results"]
    )

    response = api_client.post(
        f"/api/v1/executions/{execution_public_id}/reprocess/", {}, format="json", **auth
    )
    assert response.status_code == 202
    assert response.data["status"] == "success"

    response = api_client.post(f"/api/v1/workflows/{public_id}/toggle/", {}, **auth)
    assert response.status_code == 200
    assert response.data["status"] == "paused"


def test_api_permissoes_e_isolamento_tenant(api_client, workspace, other_workspace):
    workflow = create_workflow(
        workspace,
        name="API permissões",
        nodes=[action_node("Notificar", action="send_notification", title="Y")],
    )
    public_id = str(workflow.public_id)
    auth = api_auth(workspace.owner, workspace)

    assert api_client.get("/api/v1/workflows/", **auth).status_code == 200
    assert (
        api_client.get("/api/v1/workflows/", HTTP_AUTHORIZATION=auth["HTTP_AUTHORIZATION"]).status_code
        == 403
    )
    bad_org = {
        **auth,
        "HTTP_X_ORGANIZATION_ID": "00000000-0000-0000-0000-000000000000",
    }
    response = api_client.get("/api/v1/workflows/", **bad_org)
    assert response.status_code == 403
    assert response.data["error"]["code"] == "tenant_mismatch"

    supervisor = add_user_to(workspace, "api-sup@example.com", "supervisor").user
    supervisor_auth = api_auth(supervisor, workspace)
    assert api_client.get("/api/v1/workflows/", **supervisor_auth).status_code == 200
    assert (
        api_client.get(
            f"/api/v1/workflows/{public_id}/executions/", **supervisor_auth
        ).status_code
        == 200
    )
    response = api_client.post(
        "/api/v1/workflows/",
        {
            "name": "Negado",
            "trigger_event_type": "contact.created",
        },
        format="json",
        **supervisor_auth,
    )
    assert response.status_code == 403
    assert response.data["error"]["code"] == "permission_denied"
    assert (
        api_client.post(
            f"/api/v1/workflows/{public_id}/toggle/", {}, format="json", **supervisor_auth
        ).status_code
        == 403
    )

    analyst = add_user_to(workspace, "api-analyst@example.com", "analyst").user
    analyst_auth = api_auth(analyst, workspace)
    assert api_client.get("/api/v1/workflows/", **analyst_auth).status_code == 200
    assert (
        api_client.post(
            f"/api/v1/workflows/{public_id}/toggle/", {}, format="json", **analyst_auth
        ).status_code
        == 403
    )

    agent = add_user_to(workspace, "api-agent@example.com", "agent").user
    agent_auth = api_auth(agent, workspace)
    assert api_client.get("/api/v1/workflows/", **agent_auth).status_code == 403

    other_auth = api_auth(other_workspace.owner, other_workspace)
    response = api_client.get("/api/v1/workflows/", **other_auth)
    assert response.status_code == 200
    assert response.data["count"] == 0
    assert (
        api_client.get(f"/api/v1/workflows/{public_id}/", **other_auth).status_code
        == 404
    )
    assert (
        api_client.get(
            f"/api/v1/workflows/{public_id}/executions/", **other_auth
        ).status_code
        == 404
    )


# --- Serviços / validações ---------------------------------------------------


def test_servico_exige_permissao_validacao_e_tenant_correcto(workspace, other_workspace):
    supervisor = add_user_to(workspace, "svc-sup@example.com", "supervisor").user
    with pytest.raises(PermissionDenied):
        services.create_workflow(
            tenant=workspace.tenant,
            actor=supervisor,
            name="Sem permissão",
            trigger_event_type="contact.created",
        )
    with pytest.raises(ValidationError):
        services.create_workflow(
            tenant=workspace.tenant,
            actor=workspace.owner,
            name="Trigger inválido",
            trigger_event_type="evento.invalido",
        )
    with pytest.raises(ValidationError):
        services.create_workflow(
            tenant=workspace.tenant,
            actor=workspace.owner,
            name="Nó inválido",
            trigger_event_type="contact.created",
            nodes=[{"node_type": "action", "name": "X", "config": {"action": "nao_existe"}}],
        )
    workflow = services.create_workflow(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Tenant A",
        trigger_event_type="contact.created",
    )
    with tenant_context(other_workspace.tenant), pytest.raises(ValidationError):
        services.toggle_workflow(
            tenant=other_workspace.tenant,
            workflow=workflow,
            actor=other_workspace.owner,
        )


def test_emissao_de_eventos_e_ignorada_se_trigger_inactivo_ou_workflow_pausado(workspace):
    workflow = create_workflow(
        workspace,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        nodes=[action_node("Notificar", action="send_notification", title="Não correr")],
    )
    with tenant_context(workspace.tenant):
        WorkflowTrigger.objects.filter(workflow=workflow).update(is_active=False)
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="inactivo-1",
        payload={},
    )
    with tenant_context(workspace.tenant):
        assert not WorkflowExecution.objects.exists()
        WorkflowTrigger.objects.filter(workflow=workflow).update(is_active=True)
    services.toggle_workflow(
        tenant=workspace.tenant, workflow=workflow, actor=workspace.owner
    )
    with tenant_context(workspace.tenant):
        workflow.refresh_from_db()
        assert workflow.status == Workflow.Status.PAUSED
    services.emit_event(
        tenant=workspace.tenant,
        event_type=WorkflowTrigger.EventType.SCHEDULE_EVENT,
        event_key="pausado-1",
        payload={},
    )
    with tenant_context(workspace.tenant):
        assert not WorkflowExecution.objects.exists()
