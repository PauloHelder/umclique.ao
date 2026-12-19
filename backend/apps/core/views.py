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

from apps.organizations.mixins import MembershipRequiredMixin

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


class HomeView(MembershipRequiredMixin, TemplateView):
    """Página inicial da área da organização. O dashboard chega na Sprint 03."""

    template_name = "core/home.html"
