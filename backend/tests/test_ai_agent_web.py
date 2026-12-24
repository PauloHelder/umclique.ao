"""Criação de agentes, configuração de provider e armazenamento seguro das chaves."""

import pytest
from django.urls import reverse
from rest_framework.authtoken.models import Token

from apps.knowledge.models import AIAgent, AIEmbeddingConfiguration
from apps.knowledge.services import (
    create_agent,
    create_knowledge_base,
    save_embedding_configuration,
)
from apps.tenants.context import tenant_context
from apps.whatsapp.models import Channel
from tests.factories import open_session

pytestmark = pytest.mark.django_db


def test_owner_cria_agente_openrouter_associado_a_canal_sem_expor_a_chave(
    client, workspace
):
    with tenant_context(workspace.tenant):
        channel = Channel.objects.create(
            tenant=workspace.tenant,
            name="Canal de testes IA",
            type=Channel.Type.WHATSAPP,
            is_active=True,
        )
    kb = create_knowledge_base(
        tenant=workspace.tenant, actor=workspace.owner, name="FAQ WhatsApp"
    )
    open_session(client, workspace.owner, workspace)

    page = client.get(reverse("knowledge:agent_create"))
    assert page.status_code == 200
    assert "OpenRouter" in page.content.decode()

    response = client.post(
        reverse("knowledge:agent_create"),
        {
            "name": "Assistente Atendimento",
            "description": "Atendimento baseado na FAQ.",
            "instructions": "Responde com base nos documentos autorizados.",
            "personality": "Claro e cordial.",
            "chat_provider": AIAgent.ChatProvider.OPENROUTER,
            "chat_model": "openai/gpt-test",
            "chat_base_url": "",
            "chat_api_key": "chave-privada-da-organizacao",
            "channel": str(channel.pk),
            "knowledge_bases": [str(kb.pk)],
            "temperature": "0.30",
            "max_tokens_per_day": "50000",
            "max_context_tokens": "8192",
            "input_cost_per_1k": "0.000000",
            "output_cost_per_1k": "0.000000",
            "is_active": "on",
        },
    )

    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        agent = AIAgent.objects.get(name="Assistente Atendimento")
    assert agent.chat_provider == AIAgent.ChatProvider.OPENROUTER
    assert agent.chat_model == "openai/gpt-test"
    assert agent.channel_id == channel.pk
    assert agent.chat_api_key == "chave-privada-da-organizacao"
    assert "chave-privada-da-organizacao" not in agent.chat_api_key_encrypted


def test_nao_cria_dois_agentes_activos_no_mesmo_canal(client, workspace):
    existing_kb = create_knowledge_base(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="FAQ agente existente",
    )
    with tenant_context(workspace.tenant):
        channel = Channel.objects.create(
            tenant=workspace.tenant,
            name="Canal único",
            type=Channel.Type.WHATSAPP,
            is_active=True,
        )
        create_agent(
            tenant=workspace.tenant,
            actor=workspace.owner,
            name="Agente já associado",
            channel=channel,
            knowledge_base_ids=[existing_kb.pk],
            chat_provider=AIAgent.ChatProvider.LEGACY,
            is_active=True,
        )
    open_session(client, workspace.owner, workspace)

    response = client.post(
        reverse("knowledge:agent_create"),
        {
            "name": "Segundo agente",
            "chat_provider": AIAgent.ChatProvider.OPENAI,
            "chat_model": "gpt-test",
            "chat_api_key": "chave-valida",
            "channel": str(channel.pk),
            "temperature": "0.30",
            "max_tokens_per_day": "50000",
            "max_context_tokens": "8192",
            "input_cost_per_1k": "0",
            "output_cost_per_1k": "0",
            "is_active": "on",
        },
    )

    assert response.status_code == 200
    assert "Já existe um agente activo" in response.content.decode()


def test_embedding_key_is_encrypted_and_scoped_to_organization(workspace, other_workspace):
    config = save_embedding_configuration(
        tenant=workspace.tenant,
        actor=workspace.owner,
        provider=AIEmbeddingConfiguration.Provider.GEMINI,
        model="gemini-embedding-test",
        api_key="embedding-key-private",
    )

    config.refresh_from_db()
    assert config.api_key == "embedding-key-private"
    assert "embedding-key-private" not in config.api_key_encrypted
    with tenant_context(other_workspace.tenant):
        assert not AIEmbeddingConfiguration.objects.filter(
            tenant=other_workspace.tenant
        ).exists()

    updated = save_embedding_configuration(
        tenant=workspace.tenant,
        actor=workspace.owner,
        provider=AIEmbeddingConfiguration.Provider.GEMINI,
        model="gemini-embedding-next",
        api_key="",
    )
    assert updated.api_key == "embedding-key-private"
    assert updated.model == "gemini-embedding-next"


def test_owner_configures_embedding_provider_na_interface(client, workspace):
    open_session(client, workspace.owner, workspace)

    page = client.get(reverse("knowledge:embedding_config"))
    assert page.status_code == 200
    assert "Provider de embeddings" in page.content.decode()

    response = client.post(
        reverse("knowledge:embedding_config"),
        {
            "provider": AIEmbeddingConfiguration.Provider.GEMINI,
            "model": "gemini-embedding-test",
            "base_url": "",
            "api_key": "chave-embedding-organizacao",
        },
    )

    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        config = AIEmbeddingConfiguration.objects.get(tenant=workspace.tenant)
    assert config.provider == AIEmbeddingConfiguration.Provider.GEMINI
    assert config.api_key == "chave-embedding-organizacao"


def test_agent_api_accepts_provider_and_never_returns_api_key(api_client, workspace):
    with tenant_context(workspace.tenant):
        channel = Channel.objects.create(
            tenant=workspace.tenant,
            name="Canal API IA",
            type=Channel.Type.WHATSAPP,
            is_active=True,
        )
    kb = create_knowledge_base(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="FAQ API IA",
    )
    token, _ = Token.objects.get_or_create(user=workspace.owner)

    response = api_client.post(
        "/api/v1/ai-agents/",
        {
            "name": "Agente API",
            "chat_provider": "gemini",
            "chat_model": "gemini-test",
            "chat_api_key": "api-secret-tenant",
            "channel_id": channel.pk,
            "knowledge_base_ids": [kb.pk],
        },
        format="json",
        HTTP_AUTHORIZATION=f"Token {token.key}",
        HTTP_X_ORGANIZATION_ID=str(workspace.public_id),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["chat_provider"] == "gemini"
    assert body["chat_model"] == "gemini-test"
    assert body["channel_id"] == channel.pk
    assert "api-secret-tenant" not in response.content.decode()
    with tenant_context(workspace.tenant):
        agent = AIAgent.objects.get(public_id=body["public_id"])
    assert agent.chat_api_key == "api-secret-tenant"
