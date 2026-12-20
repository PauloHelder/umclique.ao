"""Automation Engine (PRD Modulo 07 / DATABASE_DESIGN.md 7).

`Workflow` -> `WorkflowTrigger` + `WorkflowNode` + `WorkflowEdge`; cada execucao
fica em `WorkflowExecution` com registos em `WorkflowLog`.
"""

from uuid import uuid4

from django.conf import settings
from django.db import models

from apps.tenants.models import TenantModel


class Workflow(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        ACTIVE = "active", "Activo"
        PAUSED = "paused", "Pausado"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    version = models.PositiveIntegerField(default=1)
    max_executions_per_day = models.PositiveIntegerField(default=1000)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="created_workflows",
    )
    activated_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        indexes = [
            models.Index(fields=["tenant", "status"]),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE

    @property
    def status_variant(self) -> str:
        return {
            self.Status.DRAFT: "neutral",
            self.Status.ACTIVE: "success",
            self.Status.PAUSED: "warning",
        }.get(self.status, "neutral")


class WorkflowTrigger(TenantModel):
    class EventType(models.TextChoices):
        MESSAGE_RECEIVED = "message.received", "Nova mensagem"
        CONTACT_CREATED = "contact.created", "Novo contacto"
        LEAD_CREATED = "lead.created", "Novo lead"
        APPOINTMENT_CREATED = "appointment.created", "Nova marcacao"
        STATUS_CHANGED = "entity.status_changed", "Alteracao de estado"
        NO_RESPONSE = "conversation.no_response", "Conversa sem resposta"
        TASK_OVERDUE = "task.overdue", "Tarefa vencida"
        SCHEDULE_EVENT = "schedule.event", "Evento agendado"
        SUBSCRIPTION_CHANGED = "subscription.changed", "Subscricao alterada"

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="triggers")
    event_type = models.CharField(max_length=40, choices=EventType.choices)
    config = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(fields=["tenant", "event_type", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"{self.workflow}: {self.get_event_type_display()}"


class WorkflowNode(TenantModel):
    class NodeType(models.TextChoices):
        TRIGGER = "trigger", "Disparador"
        CONDITION = "condition", "Condicao"
        ACTION = "action", "Accao"
        DELAY = "delay", "Espera"
        END = "end", "Fim"

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="nodes")
    node_type = models.CharField(max_length=20, choices=NodeType.choices)
    name = models.CharField(max_length=80)
    position = models.JSONField(default=dict, blank=True)
    config = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(fields=["tenant", "workflow"]),
        ]

    def __str__(self) -> str:
        return f"{self.workflow}: {self.name}"

    @property
    def node_type_variant(self) -> str:
        return {
            self.NodeType.TRIGGER: "info",
            self.NodeType.CONDITION: "warning",
            self.NodeType.ACTION: "success",
            self.NodeType.DELAY: "neutral",
            self.NodeType.END: "neutral",
        }.get(self.node_type, "neutral")

    @property
    def summary(self) -> str:
        config = self.config if isinstance(self.config, dict) else {}
        if self.node_type == self.NodeType.ACTION:
            return str(config.get("action") or "accao")
        if self.node_type == self.NodeType.CONDITION:
            return str(config.get("field") or config.get("all") and "todas" or "condicao")
        return self.get_node_type_display()


class WorkflowEdge(TenantModel):
    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="edges")
    source_node = models.ForeignKey(
        WorkflowNode, on_delete=models.CASCADE, related_name="outgoing_edges"
    )
    target_node = models.ForeignKey(
        WorkflowNode, on_delete=models.CASCADE, related_name="incoming_edges"
    )
    branch_key = models.CharField(max_length=40, default="true")
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        indexes = [
            models.Index(fields=["tenant", "workflow"]),
        ]

    def __str__(self) -> str:
        return f"{self.source_node_id} -> {self.target_node_id} ({self.branch_key})"


class WorkflowExecution(TenantModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        RUNNING = "running", "Em curso"
        SUCCESS = "success", "Concluida"
        FAILED = "failed", "Falhou"
        CANCELLED = "cancelled", "Cancelada"
        SKIPPED = "skipped", "Ignorada"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="executions")
    trigger_event_type = models.CharField(max_length=40, blank=True)
    source_entity_type = models.CharField(max_length=30, blank=True)
    source_entity_id = models.BigIntegerField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    started_at = models.DateTimeField(blank=True, null=True)
    finished_at = models.DateTimeField(blank=True, null=True)
    attempt = models.PositiveIntegerField(default=1)
    idempotency_key = models.CharField(max_length=120)
    error_message = models.TextField(blank=True)
    token_usage = models.PositiveIntegerField(default=0)
    result = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "idempotency_key"],
                name="automation_execution_tenant_idempotency_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "started_at"]),
            models.Index(fields=["tenant", "workflow", "started_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.workflow} #{self.pk} ({self.status})"

    @property
    def status_variant(self) -> str:
        return {
            self.Status.PENDING: "warning",
            self.Status.RUNNING: "info",
            self.Status.SUCCESS: "success",
            self.Status.FAILED: "danger",
            self.Status.CANCELLED: "neutral",
            self.Status.SKIPPED: "neutral",
        }.get(self.status, "neutral")

    @property
    def duration_seconds(self) -> int | None:
        if self.started_at and self.finished_at:
            return max(0, int((self.finished_at - self.started_at).total_seconds()))
        return None

    @property
    def duration_display(self) -> str:
        seconds = self.duration_seconds
        return "—" if seconds is None else f"{seconds}s"


class WorkflowLog(TenantModel):
    class Level(models.TextChoices):
        INFO = "info", "Info"
        WARNING = "warning", "Aviso"
        ERROR = "error", "Erro"

    execution = models.ForeignKey(
        WorkflowExecution, on_delete=models.CASCADE, related_name="logs"
    )
    node = models.ForeignKey(
        WorkflowNode,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="logs",
    )
    level = models.CharField(max_length=10, choices=Level.choices, default=Level.INFO)
    message = models.TextField()
    data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["tenant", "execution", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"[{self.level}] {self.message[:80]}"

    @property
    def level_variant(self) -> str:
        return {
            self.Level.INFO: "info",
            self.Level.WARNING: "warning",
            self.Level.ERROR: "danger",
        }.get(self.level, "neutral")
