"""Servicos do modulo Knowledge Base & AI (PRD Modulo 08 / Sprint 09).

Inclui gestao de KB/documentos, extracao/segmentacao/embeddings (deterministico
para ambiente de teste), recuperacao RAG com filtro obrigatorio por tenant+KB,
execucao de agente com registo de custo/execucao e handoff humano.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch

from .models import (
    AIAgent,
    AIAgentExecution,
    AIModelConfiguration,
    DocumentChunk,
    KnowledgeBase,
    KnowledgeDocument,
)

logger = logging.getLogger(__name__)
_UNSET = object()
EMBED_DIM = 64


class AIProviderUnavailableError(ValidationError):
    pass


def _assert_tenant(tenant, obj, label="O registo") -> None:
    if obj is None or getattr(obj, "tenant_id", None) != tenant.pk:
        raise TenantMismatch(f"{label} nao pertence a esta organizacao.")


def _resolve_membership(tenant, actor, membership=None):
    if membership is not None:
        if membership.tenant_id != tenant.pk or (actor and membership.user_id != actor.pk):
            raise PermissionDenied("A permissao indicada nao e valida para este utilizador/organizacao.")
        return membership
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None
    return Membership.objects.unscoped().filter(
        organization__tenant_id=tenant.pk, user=actor, status=Membership.Status.ACTIVE
    ).select_related("role", "organization", "tenant").first()


def _require_permission(tenant, actor, membership, key: str):
    resolved = _resolve_membership(tenant, actor, membership)
    if not has_permission(actor, key, resolved):
        raise PermissionDenied("Nao tens permissao para esta accao.")
    return resolved


def _clean_name(value, label, *, max_length=120, required=True):
    text = str(value or "").strip()
    if required and not text:
        raise ValidationError(f"{label} e obrigatorio.")
    if len(text) > max_length:
        raise ValidationError(f"{label} excede {max_length} caracteres.")
    return text


# --- Knowledge base/document CRUD -------------------------------------------

def create_knowledge_base(*, tenant, actor, membership=None, name: str, description: str = "", is_active=True) -> KnowledgeBase:
    resolved = _require_permission(tenant, actor, membership, "knowledge.manage")
    with tenant_context(tenant, resolved):
        return KnowledgeBase.objects.create(tenant=tenant, name=_clean_name(name, "O nome"), description=str(description or "").strip(), is_active=bool(is_active))


def update_knowledge_base(*, tenant, knowledge_base: KnowledgeBase, actor, membership=None, name=_UNSET, description=_UNSET, is_active=_UNSET) -> KnowledgeBase:
    _assert_tenant(tenant, knowledge_base, "A base de conhecimento")
    resolved = _require_permission(tenant, actor, membership, "knowledge.manage")
    with tenant_context(tenant, resolved):
        kb = KnowledgeBase.objects.get(pk=knowledge_base.pk)
        if name is not _UNSET:
            kb.name = _clean_name(name, "O nome")
        if description is not _UNSET:
            kb.description = str(description or "").strip()
        if is_active is not _UNSET:
            kb.is_active = bool(is_active)
        kb.save()
        return kb


def create_document(*, tenant, actor, membership=None, knowledge_base: KnowledgeBase, title: str, source_type: str = "text", content_text: str = "", source_url: str = "", file_url: str = "") -> KnowledgeDocument:
    _assert_tenant(tenant, knowledge_base, "A base de conhecimento")
    resolved = _require_permission(tenant, actor, membership, "knowledge.manage")
    source_type = str(source_type or "text").strip().lower()
    if source_type not in KnowledgeDocument.SourceType.values:
        raise ValidationError("Tipo de origem invalido.")
    title = _clean_name(title, "O titulo", max_length=200)
    content_text = str(content_text or "")
    if source_type in (KnowledgeDocument.SourceType.TEXT, KnowledgeDocument.SourceType.TXT) and not content_text.strip():
        raise ValidationError("O conteudo de texto e obrigatorio.")
    with tenant_context(tenant, resolved):
        doc = KnowledgeDocument.objects.create(
            tenant=tenant,
            knowledge_base=knowledge_base,
            source_type=source_type,
            title=title,
            content_text=content_text,
            source_url=str(source_url or "").strip(),
            file_url=str(file_url or "").strip(),
            size_bytes=len(content_text.encode("utf-8")),
            processing_status=KnowledgeDocument.ProcessingStatus.UPLOADED,
            created_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
    return doc


# --- Extraction / chunking / embeddings -------------------------------------

def _extract_text(document: KnowledgeDocument) -> str:
    if document.source_type in (KnowledgeDocument.SourceType.TEXT, KnowledgeDocument.SourceType.TXT):
        return (document.content_text or "").strip()
    if document.source_type == KnowledgeDocument.SourceType.URL:
        # Sem fetch externo automatico no MVP; usa content_text se fornecido.
        return (document.content_text or "").strip()
    # PDF/DOCX: sem dependencias no ambiente; aceita texto pre-extraido.
    text = (document.content_text or "").strip()
    if not text:
        raise ValidationError("Extracao automatica indisponivel para este formato neste ambiente. Fornece o texto extraido.")
    return text


def chunk_text(text: str, *, max_chars: int = 800, overlap: int = 120) -> list[str]:
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if not clean:
        return []
    chunks = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + max_chars)
        chunk = clean[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(clean):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _token_estimate(text: str) -> int:
    return max(1, len((text or "").split()))


def embed_text(text: str, *, dim: int = EMBED_DIM) -> list[float]:
    # Embedding deterministico local (hashing) para testes/offline.
    vector = [0.0] * dim
    tokens = re.findall(r"\w+", (text or "").lower(), flags=re.UNICODE)
    if not tokens:
        return vector
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:2], "big") % dim
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vector[idx] += sign
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [round(v / norm, 8) for v in vector]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def process_document(*, tenant, document: KnowledgeDocument) -> KnowledgeDocument:
    _assert_tenant(tenant, document, "O documento")
    with tenant_context(tenant):
        doc = KnowledgeDocument.objects.select_related("knowledge_base").get(pk=document.pk)
        try:
            doc.processing_status = KnowledgeDocument.ProcessingStatus.EXTRACTING
            doc.error_message = ""
            doc.save(update_fields=["processing_status", "error_message", "updated_at"])
            text = _extract_text(doc)
            doc.processing_status = KnowledgeDocument.ProcessingStatus.CHUNKING
            doc.content_text = text
            doc.size_bytes = len(text.encode("utf-8"))
            doc.save(update_fields=["processing_status", "content_text", "size_bytes", "updated_at"])
            chunks = chunk_text(text)
            doc.processing_status = KnowledgeDocument.ProcessingStatus.EMBEDDING
            doc.save(update_fields=["processing_status", "updated_at"])
            DocumentChunk.objects.filter(knowledge_document=doc).delete()
            rows = []
            for index, content in enumerate(chunks):
                rows.append(DocumentChunk(tenant=tenant, knowledge_document=doc, chunk_index=index, content=content, token_count=_token_estimate(content), embedding=embed_text(content)))
            if rows:
                DocumentChunk.objects.bulk_create(rows, batch_size=200)
            doc.chunk_count = len(rows)
            doc.processing_status = KnowledgeDocument.ProcessingStatus.READY
            doc.processed_at = timezone.now()
            doc.save(update_fields=["chunk_count", "processing_status", "processed_at", "updated_at"])
        except Exception as exc:
            logger.exception("Falha ao processar documento %s", doc.pk)
            doc.processing_status = KnowledgeDocument.ProcessingStatus.FAILED
            doc.error_message = str(exc)[:1000]
            doc.save(update_fields=["processing_status", "error_message", "updated_at"])
        return doc


# --- RAG / Agent execution --------------------------------------------------

def _resolve_model_configuration(model_configuration=None) -> AIModelConfiguration | None:
    if model_configuration is not None:
        return model_configuration
    return AIModelConfiguration.objects.filter(is_active=True).order_by("id").first()


def get_default_model_configuration() -> AIModelConfiguration:
    config = _resolve_model_configuration()
    if config is None:
        config = AIModelConfiguration.objects.create(provider=AIModelConfiguration.Provider.OPENAI, model="gpt-4o-mini", is_active=True)
    return config


def _allowed_kb_ids(agent: AIAgent) -> list[int]:
    return list(agent.knowledge_bases.filter(is_active=True).values_list("id", flat=True))


def retrieve_chunks(*, tenant, agent: AIAgent, query: str, limit: int = 4) -> list[dict]:
    "Recupera chunks relevantes SEMPRE filtrando por tenant e KBs autorizadas."
    kb_ids = _allowed_kb_ids(agent)
    if not kb_ids:
        return []
    query_vector = embed_text(query)
    qs = DocumentChunk.objects.filter(
        tenant=tenant,
        knowledge_document__knowledge_base_id__in=kb_ids,
        knowledge_document__knowledge_base__is_active=True,
        knowledge_document__processing_status=KnowledgeDocument.ProcessingStatus.READY,
    ).select_related("knowledge_document", "knowledge_document__knowledge_base")
    scored = []
    for chunk in qs:
        score = cosine_similarity(query_vector, chunk.embedding or [])
        if score > 0:
            scored.append({
                "score": score,
                "chunk_id": chunk.pk,
                "document_id": chunk.knowledge_document_id,
                "knowledge_base_id": chunk.knowledge_document.knowledge_base_id,
                "title": chunk.knowledge_document.title,
                "content": chunk.content,
            })
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[:limit]


def _estimate_cost(model_config: AIModelConfiguration | None, prompt_tokens: int, completion_tokens: int) -> Decimal:
    if model_config is None:
        return Decimal(0)
    input_cost = (Decimal(prompt_tokens) / Decimal(1000)) * Decimal(model_config.input_cost_per_1k)
    output_cost = (Decimal(completion_tokens) / Decimal(1000)) * Decimal(model_config.output_cost_per_1k)
    return (input_cost + output_cost).quantize(Decimal("0.000001"))


def _generate_reply(*, agent: AIAgent, query: str, context_chunks: list[dict]) -> dict:
    # Provider simulado/local: resposta deterministica baseada no contexto recuperado.
    if not context_chunks:
        return {"text": "", "handoff": True, "reason": "Sem contexto relevante na base de conhecimento."}
    top = context_chunks[0]
    if top["score"] < 0.05:
        return {"text": "", "handoff": True, "reason": "Confianca insuficiente no contexto recuperado."}
    context = " ".join(item["content"] for item in context_chunks[:2])
    answer = context[:700].strip()
    prefix = (agent.personality or "").strip()
    if prefix:
        answer = f"{prefix[:120]} {answer}"[:900]
    return {"text": answer, "handoff": False, "reason": ""}


def run_agent(*, tenant, agent: AIAgent, actor=None, query: str, conversation=None, message=None, trigger: str = AIAgentExecution.Trigger.MANUAL) -> AIAgentExecution:
    _assert_tenant(tenant, agent, "O agente")
    if conversation is not None:
        _assert_tenant(tenant, conversation, "A conversa")
    if message is not None:
        _assert_tenant(tenant, message, "A mensagem")
    if not agent.is_active:
        raise ValidationError("O agente de IA esta desativado.")
    model_config = agent.model_configuration
    with tenant_context(tenant):
        execution = AIAgentExecution.objects.create(
            tenant=tenant,
            ai_agent=agent,
            conversation=conversation,
            message=message,
            trigger=trigger,
            status=AIAgentExecution.Status.RUNNING,
        )
        started = timezone.now()
        try:
            chunks = retrieve_chunks(tenant=tenant, agent=agent, query=query)
            result = _generate_reply(agent=agent, query=query, context_chunks=chunks)
            prompt_tokens = _token_estimate(query) + sum(_token_estimate(c["content"]) for c in chunks)
            completion_tokens = _token_estimate(result.get("text") or result.get("reason") or "")
            execution.prompt_tokens = prompt_tokens
            execution.completion_tokens = completion_tokens
            execution.cost = _estimate_cost(model_config, prompt_tokens, completion_tokens)
            execution.latency_ms = max(1, int((timezone.now() - started).total_seconds() * 1000))
            if result.get("handoff"):
                execution.status = AIAgentExecution.Status.HANDOFF
                execution.result_summary = result.get("reason") or "Encaminhado para humano."
                if conversation is not None:
                    conversation.status = "pending"
                    conversation.save(update_fields=["status", "updated_at"])
            else:
                execution.status = AIAgentExecution.Status.SUCCESS
                execution.result_summary = (result.get("text") or "")[:1000]
            execution.save()
            return execution
        except Exception as exc:
            execution.status = AIAgentExecution.Status.FAILED
            execution.error_message = str(exc)[:1000]
            execution.latency_ms = max(1, int((timezone.now() - started).total_seconds() * 1000))
            execution.save()
            raise


def create_agent(*, tenant, actor, membership=None, name: str, instructions: str = "", description: str = "", personality: str = "", model_configuration=None, knowledge_base_ids=None, channel=None, is_active=True, temperature=Decimal("0.30"), max_tokens_per_day=50000) -> AIAgent:
    resolved = _require_permission(tenant, actor, membership, "ai_agents.manage")
    with tenant_context(tenant, resolved):
        model_config = _resolve_model_configuration(model_configuration) or get_default_model_configuration()
        agent = AIAgent.objects.create(
            tenant=tenant,
            name=_clean_name(name, "O nome", max_length=80),
            instructions=str(instructions or "").strip(),
            description=str(description or "").strip(),
            personality=str(personality or "").strip(),
            model_configuration=model_config,
            channel=channel,
            is_active=bool(is_active),
            temperature=temperature,
            max_tokens_per_day=max_tokens_per_day,
        )
        if knowledge_base_ids:
            kbs = list(KnowledgeBase.objects.filter(id__in=knowledge_base_ids))
            for kb in kbs:
                _assert_tenant(tenant, kb, "A base de conhecimento")
            agent.knowledge_bases.set(kbs)
        return agent


def update_agent(*, tenant, agent: AIAgent, actor, membership=None, **fields) -> AIAgent:
    _assert_tenant(tenant, agent, "O agente")
    resolved = _require_permission(tenant, actor, membership, "ai_agents.manage")
    with tenant_context(tenant, resolved):
        obj = AIAgent.objects.get(pk=agent.pk)
        for key in ["name", "instructions", "description", "personality"]:
            if key in fields and fields[key] is not _UNSET:
                setattr(obj, key, _clean_name(fields[key], "O campo", max_length=200, required=False) if key != "name" else _clean_name(fields[key], "O nome", max_length=80))
        if "is_active" in fields and fields["is_active"] is not _UNSET:
            obj.is_active = bool(fields["is_active"])
        if "model_configuration" in fields and fields["model_configuration"] is not _UNSET:
            obj.model_configuration = fields["model_configuration"] or obj.model_configuration
        if "channel" in fields and fields["channel"] is not _UNSET:
            obj.channel = fields["channel"]
        obj.save()
        if "knowledge_base_ids" in fields and fields["knowledge_base_ids"] is not _UNSET:
            kbs = list(KnowledgeBase.objects.filter(id__in=fields["knowledge_base_ids"] or []))
            for kb in kbs:
                _assert_tenant(tenant, kb, "A base de conhecimento")
            obj.knowledge_bases.set(kbs)
        return obj
