"""WhatsApp Management — canais, contas, templates, webhooks, conversas e mensagens.

Esquema em `docs/DATABASE_DESIGN.md` §5 (Módulo 04/05). Todas as entidades organizacionais
herdam de `TenantModel`, excepto `WebhookEvent` (pode chegar antes de resolver o tenant) e
`Message` (imutável: sem `updated_at`).
"""

from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.tenants.models import TenantModel

from .crypto import decrypt_value, encrypt_value


class Channel(TenantModel):
    """Canal genérico (hoje WhatsApp; futuro email/Instagram — PRD 17)."""

    class Type(models.TextChoices):
        WHATSAPP = "whatsapp", "WhatsApp"
        EMAIL = "email", "Email"
        INSTAGRAM = "instagram", "Instagram"
        MESSENGER = "messenger", "Messenger"

    class Status(models.TextChoices):
        CONNECTED = "connected", "Ligado"
        DEGRADED = "degraded", "Degradado"
        DISCONNECTED = "disconnected", "Desligado"
        PENDING = "pending", "Pendente"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    type = models.CharField(max_length=20, choices=Type.choices, default=Type.WHATSAPP)
    name = models.CharField(max_length=80)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "type", "name"], name="whatsapp_channel_tenant_type_name_uniq"
            ),
        ]
        indexes = [models.Index(fields=["tenant", "status"])]

    def __str__(self) -> str:
        return self.name

    @property
    def status_variant(self) -> str:
        return {
            self.Status.CONNECTED: "success",
            self.Status.DEGRADED: "warning",
            self.Status.DISCONNECTED: "danger",
            self.Status.PENDING: "neutral",
        }.get(self.status, "neutral")


class WhatsAppAccount(TenantModel):
    """Conta WhatsApp de um canal. Credenciais cifradas (`crypto.py`), nunca em claro."""

    class Provider(models.TextChoices):
        META_CLOUD = "meta_cloud", "Meta WhatsApp Cloud API"
        EVOLUTION_API = "evolution_api", "Evolution API"

    class TokenSource(models.TextChoices):
        PERMANENT = "permanent", "Token permanente"
        SYSTEM_USER = "system_user", "System User"
        EVOLUTION_API = "evolution_api", "Evolution API"

    channel = models.OneToOneField(
        Channel, on_delete=models.CASCADE, related_name="whatsapp_account"
    )
    provider = models.CharField(max_length=20, choices=Provider.choices)
    base_url = models.URLField(max_length=255, blank=True)  # Evolution API
    instance_name = models.CharField(max_length=60, blank=True)  # Evolution API
    phone_number_id = models.CharField(max_length=40, blank=True)  # Meta
    display_phone = models.CharField(max_length=20, blank=True)  # E.164
    waba_id = models.CharField(max_length=40, blank=True)  # Meta
    business_name = models.CharField(max_length=150, blank=True)
    quality_rating = models.CharField(max_length=20, blank=True, null=True)
    messaging_limit_tier = models.IntegerField(blank=True, null=True)
    token_encrypted = models.TextField(blank=True)
    webhook_secret_encrypted = models.TextField(blank=True)
    token_expires_at = models.DateTimeField(blank=True, null=True)
    token_source = models.CharField(
        max_length=20, choices=TokenSource.choices, default=TokenSource.PERMANENT
    )
    provider_config = models.JSONField(default=dict, blank=True)
    last_sync_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["channel__name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "phone_number_id"],
                condition=Q(provider="meta_cloud") & ~Q(phone_number_id=""),
                name="whatsapp_account_tenant_phone_number_uniq",
            ),
            models.UniqueConstraint(
                fields=["tenant", "instance_name"],
                condition=Q(provider="evolution_api") & ~Q(instance_name=""),
                name="whatsapp_account_tenant_instance_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.channel.name} ({self.get_provider_display()})"

    @property
    def access_token(self) -> str:
        return decrypt_value(self.token_encrypted)

    @access_token.setter
    def access_token(self, value: str) -> None:
        self.token_encrypted = encrypt_value(value or "")

    @property
    def webhook_secret(self) -> str:
        return decrypt_value(self.webhook_secret_encrypted)

    @webhook_secret.setter
    def webhook_secret(self, value: str) -> None:
        self.webhook_secret_encrypted = encrypt_value(value or "")

    @property
    def has_token(self) -> bool:
        return bool(self.token_encrypted)

    @property
    def has_webhook_secret(self) -> bool:
        return bool(self.webhook_secret_encrypted)

    @property
    def is_meta(self) -> bool:
        return self.provider == self.Provider.META_CLOUD

    @property
    def is_evolution(self) -> bool:
        return self.provider == self.Provider.EVOLUTION_API

    @property
    def status(self) -> str:
        return self.channel.status

    @property
    def status_variant(self) -> str:
        return self.channel.status_variant


class WhatsAppTemplate(TenantModel):
    """Template aprovado pela Meta — exclusivo de canais `meta_cloud`."""

    class Category(models.TextChoices):
        UTILITY = "UTILITY", "Utilidade"
        MARKETING = "MARKETING", "Marketing"
        AUTHENTICATION = "AUTHENTICATION", "Autenticação"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pendente"
        APPROVED = "APPROVED", "Aprovado"
        REJECTED = "REJECTED", "Rejeitado"
        PAUSED = "PAUSED", "Pausado"
        DEPRECATED = "DEPRECATED", "Descontinuado"

    whatsapp_account = models.ForeignKey(
        WhatsAppAccount, on_delete=models.CASCADE, related_name="templates"
    )
    meta_template_id = models.CharField(max_length=60)
    name = models.CharField(max_length=100)
    language = models.CharField(max_length=10, default="pt")
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.UTILITY)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    body = models.TextField(blank=True)
    header = models.TextField(blank=True)
    footer = models.TextField(blank=True)
    variables = models.JSONField(default=list, blank=True)
    rejected_reason = models.CharField(max_length=255, blank=True)
    synced_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["name", "language", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "whatsapp_account", "meta_template_id"],
                name="whatsapp_template_account_meta_id_uniq",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "whatsapp_account", "status"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.language})"

    @property
    def status_variant(self) -> str:
        return {
            self.Status.APPROVED: "success",
            self.Status.PENDING: "warning",
            self.Status.REJECTED: "danger",
            self.Status.PAUSED: "warning",
            self.Status.DEPRECATED: "neutral",
        }.get(self.status, "neutral")


class WebhookEvent(models.Model):
    """Registo bruto de eventos recebidos (PRD 4.2), para idempotência e auditoria.

    `tenant` é nulo enquanto o evento não pode ser associado a uma conta/canal. O manager
    é o padrão (sem âmbito) porque o recebimento acontece antes de resolver o tenant.
    """

    class Provider(models.TextChoices):
        META_WHATSAPP = "meta_whatsapp", "Meta WhatsApp"
        EVOLUTION_API = "evolution_api", "Evolution API"

    class EventType(models.TextChoices):
        MESSAGES = "messages", "Mensagens"
        STATUSES = "statuses", "Estados"
        ACCOUNT = "account", "Conta"
        TEMPLATE = "template", "Template"
        UNKNOWN = "unknown", "Desconhecido"

    class ProcessStatus(models.TextChoices):
        RECEIVED = "received", "Recebido"
        PROCESSED = "processed", "Processado"
        DUPLICATE = "duplicate", "Duplicado"
        FAILED = "failed", "Falhou"
        SKIPPED = "skipped", "Ignorado"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        blank=True,
        null=True,
        related_name="webhook_events",
    )
    channel = models.ForeignKey(
        Channel, on_delete=models.SET_NULL, blank=True, null=True, related_name="webhook_events"
    )
    provider = models.CharField(max_length=20, choices=Provider.choices)
    provider_event_id = models.CharField(max_length=80, blank=True, null=True)
    event_type = models.CharField(
        max_length=40, choices=EventType.choices, default=EventType.UNKNOWN
    )
    payload = models.JSONField(default=dict)
    signature_valid = models.BooleanField(default=False)
    process_status = models.CharField(
        max_length=20, choices=ProcessStatus.choices, default=ProcessStatus.RECEIVED
    )
    error_message = models.TextField(blank=True)
    received_at = models.DateTimeField(default=timezone.now)
    processed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["-received_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "provider_event_id"],
                condition=Q(provider_event_id__isnull=False) & ~Q(provider_event_id=""),
                name="whatsapp_webhook_provider_event_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["provider", "provider_event_id"]),
            models.Index(fields=["process_status", "received_at"]),
            models.Index(fields=["tenant", "received_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.event_type} ({self.process_status})"

    @property
    def status_variant(self) -> str:
        return {
            self.ProcessStatus.PROCESSED: "success",
            self.ProcessStatus.RECEIVED: "info",
            self.ProcessStatus.DUPLICATE: "neutral",
            self.ProcessStatus.FAILED: "danger",
            self.ProcessStatus.SKIPPED: "warning",
        }.get(self.process_status, "neutral")


class Conversation(TenantModel):
    """Conversa entre um contacto e um canal (PRD Módulo 05)."""

    class Status(models.TextChoices):
        OPEN = "open", "Aberta"
        PENDING = "pending", "Pendente"
        RESOLVED = "resolved", "Resolvida"
        CLOSED = "closed", "Fechada"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="conversations")
    contact = models.ForeignKey(
        "crm.Contact", on_delete=models.CASCADE, related_name="conversations"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="assigned_conversations",
    )
    is_unread = models.BooleanField(default=False)
    # Quando a IA transfere para humano, deixa de responder até ser re-autorizada.
    ai_paused = models.BooleanField(default=False)
    last_message_at = models.DateTimeField(blank=True, null=True)
    last_message_preview = models.CharField(max_length=255, blank=True)
    first_response_at = models.DateTimeField(blank=True, null=True)
    resolved_at = models.DateTimeField(blank=True, null=True)
    closed_at = models.DateTimeField(blank=True, null=True)
    opened_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-last_message_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "channel", "contact"],
                condition=Q(status__in=["open", "pending"]),
                name="whatsapp_conversation_active_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "-last_message_at"]),
            models.Index(fields=["tenant", "assigned_to", "status"]),
            models.Index(fields=["tenant", "contact"]),
        ]

    def __str__(self) -> str:
        return f"{self.contact} @ {self.channel}"

    @property
    def status_variant(self) -> str:
        return {
            self.Status.OPEN: "info",
            self.Status.PENDING: "warning",
            self.Status.RESOLVED: "success",
            self.Status.CLOSED: "neutral",
        }.get(self.status, "neutral")


class Message(TenantModel):
    """Mensagem de uma conversa. Imutável: o corpo nunca é alterado, só o estado de entrega."""

    class Direction(models.TextChoices):
        INBOUND = "inbound", "Recebida"
        OUTBOUND = "outbound", "Enviada"

    class SenderType(models.TextChoices):
        CONTACT = "contact", "Contacto"
        AGENT = "agent", "Atendente"
        AI = "ai", "IA"
        SYSTEM = "system", "Sistema"
        AUTOMATION = "automation", "Automação"

    class MessageType(models.TextChoices):
        TEXT = "text", "Texto"
        IMAGE = "image", "Imagem"
        DOCUMENT = "document", "Documento"
        AUDIO = "audio", "Áudio"
        VIDEO = "video", "Vídeo"
        LOCATION = "location", "Localização"
        TEMPLATE = "template", "Template"
        INTERACTIVE = "interactive", "Interactiva"
        SYSTEM = "system", "Sistema"

    class Status(models.TextChoices):
        QUEUED = "queued", "Em fila"
        SENT = "sent", "Enviada"
        DELIVERED = "delivered", "Entregue"
        READ = "read", "Lida"
        FAILED = "failed", "Falhou"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    contact = models.ForeignKey("crm.Contact", on_delete=models.CASCADE, related_name="messages")
    direction = models.CharField(max_length=10, choices=Direction.choices)
    sender_type = models.CharField(max_length=20, choices=SenderType.choices)
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="sent_whatsapp_messages",
    )
    provider_message_id = models.CharField(max_length=80, blank=True)
    client_message_id = models.CharField(max_length=80, blank=True)
    message_type = models.CharField(
        max_length=20, choices=MessageType.choices, default=MessageType.TEXT
    )
    body = models.TextField(blank=True)
    media_url = models.URLField(max_length=500, blank=True)
    media_meta = models.JSONField(default=dict, blank=True)
    template = models.ForeignKey(
        WhatsAppTemplate, on_delete=models.SET_NULL, blank=True, null=True, related_name="messages"
    )
    template_variables = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    error_code = models.CharField(max_length=40, blank=True)
    error_message = models.TextField(blank=True)
    sent_at = models.DateTimeField(blank=True, null=True)
    delivered_at = models.DateTimeField(blank=True, null=True)
    read_at = models.DateTimeField(blank=True, null=True)
    webhook_event = models.ForeignKey(
        WebhookEvent,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="messages",
    )

    # Mensagens são imutáveis: não têm `updated_at` (DATABASE_DESIGN.md §5).
    updated_at = None

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider_message_id"],
                condition=~Q(provider_message_id=""),
                name="whatsapp_message_provider_id_uniq",
            ),
            models.UniqueConstraint(
                fields=["tenant", "client_message_id"],
                condition=~Q(client_message_id=""),
                name="whatsapp_message_tenant_client_id_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "conversation", "created_at"]),
            models.Index(fields=["tenant", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_direction_display()}: {self.body[:40]}"

    @property
    def is_inbound(self) -> bool:
        return self.direction == self.Direction.INBOUND

    @property
    def status_variant(self) -> str:
        return {
            self.Status.QUEUED: "neutral",
            self.Status.SENT: "info",
            self.Status.DELIVERED: "success",
            self.Status.READ: "success",
            self.Status.FAILED: "danger",
        }.get(self.status, "neutral")


class ConversationAssignment(TenantModel):
    """Histórico imutável de atribuições/transferências de conversa (DATABASE_DESIGN.md §5)."""

    class Action(models.TextChoices):
        ASSIGNED = "assigned", "Atribuída"
        TRANSFERRED = "transferred", "Transferida"
        UNASSIGNED = "unassigned", "Sem responsável"

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="assignments"
    )
    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="+",
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="+",
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="conversation_assignments",
    )

    # Histórico imutável (como `Message`): sem `updated_at`.
    updated_at = None

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["tenant", "conversation", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_action_display()} · conversa {self.conversation_id}"


class InternalNote(TenantModel):
    """Nota interna sobre uma conversa — visível apenas à equipa, nunca ao contacto."""

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="internal_notes"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="conversation_notes",
    )
    body = models.TextField()

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["tenant", "conversation", "created_at"]),
        ]

    def __str__(self) -> str:
        return self.body[:60]


class ConversationLabel(TenantModel):
    """Etiqueta aplicada a uma conversa (reutiliza as etiquetas de contacto do CRM)."""

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="labels"
    )
    tag = models.ForeignKey(
        "crm.ContactTag", on_delete=models.CASCADE, related_name="conversation_links"
    )

    class Meta:
        ordering = ["tag__name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["conversation", "tag"], name="whatsapp_conversation_label_uniq"
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "tag"]),
        ]

    def __str__(self) -> str:
        return f"{self.conversation_id}: {self.tag}"
