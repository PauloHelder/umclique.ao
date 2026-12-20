"""Adaptador Evolution API (self-hosted, não oficial) — PRD Módulo 04."""

import hmac
import re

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
    WhatsAppProvider,
    compute_event_id,
    event_type_for,
    header_value,
    parse_timestamp,
)

EVOLUTION_PHONE_RE = re.compile(r"^\+?[1-9]\d{6,14}$")

STATUS_MAP = {
    "SERVER_ACK": "sent",
    "SENT": "sent",
    "DELIVERY_ACK": "delivered",
    "DELIVERED": "delivered",
    "READ": "read",
    "PLAYED": "read",
    "ERROR": "failed",
    "FAILED": "failed",
}

CONNECTION_STATE_MAP = {
    "open": "connected",
    "connected": "connected",
    "connecting": "pending",
    "qrcode": "pending",
    "pending": "pending",
    "close": "disconnected",
    "closed": "disconnected",
    "disconnected": "disconnected",
}


def _instance_name(account) -> str:
    name = (account.instance_name or "").strip()
    if not name:
        raise ProviderRequestError(
            "Conta Evolution sem instance_name configurado.", code="missing_instance_name"
        )
    return name


class EvolutionProvider(WhatsAppProvider):
    key = "evolution_api"

    # --- HTTP ---

    def _base_url(self, account) -> str:
        base_url = (account.base_url or getattr(settings, "EVOLUTION_API_URL", "") or "").strip()
        if not base_url:
            raise ProviderRequestError(
                "URL da Evolution API não configurada.", code="missing_base_url"
            )
        return base_url.rstrip("/")

    def _headers(self, account) -> dict:
        token = account.access_token or getattr(settings, "EVOLUTION_API_KEY", "")
        if not token:
            raise ProviderRequestError("Token da Evolution API não configurado.", code="no_token")
        return {"apikey": token}

    # --- Envio ---

    def send_message(
        self, account, message: OutboundMessage, *, timeout: int | None = None
    ) -> SendResult:
        base = self._base_url(account)
        instance = _instance_name(account)
        headers = self._headers(account)
        number = message.to.lstrip("+")
        media_meta = message.media_meta or {}
        message_type = message.message_type

        if message_type == "text":
            if not message.body.strip():
                raise ProviderRequestError("Mensagem de texto vazia.", code="invalid_message")
            endpoint = f"/message/sendText/{instance}"
            body = {"number": number, "text": message.body}
        elif message_type in ("image", "document", "video"):
            if not message.media_url:
                raise ProviderRequestError(
                    "É necessário um URL público de media.", code="invalid_media"
                )
            endpoint = f"/message/sendMedia/{instance}"
            body = {
                "number": number,
                "mediatype": message_type,
                "mimetype": media_meta.get("mime_type") or media_meta.get("mimetype") or "",
                "caption": message.body,
                "media": message.media_url,
            }
            if media_meta.get("filename"):
                body["fileName"] = media_meta["filename"]
        elif message_type == "audio":
            if not message.media_url:
                raise ProviderRequestError(
                    "É necessário um URL público de áudio.", code="invalid_media"
                )
            endpoint = f"/message/sendWhatsAppAudio/{instance}"
            body = {"number": number, "audio": message.media_url}
        elif message_type == "location":
            latitude = media_meta.get("latitude")
            longitude = media_meta.get("longitude")
            if latitude is None or longitude is None:
                raise ProviderRequestError(
                    "Localização sem latitude/longitude.", code="invalid_location"
                )
            endpoint = f"/message/sendLocation/{instance}"
            body = {
                "number": number,
                "latitude": latitude,
                "longitude": longitude,
                "name": media_meta.get("name") or "",
                "address": media_meta.get("address") or "",
            }
        elif message_type == "template":
            raise ProviderUnsupportedError(
                "A Evolution API não suporta templates oficiais da Meta. "
                "Usa um canal Meta WhatsApp Cloud para mensagens com template."
            )
        else:
            raise ProviderUnsupportedError(
                f"Tipo de mensagem não suportado pela Evolution API: {message_type}."
            )

        response = http.request_json(
            "POST", f"{base}{endpoint}", headers=headers, json_body=body, timeout=timeout
        )
        data = response.data if isinstance(response.data, dict) else {}
        key = data.get("key") if isinstance(data.get("key"), dict) else {}
        provider_id = str(key.get("id") or data.get("messageId") or data.get("id") or "")
        if not provider_id:
            raise ProviderRequestError(
                "Resposta inválida da Evolution API: mensagem sem id.", code="invalid_response"
            )
        return SendResult(provider_message_id=provider_id, status="sent", raw=data)

    # --- Conta e templates ---

    def sync_status(self, account) -> AccountSyncResult:
        base = self._base_url(account)
        instance = _instance_name(account)
        response = http.request_json(
            "GET",
            f"{base}/instance/connectionState/{instance}",
            headers=self._headers(account),
        )
        data = response.data if isinstance(response.data, dict) else {}
        nested = data.get("instance") if isinstance(data.get("instance"), dict) else {}
        raw_state = str(nested.get("state") or data.get("state") or "").lower()
        status = CONNECTION_STATE_MAP.get(raw_state, "pending")
        return AccountSyncResult(status=status)

    def list_templates(self, account) -> list:
        raise ProviderUnsupportedError("A Evolution API não suporta templates oficiais da Meta.")

    # --- Webhook ---

    def account_lookup(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            return {}
        raw = payload.get("instance")
        if isinstance(raw, dict):
            raw = raw.get("instanceName") or raw.get("name")
        raw = raw or payload.get("instanceName") or payload.get("instance_name")
        if not raw:
            return {}
        return {"instance_name": str(raw)}

    def verify_webhook(self, *, raw_body: bytes, headers, query, account=None) -> bool:
        expected = ""
        if account is not None:
            expected = account.webhook_secret
        if not expected:
            expected = getattr(settings, "EVOLUTION_API_KEY", "") or ""
        if not expected:
            return False

        candidates = [
            header_value(headers, "apikey"),
            header_value(headers, "x-evolution-token"),
            header_value(headers, "x-webhook-token"),
        ]
        authorization = header_value(headers, "authorization")
        if authorization.lower().startswith("bearer "):
            candidates.append(authorization[7:].strip())
        for key in ("token", "apikey"):
            value = ""
            try:
                value = str(query.get(key) or "")
            except AttributeError:
                value = ""
            if value:
                candidates.append(value)
        for candidate in candidates:
            if candidate and hmac.compare_digest(
                candidate.encode("utf-8"), expected.encode("utf-8")
            ):
                return True
        return False

    @staticmethod
    def _phone_from_jid(jid: str) -> str:
        number = str(jid or "").split("@", 1)[0]
        number = number.split(":", 1)[0]
        digits = "".join(char for char in number if char.isdigit())
        if not digits or not EVOLUTION_PHONE_RE.match(digits):
            return ""
        return f"+{digits}"

    def _parse_message(self, item: dict) -> InboundMessage | None:
        if not isinstance(item, dict):
            return None
        key = item.get("key") if isinstance(item.get("key"), dict) else {}
        provider_id = str(key.get("id") or item.get("id") or "")
        remote_jid = str(key.get("remoteJid") or "")
        if not provider_id or not remote_jid or "@g.us" in remote_jid:
            return None
        phone = self._phone_from_jid(remote_jid)
        if not phone:
            return None
        content = item.get("message") if isinstance(item.get("message"), dict) else {}
        message_type = "text"
        media_url = ""
        media_meta: dict = {}
        text = ""

        if "conversation" in content:
            text = str(content.get("conversation") or "")
        elif isinstance(content.get("extendedTextMessage"), dict):
            text = str(content["extendedTextMessage"].get("text") or "")
        elif isinstance(content.get("imageMessage"), dict):
            message_type = "image"
            part = content["imageMessage"]
            text = str(part.get("caption") or "")
            media_meta = {"mime_type": part.get("mimetype") or "", "caption": text}
            media_url = str(part.get("url") or "")
        elif isinstance(content.get("videoMessage"), dict):
            message_type = "video"
            part = content["videoMessage"]
            text = str(part.get("caption") or "")
            media_meta = {"mime_type": part.get("mimetype") or "", "caption": text}
            media_url = str(part.get("url") or "")
        elif isinstance(content.get("documentMessage"), dict):
            message_type = "document"
            part = content["documentMessage"]
            text = str(part.get("caption") or "")
            media_meta = {
                "mime_type": part.get("mimetype") or "",
                "filename": str(part.get("fileName") or ""),
                "caption": text,
            }
            media_url = str(part.get("url") or "")
        elif isinstance(content.get("audioMessage"), dict):
            message_type = "audio"
            part = content["audioMessage"]
            media_meta = {"mime_type": part.get("mimetype") or ""}
            media_url = str(part.get("url") or "")
        elif isinstance(content.get("locationMessage"), dict):
            message_type = "location"
            part = content["locationMessage"]
            media_meta = {
                key_name: part.get(key_name)
                for key_name in ("degreesLatitude", "degreesLongitude", "name", "address")
                if part.get(key_name) not in (None, "")
            }
            # Normaliza para o formato interno usado pelo serviço/adaptador Meta.
            media_meta["latitude"] = part.get("degreesLatitude")
            media_meta["longitude"] = part.get("degreesLongitude")
            text = str(part.get("name") or part.get("address") or "")
        elif isinstance(content.get("buttonsResponseMessage"), dict):
            message_type = "interactive"
            part = content["buttonsResponseMessage"]
            media_meta = {"id": str(part.get("selectedButtonId") or "")}
            text = str(part.get("selectedDisplayText") or "")
        elif isinstance(content.get("listResponseMessage"), dict):
            message_type = "interactive"
            part = content["listResponseMessage"]
            media_meta = {"id": str(part.get("selectedRowId") or "")}
            text = str(part.get("title") or "")
        elif content.get("protocolMessage") or content.get("reactionMessage"):
            return None
        else:
            message_type = "system"
            media_meta = {"provider_type": ",".join(sorted(content.keys()))[:120]}
        timestamp = parse_timestamp(item.get("messageTimestamp") or item.get("timestamp") or "")
        return InboundMessage(
            provider_message_id=provider_id,
            from_phone=phone,
            profile_name=str(item.get("pushName") or ""),
            message_type=message_type,
            body=text,
            media_url=media_url if media_url.startswith(("http://", "https://")) else "",
            media_meta=media_meta,
            timestamp=timestamp,
            raw=item,
        )

    def process_webhook(self, payload: dict) -> ParsedWebhook:
        parsed = ParsedWebhook()
        candidates: list[str] = []
        if not isinstance(payload, dict):
            return parsed
        raw_event = str(payload.get("event") or "").strip().lower()
        event = raw_event.replace("_", ".")
        data = payload.get("data")
        if isinstance(data, dict):
            items = [data]
        elif isinstance(data, list):
            items = [item for item in data if isinstance(item, dict)]
        else:
            items = []

        if event == "messages.upsert":
            for item in items:
                key = item.get("key") if isinstance(item.get("key"), dict) else {}
                if key.get("fromMe"):
                    continue  # eco das nossas mensagens; o envio já é registado localmente
                message = self._parse_message(item)
                if message is None:
                    continue
                parsed.messages.append(message)
                candidates.append(f"msg:{message.provider_message_id}")
        elif event == "messages.update":
            for item in items:
                key = item.get("key") if isinstance(item.get("key"), dict) else {}
                provider_id = str(key.get("id") or item.get("keyId") or item.get("messageId") or "")
                update = item.get("update") if isinstance(item.get("update"), dict) else {}
                raw_status = str(update.get("status") or item.get("status") or "").upper()
                status = STATUS_MAP.get(raw_status)
                if not provider_id or not status:
                    continue
                error_code = ""
                error_message = ""
                error = update.get("error") or item.get("error")
                if isinstance(error, dict):
                    error_code = str(error.get("code") or "")
                    error_message = str(error.get("message") or error.get("title") or "")
                elif error:
                    error_message = str(error)
                if status == "failed" and not error_message:
                    error_message = str(
                        update.get("statusReason") or item.get("statusReason") or ""
                    )
                parsed.statuses.append(
                    StatusUpdate(
                        provider_message_id=provider_id,
                        status=status,
                        timestamp=parse_timestamp(
                            update.get("timestamp") or item.get("timestamp") or ""
                        ),
                        error_code=error_code[:40],
                        error_message=error_message[:500],
                    )
                )
                candidates.append(f"status:{provider_id}:{status}")
        elif event == "connection.update":
            for item in items[:1]:
                raw_state = str(item.get("state") or item.get("status") or "").lower()
                status = CONNECTION_STATE_MAP.get(raw_state)
                if status:
                    parsed.account_update = AccountUpdate(status=status, raw=item)
                    candidates.append(f"account:{status}:{item.get('statusReason') or ''}")

        parsed.event_type = event_type_for(parsed)
        parsed.event_id = compute_event_id(candidates, payload)
        return parsed
