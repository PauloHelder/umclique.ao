"""Ligação dos agentes IA aos canais WhatsApp da própria organização."""

from types import SimpleNamespace

import pytest

from apps.crm.services import create_contact
from apps.knowledge import receivers, tasks
from apps.knowledge.models import AIAgent, AIAgentExecution
from apps.knowledge.services import (
    create_agent,
    create_document,
    create_knowledge_base,
    process_document,
    run_ai_action,
)
from apps.tenants.context import tenant_context
from apps.whatsapp.models import Channel, Conversation, Message
from apps.whatsapp.signals import message_received

pytestmark = pytest.mark.django_db


def _inbound_message(workspace, *, assigned_to=None, body="Qual é o horário de atendimento?"):
    with tenant_context(workspace.tenant):
        channel = Channel.objects.create(
            tenant=workspace.tenant,
            name="Canal IA",
            type=Channel.Type.WHATSAPP,
            is_active=True,
        )
        contact = create_contact(
            tenant=workspace.tenant,
            actor=workspace.owner,
            first_name="Cliente",
            phone="+244923456789",
            source="whatsapp",
        )
        conversation = Conversation.objects.create(
            tenant=workspace.tenant,
            channel=channel,
            contact=contact,
            assigned_to=assigned_to,
        )
        message = Message.objects.create(
            tenant=workspace.tenant,
            conversation=conversation,
            contact=contact,
            direction=Message.Direction.INBOUND,
            sender_type=Message.SenderType.CONTACT,
            body=body,
        )
    return channel, conversation, message


def _create_channel_agent(workspace, channel, name):
    kb = create_knowledge_base(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name=f"FAQ {name}",
    )
    return create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name=name,
        channel=channel,
        knowledge_base_ids=[kb.pk],
        chat_provider=AIAgent.ChatProvider.OPENAI,
        chat_model="gpt-test",
        chat_api_key="org-private-key",
    )


def test_inbound_enfileira_agente_activo_associado_ao_canal(workspace, monkeypatch):
    channel, conversation, message = _inbound_message(workspace)
    agent = _create_channel_agent(workspace, channel, "Assistente WhatsApp")
    queued = []
    monkeypatch.setattr(
        receivers.process_inbound_agent_message,
        "delay",
        lambda **kwargs: queued.append(kwargs),
    )

    message_received.send(
        sender=Message,
        tenant_id=workspace.tenant.pk,
        conversation_id=conversation.pk,
        message_id=message.pk,
    )

    assert queued == [
        {
            "tenant_id": workspace.tenant.pk,
            "agent_id": agent.pk,
            "conversation_id": conversation.pk,
            "message_id": message.pk,
        }
    ]


def test_inbound_nao_enfileira_se_a_conversa_ja_foi_atribuida_a_humano(
    workspace, monkeypatch
):
    channel, conversation, message = _inbound_message(
        workspace, assigned_to=workspace.owner
    )
    _create_channel_agent(workspace, channel, "Assistente atribuído")
    queued = []
    monkeypatch.setattr(
        receivers.process_inbound_agent_message,
        "delay",
        lambda **kwargs: queued.append(kwargs),
    )

    message_received.send(
        sender=Message,
        tenant_id=workspace.tenant.pk,
        conversation_id=conversation.pk,
        message_id=message.pk,
    )

    assert queued == []


def test_inbound_nao_enfileira_palavra_chave_de_optout(workspace, monkeypatch):
    channel, conversation, message = _inbound_message(workspace, body="PARAR")
    kb = create_knowledge_base(
        tenant=workspace.tenant, actor=workspace.owner, name="FAQ optout"
    )
    create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Assistente optout",
        channel=channel,
        knowledge_base_ids=[kb.pk],
        chat_provider=AIAgent.ChatProvider.OPENAI,
        chat_model="gpt-test",
        chat_api_key="org-private-key",
    )
    queued = []
    monkeypatch.setattr(
        receivers.process_inbound_agent_message,
        "delay",
        lambda **kwargs: queued.append(kwargs),
    )

    message_received.send(
        sender=Message,
        tenant_id=workspace.tenant.pk,
        conversation_id=conversation.pk,
        message_id=message.pk,
    )

    assert queued == []


def test_task_processa_mensagem_e_nao_duplica_execucao(workspace, monkeypatch):
    channel, conversation, message = _inbound_message(workspace)
    agent = _create_channel_agent(workspace, channel, "Assistente Task")
    calls = []

    def fake_run_agent(**kwargs):
        calls.append(kwargs)
        with tenant_context(workspace.tenant):
            return AIAgentExecution.objects.create(
                tenant=workspace.tenant,
                ai_agent=agent,
                conversation=conversation,
                message=message,
                trigger=AIAgentExecution.Trigger.INBOUND_MESSAGE,
                status=AIAgentExecution.Status.SUCCESS,
            )

    monkeypatch.setattr(tasks.services, "run_agent", fake_run_agent)
    kwargs = {
        "tenant_id": workspace.tenant.pk,
        "agent_id": agent.pk,
        "conversation_id": conversation.pk,
        "message_id": message.pk,
    }

    first = tasks.process_inbound_agent_message.run(**kwargs)
    second = tasks.process_inbound_agent_message.run(**kwargs)

    assert first["status"] == AIAgentExecution.Status.SUCCESS
    assert second["status"] == "duplicate"
    assert len(calls) == 1
    assert calls[0]["query"] == message.body
    assert calls[0]["trigger"] == AIAgentExecution.Trigger.INBOUND_MESSAGE


def test_workflow_nao_invoca_segunda_resposta_no_canal_auto(workspace):
    channel, _conversation, _message = _inbound_message(workspace)
    _create_channel_agent(workspace, channel, "Assistente sem duplicação")

    result = run_ai_action(
        tenant=workspace.tenant,
        actor=workspace.owner,
        config={},
        payload={
            "event_type": "message.received",
            "channel_id": channel.pk,
            "message_body": "Qual é o horário?",
        },
    )

    assert result is None


def test_auto_resposta_usa_contexto_e_envia_como_ai_sem_chamada_real(
    workspace, monkeypatch
):
    channel, conversation, message = _inbound_message(workspace)
    kb = create_knowledge_base(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="FAQ automática",
    )
    document = create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="Horário",
        source_type="text",
        content_text="O horário de atendimento é das oito às dezassete.",
    )
    process_document(tenant=workspace.tenant, document=document)
    agent = create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Assistente FAQ",
        channel=channel,
        knowledge_base_ids=[kb.pk],
        chat_provider=AIAgent.ChatProvider.OPENAI,
        chat_model="simulated-chat-model",
        chat_api_key="not-used-by-simulator",
    )
    sent = []
    monkeypatch.setattr(
        "apps.whatsapp.services.send_message",
        lambda **kwargs: sent.append(kwargs) or SimpleNamespace(),
    )

    result = tasks.process_inbound_agent_message.run(
        tenant_id=workspace.tenant.pk,
        agent_id=agent.pk,
        conversation_id=conversation.pk,
        message_id=message.pk,
    )

    assert result["status"] == AIAgentExecution.Status.SUCCESS
    assert len(sent) == 1
    assert sent[0]["conversation"] == conversation
    assert sent[0]["sender_type"] == Message.SenderType.AI
    assert "horário de atendimento" in sent[0]["body"].lower()
