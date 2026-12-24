"""Cliente mínimo da Google Calendar API v3 (OAuth 2.0 + eventos + free/busy).

Sem dependências externas: usa `urllib` e JSON directo. Em testes/desenvolvimento
(`GOOGLE_CALENDAR_SIMULATE=True`) nenhuma chamada de rede é feita: os eventos e
intervalos ocupados são guardados no próprio tenant (campos `simulated_*`), o que
permite validar o contrato completo sem credenciais reais.

Regras de segurança:
- credenciais nunca são registadas em logs nem devolvidas em mensagens de erro;
- só se escreve em calendários associados explicitamente pelo profissional;
- o `eventId` é estável e determinístico por marcação (sem duplicados em retries).
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar"
_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
_API_BASE = "https://www.googleapis.com/calendar/v3"


class GoogleCalendarError(Exception):
    """Erro seguro e apresentável (nunca contém tokens nem corpo HTTP)."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class GoogleAuthExpiredError(GoogleCalendarError):
    pass


class GoogleCalendarUnavailableError(GoogleCalendarError):
    pass


def is_simulated() -> bool:
    return bool(getattr(settings, "GOOGLE_CALENDAR_SIMULATE", False))


def callback_url(request=None) -> str:
    configured = (getattr(settings, "GOOGLE_OAUTH_REDIRECT_URI", "") or "").strip()
    if configured:
        return configured
    path = reverse("appointments:google_oauth_callback")
    if request is not None:
        return request.build_absolute_uri(path)
    base = (getattr(settings, "PUBLIC_BASE_URL", "") or "http://localhost:8000").rstrip("/")
    return f"{base}{path}"


def build_authorization_url(*, state: str, request=None) -> str:
    redirect_uri = callback_url(request)
    if is_simulated():
        query = urllib.parse.urlencode({"code": "umclique-simulated-code", "state": state})
        return f"{redirect_uri}?{query}"
    params = {
        "client_id": getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", ""),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": CALENDAR_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _http_json(url: str, *, method: str = "GET", headers: dict | None = None, payload=None):
    data = None
    request_headers = {"Accept": "application/json", **(headers or {})}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    timeout = int(getattr(settings, "GOOGLE_CALENDAR_HTTP_TIMEOUT", 20))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise GoogleAuthExpiredError(
                "A autorização do Google Calendar expirou ou foi revogada."
            ) from None
        if exc.code == 404:
            error = GoogleCalendarError("Evento não encontrado no Google Calendar.")
            error.http_status = 404  # type: ignore[attr-defined]
            raise error from None
        if exc.code == 409:
            error = GoogleCalendarError("Evento já existe no Google Calendar.")
            error.http_status = 409  # type: ignore[attr-defined]
            raise error from None
        raise GoogleCalendarError(f"Google Calendar devolveu HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise GoogleCalendarUnavailableError(
            "Não foi possível contactar o Google Calendar."
        ) from exc


def _form_request(url: str, data: dict):
    body = urllib.parse.urlencode(data).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    timeout = int(getattr(settings, "GOOGLE_CALENDAR_HTTP_TIMEOUT", 20))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403):
            raise GoogleAuthExpiredError(
                "A autorização do Google Calendar expirou ou foi revogada."
            ) from None
        raise GoogleCalendarError(f"Google OAuth devolveu HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise GoogleCalendarUnavailableError(
            "Não foi possível contactar o Google OAuth."
        ) from exc


def exchange_code(*, code: str, redirect_uri: str) -> dict:
    code = (code or "").strip()
    if not code:
        raise GoogleCalendarError("Código de autorização Google inválido.")
    if is_simulated():
        return {
            "access_token": f"sim-access-{uuid.uuid4().hex}",
            "refresh_token": f"sim-refresh-{uuid.uuid4().hex}",
            "expires_in": 3600,
            "email": "calendar-demo@umclique.test",
            "scopes": CALENDAR_SCOPE,
        }
    result = _form_request(
        _TOKEN_URL,
        {
            "code": code,
            "client_id": getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", ""),
            "client_secret": getattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", ""),
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    access_token = str(result.get("access_token") or "")
    if not access_token:
        raise GoogleCalendarError("O Google não devolveu um token de acesso.")
    email = ""
    try:
        info = _http_json(
            _USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}
        )
        email = str(info.get("email") or "")
    except GoogleCalendarError:
        email = ""
    return {
        "access_token": access_token,
        "refresh_token": str(result.get("refresh_token") or ""),
        "expires_in": int(result.get("expires_in") or 3600),
        "email": email,
        "scopes": str(result.get("scope") or CALENDAR_SCOPE),
    }


def refresh_access_token(connection) -> None:
    if is_simulated():
        connection.access_token = f"sim-access-{uuid.uuid4().hex}"
        connection.token_expires_at = timezone.now() + timedelta(hours=1)
        return
    refresh_token = connection.refresh_token
    if not refresh_token:
        raise GoogleAuthExpiredError(
            "A ligação ao Google Calendar não tem token de renovação. Reautoriza."
        )
    result = _form_request(
        _TOKEN_URL,
        {
            "refresh_token": refresh_token,
            "client_id": getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", ""),
            "client_secret": getattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", ""),
            "grant_type": "refresh_token",
        },
    )
    access_token = str(result.get("access_token") or "")
    if not access_token:
        raise GoogleAuthExpiredError("O Google não renovou o token de acesso.")
    connection.access_token = access_token
    connection.token_expires_at = timezone.now() + timedelta(
        seconds=int(result.get("expires_in") or 3600)
    )


def _ensure_access_token(connection) -> str:
    token = connection.access_token
    if not token or (
        connection.token_expires_at is not None
        and connection.token_expires_at <= timezone.now() + timedelta(seconds=60)
    ):
        refresh_access_token(connection)
        connection.save(
            update_fields=[
                "access_token_encrypted",
                "token_expires_at",
                "updated_at",
            ]
        )
        token = connection.access_token
    if not token:
        raise GoogleAuthExpiredError("A ligação ao Google Calendar não está autenticada.")
    return token


def _auth_headers(connection) -> dict:
    return {"Authorization": f"Bearer {_ensure_access_token(connection)}"}


def _simulated_calendars(connection) -> list[dict]:
    return [
        {
            "id": "primary",
            "summary": "Calendário pessoal",
            "timezone": "Africa/Luanda",
            "access_role": "owner",
            "primary": True,
        },
        {
            "id": f"umclique-agenda-{connection.tenant_id}@group.calendar.google.com",
            "summary": "Agenda da organização",
            "timezone": "Africa/Luanda",
            "access_role": "writer",
            "primary": False,
        },
        {
            "id": "pt.ao#holiday@group.v.calendar.google.com",
            "summary": "Feriados (leitura)",
            "timezone": "Africa/Luanda",
            "access_role": "reader",
            "primary": False,
        },
    ]


def list_calendars(connection) -> list[dict]:
    if is_simulated():
        if not connection.has_credentials:
            raise GoogleAuthExpiredError("A ligação ao Google Calendar não está autenticada.")
        return _simulated_calendars(connection)
    result = _http_json(
        f"{_API_BASE}/users/me/calendarList?minAccessRole=reader",
        headers=_auth_headers(connection),
    )
    calendars = []
    for item in result.get("items") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        calendars.append(
            {
                "id": str(item["id"]),
                "summary": str(item.get("summaryOverride") or item.get("summary") or ""),
                "timezone": str(item.get("timeZone") or ""),
                "access_role": str(item.get("accessRole") or ""),
                "primary": bool(item.get("primary")),
            }
        )
    return calendars


def _parse_rfc3339(value: str):
    from django.utils.dateparse import parse_datetime

    parsed = parse_datetime(value or "")
    if parsed is None:
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def get_free_busy(*, connection, calendar_ids, time_min, time_max) -> dict[str, list[dict]]:
    ids = [str(item) for item in calendar_ids if str(item or "").strip()]
    if not ids:
        return {}
    if is_simulated():
        from .models import ProfessionalCalendar

        busy: dict[str, list[dict]] = {calendar_id: [] for calendar_id in ids}
        for event in (connection.simulated_events or {}).values():
            if not isinstance(event, dict):
                continue
            calendar_id = event.get("calendar_id")
            if calendar_id not in busy:
                continue
            start = _parse_rfc3339((event.get("event") or {}).get("start", {}).get("dateTime", ""))
            end = _parse_rfc3339((event.get("event") or {}).get("end", {}).get("dateTime", ""))
            if start and end and start < time_max and end > time_min:
                busy[calendar_id].append({"start": start, "end": end})
        for link in ProfessionalCalendar.objects.filter(
            tenant=connection.tenant, google_calendar_id__in=ids
        ):
            for interval in link.simulated_busy or []:
                if not isinstance(interval, dict):
                    continue
                start = _parse_rfc3339(str(interval.get("start") or ""))
                end = _parse_rfc3339(str(interval.get("end") or ""))
                if start and end and start < time_max and end > time_min:
                    busy.setdefault(link.google_calendar_id, []).append(
                        {"start": start, "end": end}
                    )
        return busy
    result = _http_json(
        f"{_API_BASE}/freeBusy",
        method="POST",
        headers=_auth_headers(connection),
        payload={
            "timeMin": time_min.isoformat(),
            "timeMax": time_max.isoformat(),
            "items": [{"id": calendar_id} for calendar_id in ids],
        },
    )
    calendars = result.get("calendars") or {}
    busy: dict[str, list[dict]] = {calendar_id: [] for calendar_id in ids}
    for calendar_id in ids:
        entry = calendars.get(calendar_id) or {}
        for interval in entry.get("busy") or []:
            start = _parse_rfc3339(str(interval.get("start") or ""))
            end = _parse_rfc3339(str(interval.get("end") or ""))
            if start and end:
                busy[calendar_id].append({"start": start, "end": end})
    return busy


def _event_slot_key(calendar_id: str, event_id: str) -> str:
    return f"{calendar_id}:{event_id}"


def _quote(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")


def upsert_event(*, connection, calendar_id: str, event_id: str, payload: dict) -> dict:
    """Cria ou actualiza um evento com id estável; idempotente em retries."""
    if is_simulated():
        if not connection.has_credentials:
            raise GoogleAuthExpiredError("A ligação ao Google Calendar não está autenticada.")
        events = dict(connection.simulated_events or {})
        events[_event_slot_key(calendar_id, event_id)] = {
            "calendar_id": calendar_id,
            "event_id": event_id,
            "event": payload,
        }
        connection.simulated_events = events
        connection.save(update_fields=["simulated_events", "updated_at"])
        return {"id": event_id}
    headers = _auth_headers(connection)
    body = {**payload, "id": event_id}
    calendar = _quote(calendar_id)
    try:
        return _http_json(
            f"{_API_BASE}/calendars/{calendar}/events",
            method="POST",
            headers=headers,
            payload=body,
        )
    except GoogleCalendarError as exc:
        status_code = getattr(exc, "http_status", None)
        if status_code == 409:
            # Já existe (retry): actualiza o mesmo evento em vez de duplicar.
            return _http_json(
                f"{_API_BASE}/calendars/{calendar}/events/{_quote(event_id)}",
                method="PATCH",
                headers=headers,
                payload=payload,
            )
        if status_code != 404:
            raise
    # 404 no POST não é esperado; tenta PATCH e, se não existir, insere.
    try:
        return _http_json(
            f"{_API_BASE}/calendars/{calendar}/events/{_quote(event_id)}",
            method="PATCH",
            headers=headers,
            payload=payload,
        )
    except GoogleCalendarError as exc:
        if getattr(exc, "http_status", None) != 404:
            raise
        fresh = {**payload, "id": event_id}
        return _http_json(
            f"{_API_BASE}/calendars/{calendar}/events",
            method="POST",
            headers=headers,
            payload=fresh,
        )


def delete_event(*, connection, calendar_id: str, event_id: str) -> None:
    if is_simulated():
        if not connection.has_credentials:
            raise GoogleAuthExpiredError("A ligação ao Google Calendar não está autenticada.")
        events = dict(connection.simulated_events or {})
        key = _event_slot_key(calendar_id, event_id)
        if key in events:
            events.pop(key, None)
            connection.simulated_events = events
            connection.save(update_fields=["simulated_events", "updated_at"])
        return
    calendar = _quote(calendar_id)
    try:
        _http_json(
            f"{_API_BASE}/calendars/{calendar}/events/{_quote(event_id)}",
            method="DELETE",
            headers=_auth_headers(connection),
        )
    except GoogleCalendarError as exc:
        if getattr(exc, "http_status", None) == 404:
            return
        raise


def revoke(connection) -> None:
    if is_simulated() or not connection.has_credentials:
        return
    token = connection.refresh_token or connection.access_token
    if not token:
        return
    request = urllib.request.Request(
        "https://oauth2.googleapis.com/revoke",
        data=urllib.parse.urlencode({"token": token}).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request, timeout=int(getattr(settings, "GOOGLE_CALENDAR_HTTP_TIMEOUT", 20))
        ):
            pass
    except (OSError, ValueError, urllib.error.URLError):
        logger.warning("Falha ao revogar token Google Calendar (tenant %s)", connection.tenant_id)


def event_id_for(appointment) -> str:
    """ID estável e determinístico (hex minúsculo permitido pelo Google)."""
    return f"umclique{appointment.public_id.hex}"


def event_payload_for(appointment) -> dict:
    """Payload mínimo (dados administrativos essenciais; sem notas nem telefone)."""
    tz = timezone.get_current_timezone()
    start = timezone.localtime(appointment.start_at, tz)
    end = timezone.localtime(appointment.end_at, tz)
    return {
        "summary": f"{appointment.service.name} — UmClique",
        "description": f"Marcacão UmClique · {appointment.professional.full_name}",
        "start": {"dateTime": start.isoformat(), "timeZone": str(tz)},
        "end": {"dateTime": end.isoformat(), "timeZone": str(tz)},
        "extendedProperties": {
            "private": {"umclique_appointment_id": str(appointment.public_id)}
        },
    }
