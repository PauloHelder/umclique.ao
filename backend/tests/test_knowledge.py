"""Sprint 09 - Knowledge Base & AI: KB/documentos, processamento, RAG, agente, handoff, custos, isolamento."""

import pytest
from django.core.exceptions import ValidationError
from rest_framework.authtoken.models import Token

from apps.knowledge import services
from apps.knowledge.models import (
    AIAgentExecution,
    DocumentChunk,
    KnowledgeDocument,
)
from apps.tenants.context import tenant_context

pytestmark = pytest.mark.django_db


def api_auth(user, workspace):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_AUTHORIZATION": f"Token {token.key}", "HTTP_X_ORGANIZATION_ID": str(workspace.public_id)}


def test_document_processing_chunks_and_embeddings(workspace):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="FAQ", description="Perguntas frequentes")
    doc = services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="Horarios",
        source_type="text",
        content_text="A clinica abre de segunda a sexta das 08:00 as 17:00. Aos sabados abre das 08:00 as 12:00. Encerramos aos domingos.",
    )
    result = services.process_document(tenant=workspace.tenant, document=doc)
    with tenant_context(workspace.tenant):
        result.refresh_from_db()
        assert result.processing_status == KnowledgeDocument.ProcessingStatus.READY
        assert result.chunk_count >= 1
        chunks = list(DocumentChunk.objects.filter(knowledge_document=result))
        assert chunks
        assert all(isinstance(c.embedding, list) and len(c.embedding) > 0 for c in chunks)
        assert all(c.content.strip() for c in chunks)


def test_agent_answers_from_authorized_content_and_records_execution(workspace):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="FAQ")
    doc = services.create_document(tenant=workspace.tenant, actor=workspace.owner, knowledge_base=kb, title="Precos", source_type="text", content_text="A consulta geral custa 5000 Kz. A consulta de especialidade custa 15000 Kz.")
    services.process_document(tenant=workspace.tenant, document=doc)
    agent = services.create_agent(tenant=workspace.tenant, actor=workspace.owner, name="Assistente", instructions="Responde com base na base.", knowledge_base_ids=[kb.pk])

    execution = services.run_agent(tenant=workspace.tenant, agent=agent, actor=workspace.owner, query="Quanto custa a consulta geral?")

    assert execution.status == AIAgentExecution.Status.SUCCESS
    assert "5000" in execution.result_summary
    assert execution.prompt_tokens > 0
    assert execution.completion_tokens > 0
    with tenant_context(workspace.tenant):
        assert AIAgentExecution.objects.filter(ai_agent=agent).count() == 1


def test_agent_handoff_when_no_relevant_context(workspace):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="FAQ")
    agent = services.create_agent(tenant=workspace.tenant, actor=workspace.owner, name="Assistente", knowledge_base_ids=[kb.pk])

    execution = services.run_agent(tenant=workspace.tenant, agent=agent, actor=workspace.owner, query="Qual e o horario?")

    assert execution.status == AIAgentExecution.Status.HANDOFF
    assert execution.result_summary


def test_agent_inactive_is_blocked(workspace):
    agent = services.create_agent(tenant=workspace.tenant, actor=workspace.owner, name="Assistente", knowledge_base_ids=[], is_active=False)
    with pytest.raises(ValidationError):
        services.run_agent(tenant=workspace.tenant, agent=agent, actor=workspace.owner, query="Ola")


def test_rag_does_not_use_other_tenant_data(workspace, other_workspace):
    kb_a = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="FAQ A")
    doc_a = services.create_document(tenant=workspace.tenant, actor=workspace.owner, knowledge_base=kb_a, title="Segredo A", source_type="text", content_text="O codigo secreto da empresa A e ALFA123.")
    services.process_document(tenant=workspace.tenant, document=doc_a)

    kb_b = services.create_knowledge_base(tenant=other_workspace.tenant, actor=other_workspace.owner, name="FAQ B")
    doc_b = services.create_document(tenant=other_workspace.tenant, actor=other_workspace.owner, knowledge_base=kb_b, title="Segredo B", source_type="text", content_text="O codigo secreto da empresa B e BETA999.")
    services.process_document(tenant=other_workspace.tenant, document=doc_b)

    agent_b = services.create_agent(tenant=other_workspace.tenant, actor=other_workspace.owner, name="Agente B", knowledge_base_ids=[kb_b.pk])
    execution = services.run_agent(tenant=other_workspace.tenant, agent=agent_b, actor=other_workspace.owner, query="Qual e o codigo secreto da empresa A ALFA123?")

    # nao deve responder com conteudo do tenant A
    assert "ALFA123" not in (execution.result_summary or "")
    with tenant_context(workspace.tenant):
        assert DocumentChunk.objects.count() == 1
    with tenant_context(other_workspace.tenant):
        assert DocumentChunk.objects.count() == 1


def test_api_knowledge_agent_run_and_costs(workspace, client):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="FAQ")
    doc = services.create_document(tenant=workspace.tenant, actor=workspace.owner, knowledge_base=kb, title="Horario", source_type="text", content_text="Abrimos de segunda a sexta das 08:00 as 17:00.")
    services.process_document(tenant=workspace.tenant, document=doc)
    agent = services.create_agent(tenant=workspace.tenant, actor=workspace.owner, name="Assistente", knowledge_base_ids=[kb.pk])

    headers = api_auth(workspace.owner, workspace)
    resp = client.post(f"/api/v1/ai-agents/{agent.public_id}/run/", data={"query": "Qual e o horario?"}, content_type="application/json", **headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in ("success", "handoff")
    assert "execution_id" in body

    costs = client.get("/api/v1/ai-executions/", **headers)
    assert costs.status_code == 200
    assert costs.json()["count"] >= 1
