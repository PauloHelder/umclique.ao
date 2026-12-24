"""Knowledge Base & AI (PRD Modulo 08 / DATABASE_DESIGN.md 8).

Modelos: KnowledgeBase, KnowledgeDocument, DocumentChunk, AIModelConfiguration,
AIAgent, AIAgentExecution. Embeddings sao guardados como JSON (lista de floats)
para compatibilidade com o ambiente; a consulta RAG filtra sempre por tenant/base.
"""

from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.text import get_valid_filename

from apps.tenants.models import TenantModel
from apps.whatsapp.crypto import decrypt_value, encrypt_value


def knowledge_document_upload_path(instance, filename):
    extension = Path(filename).suffix.lower()
    safe_name = get_valid_filename(Path(filename).stem)[:80] or "document"
    return f"knowledge/{instance.tenant_id}/{uuid4().hex}-{safe_name}{extension}"


class KnowledgeBase(TenantModel):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        indexes = [models.Index(fields=["tenant", "is_active"])]

    def __str__(self) -> str:
        return self.name


class KnowledgeDocument(TenantModel):
    class SourceType(models.TextChoices):
        TEXT = "text", "Texto"
        PDF = "pdf", "PDF"
        DOCX = "docx", "DOCX"
        TXT = "txt", "TXT"
        URL = "url", "URL"

    class ProcessingStatus(models.TextChoices):
        UPLOADED = "uploaded", "Carregado"
        EXTRACTING = "extracting", "A extrair"
        CHUNKING = "chunking", "A segmentar"
        EMBEDDING = "embedding", "A indexar"
        READY = "ready", "Pronto"
        FAILED = "failed", "Falhou"

    knowledge_base = models.ForeignKey(
        KnowledgeBase, on_delete=models.CASCADE, related_name="documents"
    )
    source_type = models.CharField(max_length=20, choices=SourceType.choices, default=SourceType.TEXT)
    title = models.CharField(max_length=200)
    content_text = models.TextField(blank=True)
    uploaded_file = models.FileField(upload_to=knowledge_document_upload_path, blank=True)
    original_filename = models.CharField(max_length=255, blank=True)
    file_url = models.URLField(blank=True)
    source_url = models.URLField(blank=True)
    size_bytes = models.BigIntegerField(default=0)
    processing_status = models.CharField(
        max_length=20, choices=ProcessingStatus.choices, default=ProcessingStatus.UPLOADED
    )
    error_message = models.TextField(blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    processed_at = models.DateTimeField(blank=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="knowledge_documents",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["tenant", "knowledge_base", "processing_status"]),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def status_variant(self) -> str:
        return {
            self.ProcessingStatus.READY: "success",
            self.ProcessingStatus.FAILED: "danger",
            self.ProcessingStatus.UPLOADED: "neutral",
        }.get(self.processing_status, "warning")


class DocumentChunk(TenantModel):
    knowledge_document = models.ForeignKey(
        KnowledgeDocument, on_delete=models.CASCADE, related_name="chunks"
    )
    chunk_index = models.PositiveIntegerField(default=0)
    content = models.TextField()
    token_count = models.PositiveIntegerField(default=0)
    embedding_model = models.CharField(max_length=80, default="hashing-v1")
    # Embedding como JSON (lista de floats) - compatível sem pgvector.
    embedding = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["knowledge_document_id", "chunk_index", "id"]
        indexes = [
            models.Index(fields=["tenant", "knowledge_document", "chunk_index"]),
        ]

    def __str__(self) -> str:
        return f"{self.knowledge_document_id}#{self.chunk_index}"


class AIEmbeddingConfiguration(TenantModel):
    """Configuracao de embeddings propria da organizacao (as chaves nunca sao partilhadas)."""

    class Provider(models.TextChoices):
        OPENAI = "openai", "OpenAI"
        GEMINI = "gemini", "Google Gemini"
        OPENAI_COMPATIBLE = "openai_compatible", "OpenAI compativel"
        OLLAMA = "ollama", "Ollama"

    provider = models.CharField(max_length=40, choices=Provider.choices, default=Provider.OPENAI)
    model = models.CharField(max_length=100, default="text-embedding-3-small")
    base_url = models.URLField(max_length=500, blank=True)
    api_key_encrypted = models.TextField(blank=True)

    class Meta:
        ordering = ["tenant_id", "id"]
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="knowledge_embedding_tenant_uniq")
        ]

    def __str__(self) -> str:
        return f"{self.tenant_id}:{self.provider}:{self.model}"

    @property
    def api_key(self) -> str:
        return decrypt_value(self.api_key_encrypted)

    @api_key.setter
    def api_key(self, value: str) -> None:
        self.api_key_encrypted = encrypt_value(value or "")


class AIModelConfiguration(models.Model):
    """Configuracao global de modelo/provider (nao tenant-scoped)."""

    class Provider(models.TextChoices):
        OPENAI = "openai", "OpenAI"
        OPENAI_COMPATIBLE = "openai_compatible", "OpenAI compativel"
        OLLAMA = "ollama", "Ollama"

    provider = models.CharField(max_length=40, choices=Provider.choices, default=Provider.OPENAI)
    model = models.CharField(max_length=80)
    embedding_model = models.CharField(max_length=80, default="text-embedding-3-small")
    base_url = models.URLField(blank=True)
    api_key_encrypted = models.TextField(blank=True)
    is_active = models.BooleanField(default=False)
    input_cost_per_1k = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal(0))
    output_cost_per_1k = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal(0))
    max_context_tokens = models.PositiveIntegerField(default=8192)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_active", "provider", "model", "id"]

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"

    @property
    def api_key(self) -> str:
        return decrypt_value(self.api_key_encrypted)

    @api_key.setter
    def api_key(self, value: str) -> None:
        self.api_key_encrypted = encrypt_value(value or "")


class AIAgent(TenantModel):
    class ChatProvider(models.TextChoices):
        LEGACY = "legacy", "Modelo legado da plataforma"
        OPENAI = "openai", "OpenAI"
        GEMINI = "gemini", "Google Gemini"
        ANTHROPIC = "anthropic", "Anthropic Claude"
        OPENROUTER = "openrouter", "OpenRouter"
        OPENAI_COMPATIBLE = "openai_compatible", "OpenAI compativel"
        OLLAMA = "ollama", "Ollama"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)
    personality = models.TextField(blank=True)
    instructions = models.TextField(blank=True)
    chat_provider = models.CharField(
        max_length=30, choices=ChatProvider.choices, default=ChatProvider.LEGACY
    )
    chat_model = models.CharField(max_length=120, blank=True)
    chat_base_url = models.URLField(max_length=500, blank=True)
    chat_api_key_encrypted = models.TextField(blank=True)
    input_cost_per_1k = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal(0))
    output_cost_per_1k = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal(0))
    max_context_tokens = models.PositiveIntegerField(default=8192)
    model_configuration = models.ForeignKey(
        AIModelConfiguration,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="agents",
    )
    knowledge_bases = models.ManyToManyField(KnowledgeBase, related_name="agents", blank=True)
    channel = models.ForeignKey(
        "whatsapp.Channel",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="ai_agents",
    )
    schedule = models.JSONField(default=dict, blank=True)
    max_tokens_per_day = models.PositiveIntegerField(default=50000)
    temperature = models.DecimalField(
        max_digits=3, decimal_places=2, default=Decimal("0.30"),
        validators=[MinValueValidator(Decimal(0)), MaxValueValidator(Decimal(2))],
    )
    allowed_actions = models.JSONField(default=list, blank=True)
    handoff_rules = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    # Interruptor de auto-atendimento por IA no canal; não afecta o atendimento humano.
    auto_attendance = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        indexes = [models.Index(fields=["tenant", "is_active"])]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "channel"],
                condition=Q(is_active=True, channel__isnull=False),
                name="knowledge_active_agent_channel_uniq",
            )
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def status_variant(self) -> str:
        return "success" if self.is_active else "neutral"

    @property
    def chat_api_key(self) -> str:
        return decrypt_value(self.chat_api_key_encrypted)

    @chat_api_key.setter
    def chat_api_key(self, value: str) -> None:
        self.chat_api_key_encrypted = encrypt_value(value or "")


class AIAgentExecution(TenantModel):
    class Trigger(models.TextChoices):
        INBOUND_MESSAGE = "inbound_message", "Mensagem recebida"
        MANUAL = "manual", "Manual"
        AUTOMATION = "automation", "Automacao"

    class Status(models.TextChoices):
        RUNNING = "running", "Em execucao"
        SUCCESS = "success", "Sucesso"
        FAILED = "failed", "Falhou"
        HANDOFF = "handoff", "Transferido"

    class ExecutionType(models.TextChoices):
        CONVERSATIONAL = "conversational", "Conversacional"
        RAG = "rag", "Base de conhecimento (RAG)"
        TOOL = "tool", "Ferramenta de negócio"
        HANDOFF = "handoff", "Transferência humana"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    ai_agent = models.ForeignKey(AIAgent, on_delete=models.CASCADE, related_name="executions")
    conversation = models.ForeignKey(
        "whatsapp.Conversation",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="ai_executions",
    )
    message = models.ForeignKey(
        "whatsapp.Message",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="ai_executions",
    )
    trigger = models.CharField(max_length=20, choices=Trigger.choices, default=Trigger.MANUAL)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RUNNING)
    execution_type = models.CharField(
        max_length=20, choices=ExecutionType.choices, default=ExecutionType.RAG
    )
    tool_calls = models.JSONField(default=list, blank=True)
    sources = models.JSONField(default=list, blank=True)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    cost = models.DecimalField(max_digits=10, decimal_places=6, default=Decimal(0))
    latency_ms = models.PositiveIntegerField(default=0)
    result_summary = models.TextField(blank=True)
    handoff_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="ai_handoffs",
    )
    error_message = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["tenant", "ai_agent", "created_at"]),
            models.Index(fields=["tenant", "created_at"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "ai_agent", "message"],
                condition=Q(
                    trigger="inbound_message",
                    message__isnull=False,
                ),
                name="knowledge_agent_inbound_execution_uniq",
            )
        ]

    def __str__(self) -> str:
        return f"{self.ai_agent}: {self.status}"

    @property
    def status_variant(self) -> str:
        return {
            self.Status.SUCCESS: "success",
            self.Status.FAILED: "danger",
            self.Status.HANDOFF: "warning",
            self.Status.RUNNING: "info",
        }.get(self.status, "neutral")
