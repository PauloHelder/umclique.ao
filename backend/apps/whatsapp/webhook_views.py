"""Webhooks públicos Meta WhatsApp Cloud API e Evolution API (API_SPECIFICATION.md §2)."""

import hmac
import json
import logging

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from . import services
from .models import WebhookEvent
from .providers import EvolutionProvider, MetaCloudProvider

logger = logging.getLogger(__name__)

MAX_PAYLOAD_BYTES = 1_000_000


def _raw_payload(request):
    """Devolve `(dict|None, raw_text)`; nunca levanta excepção por JSON inválido."""
    raw = request.body or b""
    text = raw.decode("utf-8", errors="replace")
    if len(raw) > MAX_PAYLOAD_BYTES:
        return None, text[:2000]
    if not text.strip():
        return None, text
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None, text[:5000]
    if not isinstance(data, dict):
        return None, text[:5000]
    return data, text


@csrf_exempt
@require_http_methods(["GET", "POST"])
def meta_webhook(request):
    """`GET` — verificação inicial; `POST` — eventos de mensagens/estados/templates."""
    if request.method == "GET":
        mode = request.GET.get("hub.mode", "")
        token = request.GET.get("hub.verify_token", "")
        challenge = request.GET.get("hub.challenge", "")
        expected = getattr(settings, "META_WEBHOOK_VERIFY_TOKEN", "") or ""
        if (
            mode == "subscribe"
            and expected
            and token
            and hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))
            and challenge
        ):
            return HttpResponse(challenge, content_type="text/plain")
        return HttpResponse("Forbidden", status=403, content_type="text/plain")

    provider = MetaCloudProvider()
    if len(request.body or b"") > MAX_PAYLOAD_BYTES:
        return JsonResponse({"error": "payload_too_large"}, status=413)
    # Por omissão a assinatura usa META_APP_SECRET; se não estiver definido, aceita-se o
    # segredo próprio do canal (resolvido a partir do payload ainda não confiável — só
    # serve para seleccionar o segredo; a assinatura continua a ser obrigatória).
    account = None
    if not getattr(settings, "META_APP_SECRET", ""):
        candidate, _candidate_text = _raw_payload(request)
        if candidate is not None:
            account = services.resolve_account_for_payload(
                WebhookEvent.Provider.META_WHATSAPP, candidate
            )
    if not provider.verify_webhook(
        raw_body=request.body, headers=request.headers, query=request.GET, account=account
    ):
        payload, _text = _raw_payload(request)
        services.record_rejected_webhook(
            provider_key=WebhookEvent.Provider.META_WHATSAPP,
            payload=payload if payload is not None else {"raw": _text},
            error_message="Assinatura X-Hub-Signature-256 inválida.",
        )
        return JsonResponse({"error": "invalid_signature"}, status=401)

    payload, _text = _raw_payload(request)
    if payload is None:
        return JsonResponse({"error": "invalid_payload"}, status=400)
    parsed = provider.process_webhook(payload)
    account = services.resolve_account_for_payload(WebhookEvent.Provider.META_WHATSAPP, payload)
    event, created = services.record_webhook_event(
        provider_key=WebhookEvent.Provider.META_WHATSAPP,
        event_id=parsed.event_id,
        event_type=parsed.event_type,
        payload=payload,
        account=account,
    )
    if not created:
        logger.info(
            "Webhook Meta duplicado ignorado: provider_event_id=%s", event.provider_event_id
        )
        return JsonResponse({"status": "duplicate", "process_status": "duplicate"})
    if account is None:
        services.enqueue_webhook_event(event)
        event.refresh_from_db()
        return JsonResponse({"status": event.process_status})
    services.enqueue_webhook_event(event)
    event.refresh_from_db()
    return JsonResponse({"status": event.process_status, "event_id": str(event.public_id)})


@csrf_exempt
@require_POST
def evolution_webhook(request):
    """`POST /webhooks/evolution/` — eventos Evolution API (token por canal)."""
    if len(request.body or b"") > MAX_PAYLOAD_BYTES:
        return JsonResponse({"error": "payload_too_large"}, status=413)
    payload, _text = _raw_payload(request)
    if payload is None:
        return JsonResponse({"error": "invalid_payload"}, status=400)
    provider = EvolutionProvider()
    account = services.resolve_account_for_payload(WebhookEvent.Provider.EVOLUTION_API, payload)
    if not provider.verify_webhook(
        raw_body=request.body,
        headers=request.headers,
        query=request.GET,
        account=account,
    ):
        services.record_rejected_webhook(
            provider_key=WebhookEvent.Provider.EVOLUTION_API,
            payload=payload,
            error_message="Token de webhook Evolution inválido.",
        )
        return JsonResponse({"error": "invalid_token"}, status=401)

    parsed = provider.process_webhook(payload)
    event, created = services.record_webhook_event(
        provider_key=WebhookEvent.Provider.EVOLUTION_API,
        event_id=parsed.event_id,
        event_type=parsed.event_type,
        payload=payload,
        account=account,
    )
    if not created:
        logger.info(
            "Webhook Evolution duplicado ignorado: provider_event_id=%s", event.provider_event_id
        )
        return JsonResponse({"status": "duplicate", "process_status": "duplicate"})
    services.enqueue_webhook_event(event)
    event.refresh_from_db()
    if account is None:
        return JsonResponse({"status": event.process_status})
    return JsonResponse({"status": event.process_status, "event_id": str(event.public_id)})
