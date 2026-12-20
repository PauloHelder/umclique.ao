"""Adaptador Meta WhatsApp Cloud API (PRD Módulo 04)."""

import hashlib
import hmac

from django.conf import settings

from . import http
from .base import (
    AccountSyncResult,
    AccountUpdate,
    InboundMessage,
    OutboundMessage,
    ParsedWebhook,
    ProviderRequestError,
    ProviderUnsupportedError,
    SendResult,
    StatusUpdate,
    TemplateData,
    TemplateUpdate,
    WhatsAppProvider,
    compute_event_id,
    event_type_for,
    extract_variables,
    header_value,
    parse_timestamp,
)

TEMPLATE_STATUS_MAP = {
    "APPROVED": "APPROVED",
    "REJECTED": "REJECTED",
    "PAUSED": "PAUSED",
    "PENDING": "PENDING",
    "DISABLED": "DEPRECATED",
    "DEPRECATED": "DEPRECATED",
    "LIMIT_EXCEEDED": "PAUSED",
    "FLAGGED": "PAUSED",
}
TEMPLATE_CATEGORIES = {"UTILITY", "MARKETING", "AUTHENTICATION"}


def _api_base(account) -> str:
    version = ""
    config = account.provider_config if isinstance(account.provider_config, dict) else {}
    version = str(config.get("api_version") or getattr(settings, "META_GRAPH_API_VERSION", "v21.0"))
    return f"https://graph.facebook.com/{version}"


def _headers(account) -> dict:
    token = account.access_token
    if not token:
        raise ProviderRequestError("Token de acesso Meta não configurado.", code="no_token")
    return {"Authorization": f"Bearer {token}"}


def _parse_tier(value) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = str(value).strip().upper()
    if text.isdigit():
        return int(text)
    known = {
        "TIER_50": 50,
        "TIER_250": 250,
        "TIER_1K": 1000,
        "TIER_10K": 10000,
        "TIER_100K": 100000,
        "TIER_UNLIMITED": -1,
        "UNLIMITED": -1,
    }
    return known.get(text)


class MetaCloudProvider(WhatsAppProvider):
    key = "meta_cloud"

    # --- Envio ---

    def _build_payload(self, message: OutboundMessage) -> dict:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": message.to.lstrip("+"),
        }
        message_type = message.message_type
        if message_type == "text":
            payload.update(type="text", text={"body": message.body, "preview_url": False})
        elif message_type in ("image", "document", "audio", "video"):
            media = {}
            if message.media_url:
                media["link"] = message.media_url
            elif message.media_meta.get("id"):
                media["id"] = message.media_meta["id"]
            else:
                raise ProviderRequestError(
                    "É necessário um URL ou identificador de media.", code="invalid_media"
                )
            if message_type in ("image", "document", "video") and message.body:
                media["caption"] = message.body
            if message_type == "document" and message.media_meta.get("filename"):
                media["filename"] = message.media_meta["filename"]
            payload.update({message_type: media})
            payload["type"] = message_type
        elif message_type == "location":
            location = {
                key: message.media_meta[key]
                for key in ("latitude", "longitude", "name", "address")
                if message.media_meta.get(key) not in (None, "")
            }
            if "latitude" not in location or "longitude" not in location:
                raise ProviderRequestError(
                    "Localização sem latitude/longitude.", code="invalid_location"
                )
            payload.update(type="location", location=location)
        elif message_type == "template":
            if not message.template_name:
                raise ProviderRequestError("Template sem nome.", code="invalid_template")
            template = {
                "name": message.template_name,
                "language": {"code": message.template_language or "pt"},
            }
            variables = message.template_variables or {}
            if isinstance(variables, dict):
                ordered = sorted(
                    variables.items(),
                    key=lambda item: int(item[0]) if str(item[0]).isdigit() else 0,
                )
                parameters = [
                    {"type": "text", "text": str(value)}
                    for _, value in ordered
                    if value not in (None, "")
                ]
            elif isinstance(variables, list):
                parameters = [
                    {"type": "text", "text": str(value)}
                    for value in variables
                    if value not in (None, "")
                ]
            else:
                parameters = []
            if parameters:
                template["components"] = [{"type": "body", "parameters": parameters}]
            payload.update(type="template", template=template)
        elif message_type == "interactive":
            interactive = message.media_meta.get("payload") or message.media_meta
            if not isinstance(interactive, dict) or not interactive:
                raise ProviderRequestError(
                    "Mensagem interactiva sem conteúdo.", code="invalid_interactive"
                )
            payload.update(type="interactive", interactive=interactive)
        else:
            raise ProviderUnsupportedError(f"Tipo de mensagem não suportado: {message_type}.")
        return payload

    def send_message(
        self, account, message: OutboundMessage, *, timeout: int | None = None
    ) -> SendResult:
        if not account.phone_number_id:
            raise ProviderRequestError(
                "Conta Meta sem phone_number_id configurado.", code="missing_phone_number_id"
            )
        url = f"{_api_base(account)}/{account.phone_number_id}/messages"
        response = http.request_json(
            "POST",
            url,
            headers=_headers(account),
            json_body=self._build_payload(message),
            timeout=timeout,
        )
        data = response.data if isinstance(response.data, dict) else {}
        messages = data.get("messages")
        provider_id = ""
        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
            provider_id = str(messages[0].get("id") or "")
        if not provider_id:
            raise ProviderRequestError(
                "Resposta inválida do provedor Meta: mensagem sem id.", code="invalid_response"
            )
        return SendResult(provider_message_id=provider_id, status="sent", raw=data)

    # --- Conta e templates ---

    def sync_status(self, account) -> AccountSyncResult:
        if not account.phone_number_id:
            raise ProviderRequestError(
                "Conta Meta sem phone_number_id configurado.", code="missing_phone_number_id"
            )
        url = f"{_api_base(account)}/{account.phone_number_id}"
        response = http.request_json(
            "GET",
            url,
            headers=_headers(account),
            params={
                "fields": ("display_phone_number,verified_name,quality_rating,messaging_limit_tier")
            },
        )
        data = response.data if isinstance(response.data, dict) else {}
        return AccountSyncResult(
            status="connected",
            display_phone=str(data.get("display_phone_number") or ""),
            business_name=str(data.get("verified_name") or ""),
            quality_rating=str(data["quality_rating"]) if data.get("quality_rating") else None,
            messaging_limit_tier=_parse_tier(data.get("messaging_limit_tier")),
        )

    def list_templates(self, account) -> list[TemplateData]:
        if not account.waba_id:
            raise ProviderRequestError(
                "Conta Meta sem waba_id configurado.", code="missing_waba_id"
            )
        url = f"{_api_base(account)}/{account.waba_id}/message_templates"
        params = {
            "fields": "id,name,language,category,status,components,rejected_reason",
            "limit": 100,
        }
        templates: list[TemplateData] = []
        for _ in range(10):
            response = http.request_json("GET", url, headers=_headers(account), params=params)
            data = response.data if isinstance(response.data, dict) else {}
            for item in data.get("data") or []:
                parsed = self._parse_template(item)
                if parsed is not None:
                    templates.append(parsed)
            next_url = (data.get("paging") or {}).get("next")
            if not next_url:
                break
            url = str(next_url)
            params = None
        return templates

    @staticmethod
    def _parse_template(item: dict) -> TemplateData | None:
        if not isinstance(item, dict):
            return None
        meta_id = str(item.get("id") or "")
        name = str(item.get("name") or "")
        if not meta_id or not name:
            return None
        header = body = footer = ""
        for component in item.get("components") or []:
            if not isinstance(component, dict):
                continue
            kind = str(component.get("type") or "").upper()
            text = str(component.get("text") or "")
            if kind == "HEADER":
                header = text
            elif kind == "BODY":
                body = text
            elif kind == "FOOTER":
                footer = text
        category = str(item.get("category") or "UTILITY").upper()
        if category not in TEMPLATE_CATEGORIES:
            category = "UTILITY"
        status = str(item.get("status") or "PENDING").upper()
        if status not in TEMPLATE_STATUS_MAP:
            status = "PENDING"
        return TemplateData(
            meta_template_id=meta_id,
            name=name,
            language=str(item.get("language") or "pt"),
            category=category,
            status=TEMPLATE_STATUS_MAP.get(status, status),
            body=body,
            header=header,
            footer=footer,
            variables=extract_variables(body, header),
            rejected_reason=str(item.get("rejected_reason") or "")[:255],
        )

    # --- Webhook ---

    def account_lookup(self, payload: dict) -> dict:
        phone_number_id = ""
        waba_id = ""
        entries = payload.get("entry") if isinstance(payload, dict) else None
        if isinstance(entries, list):
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                if not waba_id and entry.get("id"):
                    waba_id = str(entry["id"])
                changes = entry.get("changes") or []
                if not isinstance(changes, list):
                    continue
                for change in changes:
                    if not isinstance(change, dict):
                        continue
                    value = change.get("value") or {}
                    if not isinstance(value, dict):
                        continue
                    metadata = value.get("metadata") or {}
                    if isinstance(metadata, dict) and metadata.get("phone_number_id"):
                        phone_number_id = str(metadata["phone_number_id"])
                    elif value.get("phone_number_id"):
                        phone_number_id = str(value["phone_number_id"])
                    if not waba_id and value.get("waba_id"):
                        waba_id = str(value["waba_id"])
        lookup = {}
        if phone_number_id:
            lookup["phone_number_id"] = phone_number_id
        if waba_id:
            lookup["waba_id"] = waba_id
        return lookup

    def verify_webhook(self, *, raw_body: bytes, headers, query, account=None) -> bool:
        secret = getattr(settings, "META_APP_SECRET", "") or ""
        if not secret and account is not None:
            secret = account.webhook_secret
        if not secret:
            return False
        provided = header_value(headers, "X-Hub-Signature-256")
        if not provided.startswith("sha256="):
            return False
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        provided_hex = provided[len("sha256=") :].lower().encode("ascii", "ignore").decode("ascii")
        return hmac.compare_digest(provided_hex, expected)

    def _parse_message(self, message: dict, contacts: dict[str, str]) -> InboundMessage | None:
        if not isinstance(message, dict):
            return None
        provider_id = str(message.get("id") or "")
        sender = str(message.get("from") or "")
        if not provider_id or not sender:
            return None
        raw_type = str(message.get("type") or "text").lower()
        body = ""
        media_url = ""
        media_meta: dict = {}
        if raw_type == "text":
            message_type = "text"
            body = str((message.get("text") or {}).get("body") or "")
        elif raw_type in ("image", "document", "audio", "video"):
            message_type = raw_type
            payload = message.get(raw_type) or {}
            media_meta = {"media_id": str(payload.get("id") or "")}
            if payload.get("mime_type"):
                media_meta["mime_type"] = payload["mime_type"]
            if payload.get("caption"):
                media_meta["caption"] = payload["caption"]
                body = str(payload["caption"])
            if payload.get("filename"):
                media_meta["filename"] = payload["filename"]
        elif raw_type == "location":
            message_type = "location"
            location = message.get("location") or {}
            media_meta = {
                key: location[key]
                for key in ("latitude", "longitude", "name", "address")
                if location.get(key) not in (None, "")
            }
            body = str(location.get("name") or location.get("address") or "")
        elif raw_type == "interactive":
            message_type = "interactive"
            interactive = message.get("interactive") or {}
            reply = interactive.get("button_reply") or interactive.get("list_reply") or {}
            media_meta = {
                "type": str(interactive.get("type") or ""),
                "id": str(reply.get("id") or ""),
                "title": str(reply.get("title") or ""),
            }
            body = str(reply.get("title") or "")
        elif raw_type == "button":
            message_type = "interactive"
            button = message.get("button") or {}
            media_meta = {
                "payload": str(button.get("payload") or ""),
                "text": str(button.get("text") or ""),
            }
            body = str(button.get("text") or "")
        else:
            message_type = "system"
            media_meta = {"provider_type": raw_type}
        return InboundMessage(
            provider_message_id=provider_id,
            from_phone=f"+{sender.lstrip('+')}",
            profile_name=contacts.get(sender, ""),
            message_type=message_type,
            body=body,
            media_url=media_url,
            media_meta=media_meta,
            timestamp=parse_timestamp(message.get("timestamp")),
            raw=message,
        )

    def process_webhook(self, payload: dict) -> ParsedWebhook:
        parsed = ParsedWebhook()
        candidates: list[str] = []
        entries = payload.get("entry") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for change in entry.get("changes") or []:
                if not isinstance(change, dict):
                    continue
                field = str(change.get("field") or "")
                value = change.get("value") or {}
                if not isinstance(value, dict):
                    continue
                metadata = value.get("metadata") or {}
                phone_number_id = str(
                    value.get("phone_number_id")
                    or (metadata.get("phone_number_id") if isinstance(metadata, dict) else "")
                    or ""
                )
                if field == "messages" or "messages" in value or "statuses" in value:
                    contacts = {}
                    for contact in value.get("contacts") or []:
                        if not isinstance(contact, dict):
                            continue
                        wa_id = str(contact.get("wa_id") or "")
                        profile = contact.get("profile") or {}
                        if wa_id:
                            contacts[wa_id] = str(profile.get("name") or "")
                    for item in value.get("messages") or []:
                        message = self._parse_message(item, contacts)
                        if message is None:
                            continue
                        parsed.messages.append(message)
                        candidates.append(f"msg:{message.provider_message_id}")
                    for item in value.get("statuses") or []:
                        if not isinstance(item, dict):
                            continue
                        provider_id = str(item.get("id") or "")
                        status = str(item.get("status") or "").lower()
                        if not provider_id or status not in (
                            "sent",
                            "delivered",
                            "read",
                            "failed",
                        ):
                            continue
                        error_code = ""
                        error_message = ""
                        errors = item.get("errors") or []
                        if errors and isinstance(errors[0], dict):
                            error = errors[0]
                            error_code = str(error.get("code") or "")
                            details = error.get("error_data") or {}
                            error_message = str(
                                error.get("title")
                                or error.get("message")
                                or (details.get("details") if isinstance(details, dict) else "")
                                or ""
                            )
                        parsed.statuses.append(
                            StatusUpdate(
                                provider_message_id=provider_id,
                                status=status,
                                timestamp=parse_timestamp(item.get("timestamp")),
                                error_code=error_code[:40],
                                error_message=error_message[:500],
                            )
                        )
                        candidates.append(
                            f"status:{provider_id}:{status}:{item.get('timestamp', '')}"
                        )
                elif field == "message_template_status_update":
                    meta_id = str(value.get("message_template_id") or value.get("id") or "")
                    if meta_id:
                        event = str(value.get("event") or "").upper()
                        status = TEMPLATE_STATUS_MAP.get(event, "PENDING")
                        parsed.template_updates.append(
                            TemplateUpdate(
                                meta_template_id=meta_id,
                                name=str(value.get("message_template_name") or ""),
                                language=str(value.get("message_template_language") or ""),
                                status=status,
                                rejected_reason=str(value.get("reason") or "")[:255],
                            )
                        )
                        candidates.append(f"template:{meta_id}:{status}:{value.get('event', '')}")
                elif field in (
                    "account_update",
                    "phone_number_quality_update",
                    "message_template_quality_update",
                ):
                    quality = value.get("quality_rating") or value.get("quality")
                    tier = _parse_tier(
                        value.get("messaging_limit_tier") or value.get("current_limit")
                    )
                    raw_event = str(value.get("event") or value.get("status") or "").upper()
                    status_map = {
                        "CONNECTED": "connected",
                        "UNFLAGGED": "connected",
                        "DISCONNECTED": "disconnected",
                        "FLAGGED": "degraded",
                        "RESTRICTED": "degraded",
                    }
                    status = status_map.get(raw_event)
                    if phone_number_id or quality or tier is not None or status:
                        parsed.account_update = AccountUpdate(
                            phone_number_id=phone_number_id,
                            quality_rating=str(quality) if quality else None,
                            messaging_limit_tier=tier,
                            status=status,
                            raw=value,
                        )
                        candidates.append(f"account:{phone_number_id}:{quality}:{tier}:{status}")
        parsed.event_type = event_type_for(parsed)
        parsed.event_id = compute_event_id(candidates, payload if isinstance(payload, dict) else {})
        return parsed


def parse_template_data(item: dict) -> TemplateData | None:  # pragma: no cover - compatibilidade
    return MetaCloudProvider._parse_template(item)
