"""Sprint 09 - Knowledge Base & AI: KB/documentos, processamento, RAG, agente, handoff, custos, isolamento."""

import io
import json
import zipfile

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.authtoken.models import Token

from apps.knowledge import services
from apps.knowledge.models import (
    AIAgentExecution,
    AIModelConfiguration,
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


def test_txt_upload_is_validated_and_extracted(workspace):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="Uploads")
    uploaded = SimpleUploadedFile("horarios.txt", "Abre das oito às cinco.".encode(), content_type="text/plain")
    document = services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="Horários",
        source_type="txt",
        uploaded_file=uploaded,
    )
    processed = services.process_document(tenant=workspace.tenant, document=document)

    assert processed.processing_status == KnowledgeDocument.ProcessingStatus.READY
    assert "oito" in processed.content_text
    assert processed.original_filename == "horarios.txt"


def test_docx_upload_extraction_and_bad_file_rejection(workspace):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="DOCX")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Conteúdo DOCX autorizado</w:t></w:r></w:p></w:body></w:document>',
        )
    uploaded = SimpleUploadedFile("faq.docx", buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    document = services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="FAQ",
        source_type="docx",
        uploaded_file=uploaded,
    )
    processed = services.process_document(tenant=workspace.tenant, document=document)
    assert processed.processing_status == KnowledgeDocument.ProcessingStatus.READY
    assert "Conteúdo DOCX autorizado" in processed.content_text

    bad_file = SimpleUploadedFile("bad.pdf", b"not a pdf", content_type="application/pdf")
    with pytest.raises(ValidationError):
        services.create_document(
            tenant=workspace.tenant,
            actor=workspace.owner,
            knowledge_base=kb,
            title="Ficheiro falso",
            source_type="pdf",
            uploaded_file=bad_file,
        )


@override_settings(KNOWLEDGE_MAX_UPLOAD_BYTES=16)
def test_document_upload_rejects_oversized_file(workspace):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="Size limit")
    uploaded = SimpleUploadedFile("large.txt", b"x" * 17, content_type="text/plain")
    with pytest.raises(ValidationError, match="deve ter entre"):
        services.create_document(
            tenant=workspace.tenant,
            actor=workspace.owner,
            knowledge_base=kb,
            title="Grande",
            source_type="txt",
            uploaded_file=uploaded,
        )


def test_document_upload_api_accepts_multipart(workspace, client):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="API upload")
    headers = api_auth(workspace.owner, workspace)
    response = client.post(
        f"/api/v1/knowledge-bases/{kb.pk}/documents/",
        data={
            "title": "FAQ TXT",
            "source_type": "txt",
            "file": SimpleUploadedFile("faq.txt", b"Conteudo carregado pela API", content_type="text/plain"),
        },
        **headers,
    )
    assert response.status_code == 201
    assert response.json()["title"] == "FAQ TXT"


def test_openai_compatible_provider_is_called_with_authorized_context(workspace, monkeypatch):
    kb = services.create_knowledge_base(tenant=workspace.tenant, actor=workspace.owner, name="Provider")
    doc = services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="Preco",
        source_type="text",
        content_text="A consulta custa 7500 Kz.",
    )
    services.process_document(tenant=workspace.tenant, document=doc)
    model_config = AIModelConfiguration.objects.create(
        provider=AIModelConfiguration.Provider.OPENAI_COMPATIBLE,
        model="test-model",
        base_url="https://llm.example.test/v1",
        is_active=True,
    )
    model_config.api_key = "test-secret"
    model_config.save()
    agent = services.create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Provider agent",
        knowledge_base_ids=[kb.pk],
        model_configuration=model_config,
    )
    monkeypatch.setattr(
        services,
        "retrieve_chunks",
        lambda **kwargs: [
            {
                "score": 1.0,
                "chunk_id": 1,
                "document_id": doc.pk,
                "knowledge_base_id": kb.pk,
                "title": "Preco",
                "content": "A consulta custa 7500 Kz.",
            }
        ],
    )

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "choices": [{"message": {"content": "A consulta custa 7500 Kz."}}],
                "usage": {"prompt_tokens": 25, "completion_tokens": 8},
            }).encode()

    def fake_urlopen(request, timeout):
        assert request.full_url == "https://llm.example.test/v1/chat/completions"
        assert request.get_header("Authorization") == "Bearer test-secret"
        return FakeResponse()

    monkeypatch.setattr("apps.knowledge.providers.urllib.request.urlopen", fake_urlopen)
    with override_settings(AI_PROVIDER_SIMULATE=False):
        execution = services.run_agent(
            tenant=workspace.tenant,
            agent=agent,
            actor=workspace.owner,
            query="Quanto custa?",
        )

    assert execution.status == AIAgentExecution.Status.SUCCESS
    assert execution.result_summary == "A consulta custa 7500 Kz."
    assert execution.prompt_tokens == 25
    assert execution.completion_tokens == 8


def test_real_embedding_provider_returns_vector(workspace, monkeypatch):
    from apps.knowledge.providers import generate_embedding

    configuration = AIModelConfiguration.objects.create(
        provider=AIModelConfiguration.Provider.OPENAI_COMPATIBLE,
        model="chat-model",
        embedding_model="embedding-model",
        base_url="https://llm.example.test/v1",
        is_active=True,
    )
    configuration.api_key = "embedding-secret"
    configuration.save()

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"data": [{"embedding": [0.25, -0.5, 0.75]}]}).encode()

    def fake_urlopen(request, timeout):
        assert request.full_url == "https://llm.example.test/v1/embeddings"
        assert request.get_header("Authorization") == "Bearer embedding-secret"
        return FakeResponse()

    monkeypatch.setattr("apps.knowledge.providers.urllib.request.urlopen", fake_urlopen)
    with override_settings(AI_PROVIDER_SIMULATE=False):
        vector = generate_embedding(model_configuration=configuration, text="autorizado")
    assert vector == [0.25, -0.5, 0.75]


# --- Comando de reindexacao (embeddings por organizacao) --------------------


def test_comando_reindex_knowledge_reprocessa_so_o_tenant_indicado(
    workspace, other_workspace
):
    from django.core.management import call_command

    kb = services.create_knowledge_base(
        tenant=workspace.tenant, actor=workspace.owner, name="FAQ reindex"
    )
    document = services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="Horario",
        source_type="text",
        content_text="Abrimos de segunda a sexta das 08:00 as 17:00.",
    )
    other_kb = services.create_knowledge_base(
        tenant=other_workspace.tenant, actor=other_workspace.owner, name="FAQ B"
    )
    other_document = services.create_document(
        tenant=other_workspace.tenant,
        actor=other_workspace.owner,
        knowledge_base=other_kb,
        title="Outro tenant",
        source_type="text",
        content_text="Conteudo que nao deve ser tocado.",
    )

    out = io.StringIO()
    call_command(
        "reindex_knowledge", "--tenant", str(workspace.tenant.pk), stdout=out
    )

    assert "[ok] Horario" in out.getvalue()
    assert "Reindexacao concluida" in out.getvalue()
    with tenant_context(workspace.tenant):
        document.refresh_from_db()
        assert document.processing_status == KnowledgeDocument.ProcessingStatus.READY
        assert document.chunk_count >= 1
    with tenant_context(other_workspace.tenant):
        other_document.refresh_from_db()
        assert other_document.processing_status != KnowledgeDocument.ProcessingStatus.READY


def test_comando_reindex_falha_com_erro_claro_sem_provider_de_embeddings(workspace):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    kb = services.create_knowledge_base(
        tenant=workspace.tenant, actor=workspace.owner, name="FAQ erro"
    )
    document = services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="Preco",
        source_type="text",
        content_text="A consulta geral custa 5000 Kz.",
    )

    # Producao real (sem simulacao) e sem provider configurado: falha com aviso claro.
    with override_settings(AI_PROVIDER_SIMULATE=False), pytest.raises(CommandError):
        call_command(
            "reindex_knowledge", stdout=io.StringIO(), stderr=io.StringIO()
        )

    with tenant_context(workspace.tenant):
        document.refresh_from_db()
        assert document.processing_status == KnowledgeDocument.ProcessingStatus.FAILED
        assert "provider de embeddings" in document.error_message
