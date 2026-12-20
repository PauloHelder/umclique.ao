"""CRM — contactos, etiquetas, campos personalizados, leads, tarefas e histórico.

Esquema em `docs/DATABASE_DESIGN.md` §4. Todas as entidades herdam de `TenantModel`.
"""

from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.tenants.models import TenantModel


class Contact(TenantModel):
    class Source(models.TextChoices):
        WHATSAPP = "whatsapp", "WhatsApp"
        IMPORT = "import", "Importação"
        MANUAL = "manual", "Manual"
        CAMPAIGN = "campaign", "Campanha"
        WEB = "web", "Web"
        REFERRAL = "referral", "Referência"

    class Status(models.TextChoices):
        LEAD = "lead", "Lead"
        CUSTOMER = "customer", "Cliente"
        INACTIVE = "inactive", "Inactivo"
        ARCHIVED = "archived", "Arquivado"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=20, blank=True)  # E.164
    email = models.EmailField(blank=True)
    company = models.CharField(max_length=150, blank=True)
    source = models.CharField(max_length=40, choices=Source.choices, default=Source.MANUAL)
    category = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.LEAD)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="owned_contacts",
    )
    custom_fields = models.JSONField(default=dict, blank=True)
    last_interaction_at = models.DateTimeField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    anonymized_at = models.DateTimeField(blank=True, null=True)  # PRD 11 / Módulo 01
    tags = models.ManyToManyField(
        "crm.ContactTag", through="crm.ContactTagLink", related_name="contacts", blank=True
    )

    class Meta:
        ordering = ["first_name", "last_name", "id"]
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "owner"]),
            models.Index(fields=["tenant", "-last_interaction_at"]),
            models.Index(fields=["tenant", "phone"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "phone"],
                condition=~Q(phone=""),
                name="crm_contact_tenant_phone_uniq",
            ),
        ]

    def __str__(self) -> str:
        return self.full_name

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name) if part).strip()

    @property
    def status_variant(self) -> str:
        return {
            self.Status.LEAD: "info",
            self.Status.CUSTOMER: "success",
            self.Status.INACTIVE: "neutral",
            self.Status.ARCHIVED: "neutral",
        }.get(self.status, "neutral")

    @property
    def is_anonymized(self) -> bool:
        return self.anonymized_at is not None


class ContactTag(TenantModel):
    name = models.CharField(max_length=40)
    color = models.CharField(max_length=7, default="#174d43")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="crm_contacttag_tenant_name_uniq"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ContactTagLink(TenantModel):
    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name="tag_links")
    tag = models.ForeignKey(ContactTag, on_delete=models.CASCADE, related_name="contact_links")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["contact", "tag"], name="crm_contacttaglink_contact_tag_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.contact}: {self.tag}"


class ContactField(TenantModel):
    """Definição de campo personalizado por organização. Valores em `Contact.custom_fields`."""

    class FieldType(models.TextChoices):
        TEXT = "text", "Texto"
        NUMBER = "number", "Número"
        DATE = "date", "Data"
        SELECT = "select", "Lista"
        MULTISELECT = "multiselect", "Múltipla escolha"
        BOOLEAN = "boolean", "Sim/Não"
        URL = "url", "URL"

    key = models.CharField(max_length=40)  # slug
    label = models.CharField(max_length=80)
    field_type = models.CharField(max_length=20, choices=FieldType.choices, default=FieldType.TEXT)
    options = models.JSONField(default=list, blank=True)  # select/multiselect
    is_required = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "key"], name="crm_contactfield_tenant_key_uniq"
            ),
        ]

    def __str__(self) -> str:
        return self.label

    @property
    def has_options(self) -> bool:
        return self.field_type in (self.FieldType.SELECT, self.FieldType.MULTISELECT)


class Lead(TenantModel):
    class InterestLevel(models.TextChoices):
        LOW = "low", "Baixo"
        MEDIUM = "medium", "Médio"
        HIGH = "high", "Alto"

    class Priority(models.TextChoices):
        LOW = "low", "Baixa"
        MEDIUM = "medium", "Média"
        HIGH = "high", "Alta"
        URGENT = "urgent", "Urgente"

    class Status(models.TextChoices):
        NEW = "new", "Novo"
        CONTACTED = "contacted", "Contactado"
        QUALIFIED = "qualified", "Qualificado"
        NEGOTIATING = "negotiating", "Em negociação"
        CONVERTED = "converted", "Convertido"
        LOST = "lost", "Perdido"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    contact = models.ForeignKey(
        Contact, on_delete=models.SET_NULL, blank=True, null=True, related_name="leads"
    )
    title = models.CharField(max_length=120)
    origin = models.CharField(max_length=40, blank=True)
    interest_level = models.CharField(
        max_length=20, choices=InterestLevel.choices, default=InterestLevel.MEDIUM
    )
    priority = models.CharField(max_length=20, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="owned_leads",
    )
    estimated_value = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    converted_at = models.DateTimeField(blank=True, null=True)
    lost_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "owner"]),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def status_variant(self) -> str:
        return {
            self.Status.NEW: "info",
            self.Status.CONTACTED: "info",
            self.Status.QUALIFIED: "success",
            self.Status.NEGOTIATING: "warning",
            self.Status.CONVERTED: "success",
            self.Status.LOST: "danger",
        }.get(self.status, "neutral")


class Task(TenantModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        IN_PROGRESS = "in_progress", "Em curso"
        DONE = "done", "Concluída"
        CANCELLED = "cancelled", "Cancelada"

    class Priority(models.TextChoices):
        LOW = "low", "Baixa"
        MEDIUM = "medium", "Média"
        HIGH = "high", "Alta"
        URGENT = "urgent", "Urgente"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    title = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    priority = models.CharField(max_length=20, choices=Priority.choices, default=Priority.MEDIUM)
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="assigned_tasks",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="created_tasks",
    )
    contact = models.ForeignKey(
        Contact, on_delete=models.SET_NULL, blank=True, null=True, related_name="tasks"
    )
    due_at = models.DateTimeField(blank=True, null=True)
    completed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["status", "due_at", "-created_at", "-id"]
        indexes = [
            models.Index(fields=["tenant", "assignee", "status"]),
            models.Index(fields=["tenant", "due_at"]),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def is_overdue(self) -> bool:
        return (
            self.due_at is not None
            and self.status in (self.Status.PENDING, self.Status.IN_PROGRESS)
            and self.due_at < timezone.now()
        )

    @property
    def status_variant(self) -> str:
        if self.is_overdue:
            return "danger"
        return {
            self.Status.PENDING: "warning",
            self.Status.IN_PROGRESS: "info",
            self.Status.DONE: "success",
            self.Status.CANCELLED: "neutral",
        }.get(self.status, "neutral")


class Activity(TenantModel):
    """Linha temporal do contacto (PRD 3.5). `actor` nulo = sistema/automação."""

    class Type(models.TextChoices):
        MESSAGE = "message", "Mensagem"
        CALL = "call", "Chamada"
        APPOINTMENT = "appointment", "Marcação"
        TASK = "task", "Tarefa"
        NOTE = "note", "Nota"
        CAMPAIGN = "campaign", "Campanha"
        STAGE_CHANGE = "stage_change", "Alteração de estado"
        EDIT = "edit", "Alteração"

    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name="activities")
    type = models.CharField(max_length=30, choices=Type.choices)
    description = models.TextField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="crm_activities",
    )
    metadata = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [models.Index(fields=["tenant", "contact", "-occurred_at"])]

    def __str__(self) -> str:
        return f"{self.contact}: {self.description[:40]}"
