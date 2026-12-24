"""Appointments & Scheduling (PRD Modulo 06 / DATABASE_DESIGN.md 6).

`Service`, `Professional`, `Availability`, `Appointment` e
`AppointmentStatusHistory`. A prevencao de conflitos para o mesmo profissional
e garantida tambem no banco por uma constraint de exclusao GiST.
"""

from uuid import uuid4

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Func, Q, Value

from apps.tenants.models import TenantModel


class Service(TenantModel):
    """Servico com duracao propria (em minutos) e preco opcional."""

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    duration_minutes = models.PositiveIntegerField(
        default=30, validators=[MinValueValidator(1), MaxValueValidator(24 * 60)]
    )
    price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    is_active = models.BooleanField(default=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "name", "id"]
        indexes = [
            models.Index(fields=["tenant", "is_active", "position"]),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def status_variant(self) -> str:
        return "success" if self.is_active else "neutral"


class Professional(TenantModel):
    """Profissional que presta servicos; pode ou nao estar ligado a um utilizador."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="professional_profiles",
    )
    full_name = models.CharField(max_length=120)
    specialty = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["full_name", "id"]
        indexes = [
            models.Index(fields=["tenant", "is_active"]),
        ]

    def __str__(self) -> str:
        return self.full_name

    @property
    def status_variant(self) -> str:
        return "success" if self.is_active else "neutral"


class Availability(TenantModel):
    """Regra semanal de disponibilidade (0=Segunda ... 6=Domingo) com validade opcional."""

    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Segunda-feira"
        TUESDAY = 1, "Terca-feira"
        WEDNESDAY = 2, "Quarta-feira"
        THURSDAY = 3, "Quinta-feira"
        FRIDAY = 4, "Sexta-feira"
        SATURDAY = 5, "Sabado"
        SUNDAY = 6, "Domingo"

    professional = models.ForeignKey(
        Professional, on_delete=models.CASCADE, related_name="availabilities"
    )
    weekday = models.PositiveSmallIntegerField(
        choices=Weekday.choices, validators=[MinValueValidator(0), MaxValueValidator(6)]
    )
    start_time = models.TimeField()
    end_time = models.TimeField()
    valid_from = models.DateField(blank=True, null=True)
    valid_to = models.DateField(blank=True, null=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["professional__full_name", "weekday", "start_time", "id"]
        indexes = [
            models.Index(fields=["tenant", "professional", "weekday"]),
        ]

    def __str__(self) -> str:
        return (
            f"{self.professional}: {self.get_weekday_display()} "
            f"{self.start_time:%H:%M}-{self.end_time:%H:%M}"
        )

    @property
    def status_variant(self) -> str:
        return "success" if self.is_active else "neutral"

    def covers(self, local_start, local_end) -> bool:
        """Indica se a regra cobre o intervalo local (mesmo dia, dentro da validade)."""
        if not self.is_active or self.weekday != local_start.weekday():
            return False
        day = local_start.date()
        if local_end.date() != day:
            return False
        if self.valid_from and day < self.valid_from:
            return False
        if self.valid_to and day > self.valid_to:
            return False
        return (
            self.start_time <= local_start.time() and local_end.time() <= self.end_time
        )


class Appointment(TenantModel):
    """Marcacao de um contacto com um profissional para um servico."""

    class Status(models.TextChoices):
        REQUESTED = "requested", "Solicitada"
        CONFIRMED = "confirmed", "Confirmada"
        RESCHEDULED = "rescheduled", "Remarcada"
        CANCELLED = "cancelled", "Cancelada"
        COMPLETED = "completed", "Concluida"
        NO_SHOW = "no_show", "Nao compareceu"

    class Origin(models.TextChoices):
        AGENDA = "agenda", "Agenda (equipa)"
        WHATSAPP_AI = "whatsapp_ai", "WhatsApp · Agente IA"
        WHATSAPP_HUMAN = "whatsapp_human", "WhatsApp · Atendente"
        AUTOMATION = "automation", "Automação"
        API = "api", "API"

    class SyncStatus(models.TextChoices):
        NOT_REQUIRED = "not_required", "Sem Google Calendar"
        PENDING = "pending", "Sincronização pendente"
        SYNCED = "synced", "Sincronizada"
        FAILED = "failed", "Falha na sincronização"

    ACTIVE_STATUSES = (Status.REQUESTED, Status.CONFIRMED, Status.RESCHEDULED)

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    contact = models.ForeignKey(
        "crm.Contact", on_delete=models.CASCADE, related_name="appointments"
    )
    professional = models.ForeignKey(
        Professional, on_delete=models.PROTECT, related_name="appointments"
    )
    service = models.ForeignKey(
        Service, on_delete=models.PROTECT, related_name="appointments"
    )
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.REQUESTED
    )
    # Notas administrativas (nunca dados clinicos - PRD Modulo 06).
    notes = models.TextField(
        blank=True,
        help_text="Notas administrativas. Nunca guardar dados clinicos.",
    )
    origin = models.CharField(
        max_length=20, choices=Origin.choices, default=Origin.AGENDA
    )
    cancelled_reason = models.CharField(max_length=255, blank=True)
    reminder_sent_at = models.DateTimeField(blank=True, null=True)
    # Sincronizacao com Google Calendar (o UmClique continua a ser a fonte de verdade).
    google_event_id = models.CharField(max_length=200, blank=True)
    google_synced_calendar_ids = models.JSONField(default=list, blank=True)
    sync_status = models.CharField(
        max_length=20, choices=SyncStatus.choices, default=SyncStatus.NOT_REQUIRED
    )
    sync_pending_confirmation = models.BooleanField(default=False)
    sync_token = models.CharField(max_length=64, blank=True)
    sync_attempts = models.PositiveIntegerField(default=0)
    sync_last_attempt_at = models.DateTimeField(blank=True, null=True)
    sync_last_success_at = models.DateTimeField(blank=True, null=True)
    sync_last_error = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="created_appointments",
    )

    class Meta:
        ordering = ["start_at", "id"]
        constraints = [
            ExclusionConstraint(
                name="appointment_no_overlap_professional",
                expressions=[
                    ("professional", "="),
                    (
                        Func(
                            F("start_at"),
                            F("end_at"),
                            Value("[)"),
                            function="tstzrange",
                            output_field=DateTimeRangeField(),
                        ),
                        "&&",
                    ),
                ],
                condition=Q(status__in=["requested", "confirmed", "rescheduled"]),
                violation_error_message=(
                    "Ja existe uma marcacao neste horario para este profissional."
                ),
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "start_at"]),
            models.Index(fields=["tenant", "professional", "start_at"]),
            models.Index(fields=["tenant", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.contact} - {self.service} ({self.start_at:%d/%m/%Y %H:%M})"

    @property
    def status_variant(self) -> str:
        return {
            self.Status.REQUESTED: "warning",
            self.Status.CONFIRMED: "success",
            self.Status.RESCHEDULED: "info",
            self.Status.CANCELLED: "danger",
            self.Status.COMPLETED: "success",
            self.Status.NO_SHOW: "danger",
        }.get(self.status, "neutral")

    @property
    def is_active(self) -> bool:
        return self.status in self.ACTIVE_STATUSES

    @property
    def can_confirm(self) -> bool:
        return self.status in (self.Status.REQUESTED, self.Status.RESCHEDULED)

    @property
    def can_reschedule(self) -> bool:
        return self.status in self.ACTIVE_STATUSES

    @property
    def can_cancel(self) -> bool:
        return self.status in self.ACTIVE_STATUSES

    @property
    def can_complete(self) -> bool:
        return self.status in self.ACTIVE_STATUSES

    @property
    def can_no_show(self) -> bool:
        return self.status in self.ACTIVE_STATUSES

    @property
    def duration_minutes(self) -> int:
        return max(0, int((self.end_at - self.start_at).total_seconds() // 60))

    @property
    def origin_variant(self) -> str:
        return {
            self.Origin.WHATSAPP_AI: "info",
            self.Origin.WHATSAPP_HUMAN: "success",
            self.Origin.AUTOMATION: "warning",
            self.Origin.API: "neutral",
        }.get(self.origin, "neutral")

    @property
    def sync_status_variant(self) -> str:
        return {
            self.SyncStatus.SYNCED: "success",
            self.SyncStatus.PENDING: "warning",
            self.SyncStatus.FAILED: "danger",
        }.get(self.sync_status, "neutral")

    @property
    def is_google_sync_pending(self) -> bool:
        return self.sync_status in (self.SyncStatus.PENDING, self.SyncStatus.FAILED)

    @property
    def can_retry_google_sync(self) -> bool:
        return self.sync_status == self.SyncStatus.FAILED and (
            self.status in self.ACTIVE_STATUSES or self.status == self.Status.CANCELLED
        )


class AppointmentStatusHistory(TenantModel):
    """Historico de alteracoes de estado de uma marcacao (registar alteracoes)."""

    appointment = models.ForeignKey(
        Appointment, on_delete=models.CASCADE, related_name="status_history"
    )
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="appointment_status_changes",
    )
    reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["tenant", "appointment", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.from_status or '-'} -> {self.to_status}"


class GoogleCalendarConnection(TenantModel):
    """Ligação OAuth 2.0 ao Google Calendar, uma por organização.

    Tokens são guardados cifrados (`apps.whatsapp.crypto`) e nunca são expostos
    à interface, ao agente de IA ou aos logs.
    """

    class Status(models.TextChoices):
        CONNECTED = "connected", "Ligado"
        EXPIRED = "expired", "Credencial expirada"
        ERROR = "error", "Erro de ligação"
        DISCONNECTED = "disconnected", "Desligado"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    google_account_email = models.EmailField(blank=True)
    access_token_encrypted = models.TextField(blank=True)
    refresh_token_encrypted = models.TextField(blank=True)
    token_expires_at = models.DateTimeField(blank=True, null=True)
    scopes = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.DISCONNECTED
    )
    last_success_at = models.DateTimeField(blank=True, null=True)
    last_error = models.TextField(blank=True)
    connected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="google_calendar_connections",
    )
    # Apenas para o adaptador simulado em testes/desenvolvimento.
    simulated_events = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["tenant_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant"], name="appointments_google_connection_tenant_uniq"
            )
        ]

    def __str__(self) -> str:
        return f"Google Calendar ({self.get_status_display()})"

    @property
    def access_token(self) -> str:
        from apps.whatsapp.crypto import decrypt_value

        return decrypt_value(self.access_token_encrypted)

    @access_token.setter
    def access_token(self, value: str) -> None:
        from apps.whatsapp.crypto import encrypt_value

        self.access_token_encrypted = encrypt_value(value or "")

    @property
    def refresh_token(self) -> str:
        from apps.whatsapp.crypto import decrypt_value

        return decrypt_value(self.refresh_token_encrypted)

    @refresh_token.setter
    def refresh_token(self, value: str) -> None:
        from apps.whatsapp.crypto import encrypt_value

        self.refresh_token_encrypted = encrypt_value(value or "")

    @property
    def has_credentials(self) -> bool:
        return bool(self.access_token_encrypted or self.refresh_token_encrypted)

    @property
    def status_variant(self) -> str:
        return {
            self.Status.CONNECTED: "success",
            self.Status.EXPIRED: "warning",
            self.Status.ERROR: "danger",
            self.Status.DISCONNECTED: "neutral",
        }.get(self.status, "neutral")


class ProfessionalCalendar(TenantModel):
    """Associação explícita entre um profissional/recurso e um calendário Google autorizado."""

    connection = models.ForeignKey(
        GoogleCalendarConnection,
        on_delete=models.CASCADE,
        related_name="calendars",
    )
    professional = models.ForeignKey(
        Professional, on_delete=models.CASCADE, related_name="google_calendars"
    )
    google_calendar_id = models.CharField(max_length=300)
    summary = models.CharField(max_length=200, blank=True)
    timezone = models.CharField(max_length=80, blank=True)
    access_role = models.CharField(max_length=40, blank=True)
    is_active = models.BooleanField(default=True)
    # Intervalos ocupados externos usados apenas pelo adaptador simulado.
    simulated_busy = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["professional__full_name", "summary", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "professional", "google_calendar_id"],
                name="appointments_professional_calendar_uniq",
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "professional", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"{self.professional}: {self.summary or self.google_calendar_id}"

    @property
    def can_write(self) -> bool:
        return self.access_role in ("owner", "writer")

    @property
    def status_variant(self) -> str:
        return "success" if self.is_active and self.can_write else "warning"
