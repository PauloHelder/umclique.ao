"""Notificações in-app (DATABASE_DESIGN.md §10). Pertencem a um utilizador dentro de um tenant."""

from django.conf import settings
from django.db import models

from apps.tenants.models import TenantModel


class Notification(TenantModel):
    """`link` é sempre uma rota interna (começa por `/`); o serviço `notify` valida-o."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    type = models.CharField(max_length=40)  # ex.: membership.added
    title = models.CharField(max_length=120)
    body = models.TextField(blank=True)
    link = models.CharField(max_length=255, blank=True)
    read_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["tenant", "user", "read_at"]),
            models.Index(fields=["user", "created_at"]),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def is_read(self) -> bool:
        return self.read_at is not None
