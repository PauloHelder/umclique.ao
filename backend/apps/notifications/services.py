"""Serviços de notificações. Toda a escrita recebe o tenant explícito (camada 3 — DATABASE_DESIGN.md §1.1)."""

from django.utils import timezone

from apps.tenants.context import get_current_tenant, tenant_context

from .models import Notification


def notify(*, tenant, user, type: str, title: str, body: str = "", link: str = "") -> Notification:
    if link and not (link.startswith("/") and not link.startswith("//")):
        raise ValueError(
            "A ligação de uma notificação tem de ser uma rota interna (começa por '/')."
        )
    with tenant_context(tenant):
        return Notification.objects.create(
            tenant=tenant, user=user, type=type, title=title, body=body, link=link
        )


def unread_count(user) -> int:
    if get_current_tenant() is None:
        return 0
    return Notification.objects.filter(user=user, read_at__isnull=True).count()


def recent_notifications(user, limit: int = 5):
    if get_current_tenant() is None:
        return Notification.objects.unscoped().none()
    return Notification.objects.filter(user=user)[:limit]


def mark_as_read(notification: Notification) -> Notification:
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at", "updated_at"])
    return notification


def mark_all_as_read(user) -> int:
    if get_current_tenant() is None:
        return 0
    return Notification.objects.filter(user=user, read_at__isnull=True).update(
        read_at=timezone.now()
    )
