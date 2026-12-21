from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimestampedModel
from apps.tenants.models import TenantModel


class Plan(TimestampedModel):
    """Plano global (sem tenant)."""

    class BillingCycle(models.TextChoices):
        MONTHLY = "monthly", "Mensal"
        ANNUAL = "annual", "Anual"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=80, unique=True)
    description = models.TextField(blank=True)
    price_monthly = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    price_annual = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    currency = models.CharField(max_length=3, default="AOA")
    trial_days = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    is_public = models.BooleanField(default=True)
    # Limites e funcionalidades (controlados por serviços)
    limits = models.JSONField(default=dict, blank=True)  # ex: {"max_users": 5, "max_contacts": 1000}
    features = models.JSONField(default=dict, blank=True)  # ex: {"whatsapp": true, "ai": false}

    class Meta:
        ordering = ["price_monthly", "name"]

    def __str__(self):
        return self.name

    def price_for_cycle(self, cycle: str) -> Decimal:
        return self.price_annual if cycle == Subscription.BillingCycle.ANNUAL else self.price_monthly


class Subscription(TenantModel):
    class Status(models.TextChoices):
        TRIALING = "trialing", "Em teste"
        ACTIVE = "active", "Activa"
        PAST_DUE = "past_due", "Em incumprimento"
        SUSPENDED = "suspended", "Suspensa"
        CANCELLED = "cancelled", "Cancelada"

    class ActivationMode(models.TextChoices):
        GATEWAY = "gateway", "Gateway"
        MANUAL = "manual", "Manual"

    class BillingCycle(models.TextChoices):
        MONTHLY = "monthly", "Mensal"
        ANNUAL = "annual", "Anual"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.CASCADE, related_name="subscriptions")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.TRIALING)
    activation_mode = models.CharField(max_length=20, choices=ActivationMode.choices, default=ActivationMode.MANUAL)
    billing_cycle = models.CharField(max_length=10, choices=BillingCycle.choices, default=BillingCycle.MONTHLY)
    trial_ends_at = models.DateTimeField(blank=True, null=True)
    current_period_start = models.DateTimeField()
    current_period_end = models.DateTimeField()
    cancel_at = models.DateTimeField(blank=True, null=True)
    past_due_at = models.DateTimeField(blank=True, null=True)
    suspended_at = models.DateTimeField(blank=True, null=True)
    cancelled_at = models.DateTimeField(blank=True, null=True)
    cancelled_reason = models.CharField(max_length=200, blank=True)
    activated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name="activated_subscriptions")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["tenant", "status"])]
        constraints = [
            models.UniqueConstraint(fields=["organization"], condition=models.Q(status__in=["trialing", "active", "past_due"]), name="billing_one_current_subscription_per_org"),
        ]

    def __str__(self):
        return f"{self.organization_id} - {self.plan_id} ({self.status})"

    @property
    def is_current(self) -> bool:
        return self.status in {self.Status.TRIALING, self.Status.ACTIVE, self.Status.PAST_DUE}

    def is_expired(self, now=None) -> bool:
        now = now or timezone.now()
        return self.current_period_end < now


class Invoice(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        ISSUED = "issued", "Emitida"
        PAID = "paid", "Paga"
        VOID = "void", "Anulada"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="invoices")
    number = models.CharField(max_length=40)
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="AOA")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ISSUED)
    issued_at = models.DateTimeField(default=timezone.now)
    due_at = models.DateTimeField(blank=True, null=True)
    paid_at = models.DateTimeField(blank=True, null=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-issued_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["tenant", "number"], name="billing_invoice_number_tenant_uniq")]

    def __str__(self):
        return self.number


class Payment(TenantModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        CONFIRMED = "confirmed", "Confirmado"
        FAILED = "failed", "Falhou"
        REFUNDED = "refunded", "Reembolsado"

    class Method(models.TextChoices):
        MANUAL = "manual", "Manual"
        TRANSFER = "transfer", "Transferência"
        CASH = "cash", "Numerário"
        GATEWAY = "gateway", "Gateway"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="payments")
    invoice = models.ForeignKey(Invoice, on_delete=models.SET_NULL, blank=True, null=True, related_name="payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="AOA")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CONFIRMED)
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.MANUAL)
    reference = models.CharField(max_length=120, blank=True)
    paid_at = models.DateTimeField(blank=True, null=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name="recorded_payments")
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name="confirmed_billing_payments")

    class Meta:
        ordering = ["-paid_at", "-id"]
        indexes = [models.Index(fields=["tenant", "status"])]

    def __str__(self):
        return f"{self.amount} {self.currency} ({self.status})"


class BillingEvent(TenantModel):
    """Audit tenant-scoped de transicoes e operacoes de billing."""

    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.CASCADE,
        blank=True,
        null=True,
        related_name="billing_events",
    )
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="billing_events",
    )
    payment = models.ForeignKey(
        Payment,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="billing_events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="billing_events",
    )
    action = models.CharField(max_length=80)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["tenant", "action", "created_at"])]

