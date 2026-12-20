"""Endpoints internos do módulo WhatsApp (API_SPECIFICATION.md §2.1)."""

import logging

from rest_framework import status
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .models import WebhookEvent

logger = logging.getLogger("apps.whatsapp.audit")


class IsPlatformAdmin(BasePermission):
    """Apenas o superadministrador da plataforma (PRD 3.1)."""

    message = "Apenas o superadministrador da plataforma."

    def has_permission(self, request, view):
        return bool(
            request.user and request.user.is_authenticated and request.user.is_platform_admin
        )


class WebhookReprocessView(APIView):
    """Re-enfileira eventos de webhook em estado `failed` (superadmin, auditado)."""

    permission_classes = [IsAuthenticated, IsPlatformAdmin]

    def post(self, request):
        provider = str(request.data.get("provider") or "").strip()
        try:
            limit = int(request.data.get("limit") or 100)
        except (TypeError, ValueError):
            return Response(
                {
                    "error": {
                        "code": "validation_error",
                        "message": "`limit` inválido.",
                        "details": {},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        limit = max(1, min(limit, 500))
        queryset = WebhookEvent.objects.filter(
            process_status=WebhookEvent.ProcessStatus.FAILED
        ).order_by("received_at", "id")
        if provider:
            if provider not in WebhookEvent.Provider.values:
                return Response(
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Provedor inválido.",
                            "details": {},
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            queryset = queryset.filter(provider=provider)

        events = list(queryset[:limit])
        enqueued = 0
        skipped = 0
        event_ids: list[str] = []
        for event in events:
            if event.tenant_id is None:
                skipped += 1
                continue
            try:
                services.enqueue_webhook_event(event)
            except Exception:
                logger.exception("Falha ao re-enfileirar o webhook %s", event.pk)
                skipped += 1
                continue
            enqueued += 1
            event_ids.append(str(event.public_id))

        logger.info(
            "Auditoria: reprocessamento de webhooks por user_id=%s email=%s "
            "enfileirados=%s ignorados=%s provider=%s",
            request.user.pk,
            request.user.email,
            enqueued,
            skipped,
            provider or "todos",
        )
        statuses = list(
            WebhookEvent.objects.filter(public_id__in=event_ids).values_list(
                "process_status", flat=True
            )
        )
        return Response(
            {
                "enqueued": enqueued,
                "skipped": skipped,
                "event_ids": event_ids,
                "statuses": statuses,
            }
        )
