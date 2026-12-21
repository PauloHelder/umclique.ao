from uuid import uuid4

from django.conf import settings
from django.db import models

from apps.tenants.models import TenantModel


class Segment(TenantModel):
    """Segmento dinamico, calculado a partir dos campos autorizados do CRM."""

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    filters = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="marketing_segments_created",
    )

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="marketing_segment_tenant_name_uniq"
            )
        ]

    def __str__(self):
        return self.name


class MarketingList(TenantModel):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return self.name


class MarketingListMember(TenantModel):
    marketing_list = models.ForeignKey(MarketingList, on_delete=models.CASCADE, related_name="members")
    contact = models.ForeignKey("crm.Contact", on_delete=models.CASCADE, related_name="marketing_memberships")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("marketing_list", "contact")]
        ordering = ["id"]


class ContactConsent(TenantModel):
    class Status(models.TextChoices):
        OPTED_IN = "opted_in", "Opt-in"
        OPTED_OUT = "opted_out", "Opt-out"

    contact = models.ForeignKey("crm.Contact", on_delete=models.CASCADE, related_name="consents")
    channel = models.CharField(max_length=30, default="whatsapp")
    # Opt-in nunca e presumido: ausencia de consentimento significa nao enviar.
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPTED_OUT)
    source = models.CharField(max_length=40, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-id"]
        indexes = [models.Index(fields=["tenant", "contact", "channel"])]


class Campaign(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        SCHEDULED = "scheduled", "Agendada"
        SENDING = "sending", "A enviar"
        SENT = "sent", "Enviada"
        FAILED = "failed", "Falhou"
        CANCELLED = "cancelled", "Cancelada"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    name = models.CharField(max_length=120)
    channel = models.CharField(max_length=30, default="whatsapp")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    subject = models.CharField(max_length=200, blank=True)
    content = models.TextField(blank=True)
    template_name = models.CharField(max_length=120, blank=True)
    template_language = models.CharField(max_length=10, blank=True)
    template_variables = models.JSONField(default=dict, blank=True)
    scheduled_at = models.DateTimeField(blank=True, null=True)
    sent_at = models.DateTimeField(blank=True, null=True)
    segment = models.ForeignKey(
        Segment,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="campaigns",
    )
    marketing_list = models.ForeignKey(MarketingList, on_delete=models.SET_NULL, blank=True, null=True, related_name="campaigns")
    whatsapp_channel = models.ForeignKey(
        "whatsapp.Channel",
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="marketing_campaigns",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name="campaigns_created")

    class Meta:
        ordering = ["-created_at", "-id"]


class CampaignRecipient(TenantModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        DISPATCHING = "dispatching", "A processar"
        QUEUED = "queued", "Em fila"
        SENT = "sent", "Enviado"
        DELIVERED = "delivered", "Entregue"
        READ = "read", "Lido"
        FAILED = "failed", "Falhou"
        SKIPPED_OPTED_OUT = "skipped_opted_out", "Ignorado (opt-out)"
        SKIPPED_NO_CONSENT = "skipped_no_consent", "Ignorado (sem consentimento)"

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="recipients")
    contact = models.ForeignKey("crm.Contact", on_delete=models.CASCADE, related_name="campaign_recipients")
    message = models.ForeignKey(
        "whatsapp.Message",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="campaign_recipients",
    )
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.PENDING)
    reason = models.CharField(max_length=255, blank=True)
    sent_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        unique_together = [("campaign", "contact")]
        ordering = ["id"]


class CampaignEvent(TenantModel):
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="events")
    recipient = models.ForeignKey(CampaignRecipient, on_delete=models.CASCADE, blank=True, null=True, related_name="events")
    event_type = models.CharField(max_length=40)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class ContentItem(TenantModel):
    class Status(models.TextChoices):
        IDEA = "idea", "Ideia"
        DRAFT = "draft", "Rascunho"
        SCHEDULED = "scheduled", "Agendado"
        PUBLISHED = "published", "Publicado"

    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    channel = models.CharField(max_length=30, default="whatsapp")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IDEA)
    scheduled_for = models.DateTimeField(blank=True, null=True)
    published_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["-scheduled_for", "-created_at"]
