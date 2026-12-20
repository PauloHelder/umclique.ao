"""Verificação de estado dos serviços (API_SPECIFICATION.md §2.4) e entrada da aplicação.

- `down`      → base de dados ou Redis indisponíveis (HTTP 503)
- `degraded`  → core operacional, worker Celery sem resposta (HTTP 200)
- `ok`        → tudo operacional (HTTP 200)
"""

import logging

from django.core.cache import cache
from django.db import connections
from django.http import HttpRequest, JsonResponse
from django.views.generic import TemplateView

from apps.crm.models import Contact
from apps.crm.services import scoped_contacts
from apps.notifications.services import recent_notifications, unread_count
from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission

logger = logging.getLogger(__name__)


def _check_db() -> str:
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
        return "ok"
    except Exception:
        logger.exception("Health check: base de dados indisponível")
        return "down"


def _check_redis() -> str:
    try:
        cache.set("health:ping", "ok", timeout=10)
        return "ok" if cache.get("health:ping") == "ok" else "down"
    except Exception:
        logger.exception("Health check: Redis indisponível")
        return "down"


def _check_celery() -> str:
    try:
        from config.celery import app

        workers = app.control.inspect(timeout=0.5).ping()
        return "ok" if workers else "down"
    except Exception:
        logger.warning("Health check: worker Celery sem resposta", exc_info=True)
        return "down"


def health(request: HttpRequest) -> JsonResponse:
    db = _check_db()
    redis = _check_redis()
    celery = _check_celery()

    if db != "ok" or redis != "ok":
        status, code = "down", 503
    elif celery != "ok":
        status, code = "degraded", 200
    else:
        status, code = "ok", 200

    return JsonResponse({"status": status, "db": db, "redis": redis, "celery": celery}, status=code)


class HomeView(TenantPermissionRequiredMixin, TemplateView):
    """Dashboard inicial. Só mostra números reais da organização activa — nunca dados fictícios."""

    template_name = "core/home.html"
    permission_key = "analytics.dashboard"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user, membership = self.request.user, self.request.membership
        show_members = has_permission(user, "members.view", membership)
        show_contacts = has_permission(user, "contacts.view", membership)
        memberships = Membership.objects.all()
        is_agent = (
            membership is not None
            and membership.role is not None
            and membership.role.key == "agent"
            and not user.is_platform_admin
        )
        context.update(
            organization=self.request.organization,
            show_members=show_members,
            show_contacts=show_contacts,
            contact_count=scoped_contacts(Contact.objects.all(), user, membership).count()
            if show_contacts
            else 0,
            contacts_period="Atribuídos a ti" if is_agent else "Na organização",
            active_members=memberships.filter(status=Membership.Status.ACTIVE).count()
            if show_members
            else 0,
            invited_members=memberships.filter(status=Membership.Status.INVITED).count()
            if show_members
            else 0,
            can_view_organization=has_permission(user, "tenant.view", membership),
            unread_count=unread_count(user),
            recent_notifications=recent_notifications(user),
        )
        return context
