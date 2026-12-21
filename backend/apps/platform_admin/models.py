from uuid import uuid4

from django.conf import settings
from django.db import models

from apps.core.models import TimestampedModel


class AuditLog(TimestampedModel):
    """Log/auditoria global de accoes administrativas da plataforma."""

    class ActorType(models.TextChoices):
        PLATFORM = "platform", "Plataforma"
        CUSTOMER_SUCCESS = "customer_success", "Customer Success"
        TENANT = "tenant", "Tenant"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name="platform_audit_logs")
    actor_type = models.CharField(max_length=20, choices=ActorType.choices, default=ActorType.PLATFORM)
    action = models.CharField(max_length=120)
    target_type = models.CharField(max_length=80, blank=True)
    target_id = models.CharField(max_length=80, blank=True)
    tenant = models.ForeignKey('tenants.Tenant', on_delete=models.SET_NULL, blank=True, null=True, related_name="audit_logs")
    organization = models.ForeignKey('organizations.Organization', on_delete=models.SET_NULL, blank=True, null=True, related_name="audit_logs")
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['action']),
            models.Index(fields=['target_type', 'target_id']),
            models.Index(fields=['tenant', 'created_at']),
        ]

    def __str__(self):
        return f"{self.action} {self.target_type}:{self.target_id}"
