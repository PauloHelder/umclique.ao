"""Servicos do modulo Knowledge Base & AI (PRD Modulo 08 / Sprint 09).

Inclui gestao de KB/documentos, extracao/segmentacao/embeddings (deterministico
para ambiente de teste), recuperacao RAG com filtro obrigatorio por tenant+KB,
execucao de agente com registo de custo/execucao e handoff humano.
"""

from __future__ import annotations

import hashlib
import io
import logging
import math
import re
import uuid
import zipfile
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db import transaction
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


def delete_knowledge_base(*, tenant, knowledge_base: KnowledgeBase, actor, membership=None) -> None:
    _assert_tenant(tenant, knowledge_base, "A base de conhecimento")
    resolved = _require_permission(tenant, actor, membership, "knowledge.manage")
    with tenant_context(tenant, resolved), transaction.atomic():
        kb = KnowledgeBase.objects.select_for_update().get(pk=knowledge_base.pk)
        documents = list(KnowledgeDocument.objects.filter(knowledge_base=kb))
        for document in documents:
            _delete_document_file_after_commit(document)
        kb.delete()


def _delete_document_file_after_commit(document):
    if not document.uploaded_file:
        return
    storage = document.uploaded_file.storage
    name = document.uploaded_file.name
    transaction.on_commit(lambda: storage.delete(name))


def delete_document(*, tenant, document: KnowledgeDocument, actor, membership=None) -> None:
    _assert_tenant(tenant, document, "O documento")
    resolved = _require_permission(tenant, actor, membership, "knowledge.manage")
    with tenant_context(tenant, resolved), transaction.atomic():
        current = KnowledgeDocument.objects.select_for_update().get(pk=document.pk)
        _delete_document_file_after_commit(current)
        current.delete()


def create_document(*, tenant, actor, membership=None, knowledge_base: KnowledgeBase, title: str, source_type: str = "text", content_text: str = "", source_url: str = "", file_url: str = "", uploaded_file=None) -> KnowledgeDocument:
    _assert_tenant(tenant, knowledge_base, "A base de conhecimento")
    resolved = _require_permission(tenant, actor, membership, "knowledge.manage")
    source_type = str(source_type or "text").strip().lower()
    if source_type not in KnowledgeDocument.SourceType.values:
        raise ValidationError("Tipo de origem invalido.")
    title = _clean_name(title, "O titulo", max_length=200)
    content_text = str(content_text or "")
    if source_type == KnowledgeDocument.SourceType.TEXT and not content_text.strip():
        raise ValidationError("O conteudo de texto e obrigatorio.")
    if source_type == KnowledgeDocument.SourceType.URL:
        source_url = str(source_url or "").strip()
        if not source_url:
            raise ValidationError("A URL de origem e obrigatoria.")
        try:
            URLValidator(schemes=["http", "https"])(source_url)
        except ValidationError as exc:
            raise ValidationError("A URL de origem tem de ser HTTP ou HTTPS valida.") from exc
    if source_type in {
        KnowledgeDocument.SourceType.PDF,
        KnowledgeDocument.SourceType.DOCX,
        KnowledgeDocument.SourceType.TXT,
    } and not content_text.strip() and uploaded_file is None:
        raise ValidationError("Carrega um ficheiro ou fornece texto extraido.")
    original_filename = ""
    size_bytes = len(content_text.encode("utf-8"))
    if uploaded_file is not None:
        extension = Path(getattr(uploaded_file, "name", "")).suffix.lower()
        expected_extensions = {
            KnowledgeDocument.SourceType.PDF: {".pdf"},
            KnowledgeDocument.SourceType.DOCX: {".docx"},
            KnowledgeDocument.SourceType.TXT: {".txt"},
        }
        if extension not in expected_extensions.get(source_type, set()):
            raise ValidationError("A extensao do ficheiro nao corresponde ao tipo seleccionado.")
        max_bytes = getattr(settings, "KNOWLEDGE_MAX_UPLOAD_BYTES", 10 * 1024 * 1024)
        size_bytes = int(getattr(uploaded_file, "size", 0) or 0)
        if size_bytes <= 0 or size_bytes > max_bytes:
            raise ValidationError(f"O ficheiro deve ter entre 1 byte e {max_bytes} bytes.")
        head = uploaded_file.read(8)
        uploaded_file.seek(0)
        if extension == ".pdf" and not head.startswith(b"%PDF-"):
            raise ValidationError("O ficheiro nao tem assinatura PDF valida.")
        if extension in {".docx", ".txt"} and (extension == ".docx" and not head.startswith(b"PK")):
            raise ValidationError("O ficheiro DOCX nao tem assinatura ZIP valida.")
        if extension == ".txt":
            try:
                uploaded_file.read().decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValidationError("O ficheiro TXT tem de estar codificado em UTF-8.") from exc
            finally:
                uploaded_file.seek(0)
        original_filename = Path(str(uploaded_file.name)).name[:255]
    with tenant_context(tenant, resolved):
        doc = KnowledgeDocument.objects.create(
            tenant=tenant,
            knowledge_base=knowledge_base,
            source_type=source_type,
            title=title,
            content_text=content_text,
            source_url=str(source_url or "").strip(),
            file_url=str(file_url or "").strip(),
            uploaded_file=uploaded_file,
            original_filename=original_filename,
            size_bytes=size_bytes,
            processing_status=KnowledgeDocument.ProcessingStatus.UPLOADED,
            created_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
    return doc


# --- Extraction / chunking / embeddings -------------------------------------

def _extract_text(document: KnowledgeDocument) -> str:
    if document.uploaded_file:
        extension = Path(document.original_filename or document.uploaded_file.name).suffix.lower()
        max_bytes = getattr(settings, "KNOWLEDGE_MAX_UPLOAD_BYTES", 10 * 1024 * 1024)
        with document.uploaded_file.open("rb") as uploaded:
            content = uploaded.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise ValidationError("O ficheiro excede o limite de tamanho.")
        if extension == ".txt":
            try:
                return content.decode("utf-8-sig").strip()
            except UnicodeDecodeError as exc:
                raise ValidationError("O ficheiro TXT tem de estar codificado em UTF-8.") from exc
        if extension == ".docx":
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as archive:
                    if len(archive.infolist()) > 1000:
                        raise ValidationError("O DOCX contem demasiados ficheiros internos.")
                    info = archive.getinfo("word/document.xml")
                    if info.file_size > 20 * 1024 * 1024 or sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
                        raise ValidationError("O DOCX descomprimido excede o limite permitido.")
                    root = ElementTree.fromstring(archive.read(info))
            except (KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
                raise ValidationError("O ficheiro DOCX e invalido.") from exc
            texts = [
                node.text or ""
                for node in root.iter()
                if node.tag.rsplit("}", 1)[-1] == "t"
            ]
            return " ".join(texts).strip()
        if extension == ".pdf":
            if not content.startswith(b"%PDF-"):
                raise ValidationError("O ficheiro nao tem assinatura PDF valida.")
            try:
                from pypdf import PdfReader

                reader = PdfReader(io.BytesIO(content), strict=False)
                if len(reader.pages) > 300:
                    raise ValidationError("O PDF excede o limite de 300 paginas.")
                text = "\n".join(page.extract_text() or "" for page in reader.pages)
            except ValidationError:
                raise
            except Exception as exc:
                raise ValidationError("Nao foi possivel extrair texto deste PDF.") from exc
            if len(text) > 5_000_000:
                raise ValidationError("O texto extraido do PDF excede o limite permitido.")
            if not text.strip():
                raise ValidationError("O PDF nao contem texto pesquisavel; OCR nao esta disponivel.")
            return text.strip()
        raise ValidationError("Formato de ficheiro nao suportado.")
    if document.source_type in (KnowledgeDocument.SourceType.TEXT, KnowledgeDocument.SourceType.TXT):
        return (document.content_text or "").strip()
    if document.source_type == KnowledgeDocument.SourceType.URL:
        # Nao fazer fetch remoto automatico: evita SSRF. O texto extraido e fornecido pelo operador.
        text = (document.content_text or "").strip()
        if not text:
            raise ValidationError("Para URLs, fornece o texto extraido. O servidor nao consulta URLs externas.")
        return text
    # Mantem compatibilidade com texto extraido manualmente para formatos sem ficheiro.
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
            model_config = _resolve_model_configuration() or get_default_model_configuration()
            use_local_embeddings = getattr(settings, "AI_PROVIDER_SIMULATE", False)
            embedding_model = (
                "hashing-v1"
                if use_local_embeddings
                else f"{model_config.provider}:{model_config.embedding_model}"
            )
            if not use_local_embeddings:
                from .providers import generate_embedding
            DocumentChunk.objects.filter(knowledge_document=doc).delete()
            rows = []
            for index, content in enumerate(chunks):
                vector = (
                    embed_text(content)
                    if use_local_embeddings
                    else generate_embedding(model_configuration=model_config, text=content)
                )
                rows.append(
                    DocumentChunk(
                        tenant=tenant,
                        knowledge_document=doc,
                        chunk_index=index,
                        content=content,
                        token_count=_token_estimate(content),
                        embedding_model=embedding_model,
                        embedding=vector,
                    )
                )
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
    model_config = agent.model_configuration
    use_local_embeddings = getattr(settings, "AI_PROVIDER_SIMULATE", False)
    embedding_model = (
        "hashing-v1"
        if use_local_embeddings
        else f"{model_config.provider}:{model_config.embedding_model}"
    )
    if use_local_embeddings:
        query_vector = embed_text(query)
    else:
        from .providers import generate_embedding

        query_vector = generate_embedding(model_configuration=model_config, text=query)
    qs = DocumentChunk.objects.filter(
        tenant=tenant,
        knowledge_document__knowledge_base_id__in=kb_ids,
        knowledge_document__knowledge_base__is_active=True,
        knowledge_document__processing_status=KnowledgeDocument.ProcessingStatus.READY,
        embedding_model=embedding_model,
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


def _generate_reply(
    *, agent: AIAgent, model_config: AIModelConfiguration, query: str, context_chunks: list[dict]
) -> dict:
    if not context_chunks:
        return {"text": "", "handoff": True, "reason": "Sem contexto relevante na base de conhecimento."}
    top = context_chunks[0]
    if top["score"] < 0.05:
        return {"text": "", "handoff": True, "reason": "Confianca insuficiente no contexto recuperado."}
    from .providers import generate_reply

    result = generate_reply(
        model_configuration=model_config,
        agent=agent,
        query=query,
        context_chunks=context_chunks,
    )
    if result.get("handoff") or str(result.get("text") or "").strip().upper() == "HANDOFF":
        return {
            **result,
            "text": "",
            "handoff": True,
            "reason": result.get("reason") or "O provider indicou transferencia humana.",
        }
    return {**result, "handoff": False, "reason": ""}


def _record_handoff(*, tenant, agent, execution, conversation, reason):
    if conversation is None:
        return
    from apps.notifications.services import notify
    from apps.whatsapp.models import Conversation, InternalNote

    requested_user_id = (agent.handoff_rules or {}).get("user_id")
    memberships = Membership.objects.unscoped().filter(
        organization__tenant_id=tenant.pk,
        status=Membership.Status.ACTIVE,
        role__key__in=["owner", "admin", "supervisor"],
    ).select_related("user").order_by("role__key", "id")
    membership = memberships.filter(user_id=requested_user_id).first() if requested_user_id else None
    if membership is None and conversation.assigned_to_id:
        user = conversation.assigned_to
    else:
        membership = membership or memberships.first()
        user = membership.user if membership else None
    conversation.status = Conversation.Status.PENDING
    if user is not None and conversation.assigned_to_id is None:
        conversation.assigned_to = user
    conversation.save(update_fields=["status", "assigned_to", "updated_at"])
    execution.handoff_to = user
    InternalNote.objects.create(
        tenant=tenant,
        conversation=conversation,
        author=None,
        body=f"Agente IA '{agent.name}' transferiu a conversa para atendimento humano: {reason[:1000]}",
    )
    if user is not None:
        try:
            notify(
                tenant=tenant,
                user=user,
                type="ai.handoff",
                title="Conversa transferida para atendimento humano",
                body=reason[:500],
                link=f"/inbox/{conversation.public_id}/",
            )
        except Exception:
            logger.exception("Falha ao notificar sobre o handoff da execucao IA %s", execution.pk)


def run_agent(*, tenant, agent: AIAgent, actor=None, query: str, conversation=None, message=None, trigger: str = AIAgentExecution.Trigger.MANUAL) -> AIAgentExecution:
    _assert_tenant(tenant, agent, "O agente")
    if conversation is not None:
        _assert_tenant(tenant, conversation, "A conversa")
    if message is not None:
        _assert_tenant(tenant, message, "A mensagem")
    if not agent.is_active:
        raise ValidationError("O agente de IA esta desativado.")
    query = str(query or "").strip()
    if not query:
        raise ValidationError("A pergunta nao pode estar vazia.")
    if len(query) > 10000:
        raise ValidationError("A pergunta excede o limite de 10000 caracteres.")
    from apps.billing.services import enforce_limit_if_subscribed, require_feature_if_subscribed

    require_feature_if_subscribed(tenant=tenant, feature="ai")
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
            local_now = timezone.localtime()
            day_start = timezone.make_aware(
                datetime.combine(local_now.date(), time.min),
                timezone.get_current_timezone(),
            )
            todays_executions = AIAgentExecution.objects.filter(
                ai_agent=agent,
                created_at__gte=day_start,
            )
            tokens_used_today = sum(todays_executions.values_list("prompt_tokens", flat=True)) + sum(
                todays_executions.values_list("completion_tokens", flat=True)
            )
            month_start = day_start.replace(day=1)
            monthly_executions = AIAgentExecution.objects.filter(
                ai_agent=agent,
                created_at__gte=month_start,
            )
            tokens_used_month = sum(
                monthly_executions.values_list("prompt_tokens", flat=True)
            ) + sum(monthly_executions.values_list("completion_tokens", flat=True))
            try:
                enforce_limit_if_subscribed(
                    tenant=tenant,
                    limit_key="ai_tokens",
                    current_count=tokens_used_month,
                )
            except ValidationError:
                execution.status = AIAgentExecution.Status.HANDOFF
                execution.result_summary = "Limite mensal de tokens atingido; encaminhado para atendimento humano."
                _record_handoff(
                    tenant=tenant,
                    agent=agent,
                    execution=execution,
                    conversation=conversation,
                    reason=execution.result_summary,
                )
                execution.save()
                return execution
            if tokens_used_today >= agent.max_tokens_per_day:
                execution.status = AIAgentExecution.Status.HANDOFF
                execution.result_summary = "Limite diario de tokens atingido; encaminhado para atendimento humano."
                _record_handoff(
                    tenant=tenant,
                    agent=agent,
                    execution=execution,
                    conversation=conversation,
                    reason=execution.result_summary,
                )
                execution.latency_ms = max(1, int((timezone.now() - started).total_seconds() * 1000))
                execution.save()
                return execution
            chunks = retrieve_chunks(tenant=tenant, agent=agent, query=query)
            context_limit = max(1, int(model_config.max_context_tokens or 8192))
            limited_chunks = []
            used_tokens = _token_estimate(query)
            for chunk in chunks:
                chunk_tokens = _token_estimate(chunk["content"])
                if used_tokens + chunk_tokens <= context_limit:
                    limited_chunks.append(chunk)
                    used_tokens += chunk_tokens
            result = _generate_reply(
                agent=agent,
                model_config=model_config,
                query=query,
                context_chunks=limited_chunks,
            )
            prompt_tokens = int(result.get("prompt_tokens") or used_tokens)
            completion_tokens = int(
                result.get("completion_tokens")
                or _token_estimate(result.get("text") or result.get("reason") or "")
            )
            execution.prompt_tokens = prompt_tokens
            execution.completion_tokens = completion_tokens
            execution.cost = _estimate_cost(model_config, prompt_tokens, completion_tokens)
            execution.latency_ms = max(1, int((timezone.now() - started).total_seconds() * 1000))
            if result.get("handoff"):
                execution.status = AIAgentExecution.Status.HANDOFF
                execution.result_summary = result.get("reason") or "Encaminhado para humano."
                _record_handoff(
                    tenant=tenant,
                    agent=agent,
                    execution=execution,
                    conversation=conversation,
                    reason=execution.result_summary,
                )
            else:
                execution.status = AIAgentExecution.Status.SUCCESS
                execution.result_summary = (result.get("text") or "")[:1000]
            execution.save()
            if execution.status == AIAgentExecution.Status.SUCCESS and conversation is not None:
                from apps.whatsapp.models import Message
                from apps.whatsapp.services import send_message

                send_message(
                    tenant=tenant,
                    conversation=conversation,
                    sender_type=Message.SenderType.AI,
                    body=execution.result_summary,
                    client_message_id=f"ai-execution-{execution.public_id.hex}",
                )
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
        from apps.billing.services import enforce_limit_if_subscribed, require_feature_if_subscribed

        require_feature_if_subscribed(tenant=tenant, feature="ai")
        enforce_limit_if_subscribed(
            tenant=tenant,
            limit_key="ai_agents",
            current_count=AIAgent.objects.filter(tenant=tenant).count(),
        )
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
        if "max_tokens_per_day" in fields and fields["max_tokens_per_day"] is not _UNSET:
            try:
                token_limit = int(fields["max_tokens_per_day"])
            except (TypeError, ValueError) as exc:
                raise ValidationError("O limite diario de tokens tem de ser numerico.") from exc
            if token_limit < 1:
                raise ValidationError("O limite diario de tokens tem de ser maior que zero.")
            obj.max_tokens_per_day = token_limit
        if "temperature" in fields and fields["temperature"] is not _UNSET:
            try:
                temperature = Decimal(str(fields["temperature"]))
            except (ArithmeticError, TypeError, ValueError) as exc:
                raise ValidationError("Temperatura invalida.") from exc
            if not Decimal(0) <= temperature <= Decimal(2):
                raise ValidationError("Temperatura tem de estar entre 0 e 2.")
            obj.temperature = temperature
        if "handoff_rules" in fields and fields["handoff_rules"] is not _UNSET:
            rules = fields["handoff_rules"] or {}
            if not isinstance(rules, dict):
                raise ValidationError("As regras de transferencia devem ser um objecto JSON.")
            obj.handoff_rules = rules
        obj.save()
        if "knowledge_base_ids" in fields and fields["knowledge_base_ids"] is not _UNSET:
            kbs = list(KnowledgeBase.objects.filter(id__in=fields["knowledge_base_ids"] or []))
            for kb in kbs:
                _assert_tenant(tenant, kb, "A base de conhecimento")
            obj.knowledge_bases.set(kbs)
        return obj


def delete_agent(*, tenant, agent: AIAgent, actor, membership=None) -> None:
    _assert_tenant(tenant, agent, "O agente")
    resolved = _require_permission(tenant, actor, membership, "ai_agents.manage")
    with tenant_context(tenant, resolved):
        AIAgent.objects.filter(pk=agent.pk).delete()


def run_ai_action(*, tenant, actor, config, payload):
    """Adaptador para a accao run_ai_action do Automation Engine."""
    config = config if isinstance(config, dict) else {}
    payload = payload if isinstance(payload, dict) else {}
    raw_agent = config.get("agent_id") or config.get("agent_public_id") or config.get("agent")
    with tenant_context(tenant):
        agents = AIAgent.objects.filter(tenant=tenant, is_active=True)
        if raw_agent not in (None, ""):
            text = str(raw_agent).strip()
            agent = agents.filter(name=text).first()
            if text.isdigit():
                agent = agent or agents.filter(pk=int(text)).first()
            else:
                try:
                    agent = agent or agents.filter(public_id=uuid.UUID(text)).first()
                except ValueError:
                    pass
        else:
            channel_id = payload.get("channel_id")
            agents = agents.filter(channel_id=channel_id) if channel_id else agents
            agent = agents.order_by("name", "id").first()
        if agent is None:
            logger.info("Automation run_ai_action ignorada: agente activo nao encontrado (tenant %s).", tenant.pk)
            return None

        raw_conversation = config.get("conversation_id") or payload.get("conversation_id")
        conversation = None
        if raw_conversation:
            from apps.whatsapp.models import Conversation

            try:
                conversation = Conversation.objects.filter(
                    tenant=tenant, public_id=uuid.UUID(str(raw_conversation))
                ).first()
            except ValueError:
                conversation = Conversation.objects.filter(
                    tenant=tenant, pk=raw_conversation
                ).first() if str(raw_conversation).isdigit() else None
        raw_message = config.get("message_id") or payload.get("message_id")
        message = None
        if raw_message:
            from apps.whatsapp.models import Message

            try:
                message = Message.objects.filter(
                    tenant=tenant, public_id=uuid.UUID(str(raw_message))
                ).first()
            except ValueError:
                message = Message.objects.filter(
                    tenant=tenant, pk=raw_message
                ).first() if str(raw_message).isdigit() else None

        nested_message = payload.get("message") if isinstance(payload.get("message"), dict) else {}
        query = (
            config.get("query")
            or payload.get("message_body")
            or nested_message.get("body")
            or payload.get("query")
            or ""
        )
        if not str(query).strip():
            logger.warning("Automation run_ai_action sem pergunta; ignorada (tenant %s).", tenant.pk)
            return None
        return run_agent(
            tenant=tenant,
            agent=agent,
            actor=actor,
            query=str(query),
            conversation=conversation,
            message=message,
            trigger=AIAgentExecution.Trigger.AUTOMATION,
        )
