"""Ferramentas de negócio autorizadas dos agentes IA (marcações / disponibilidade).

Cada ferramenta devolve sempre um resultado real dos serviços de Appointments
(nunca uma confirmação inventada). Se a sincronização obrigatória com o Google
Calendar falhar, a marcação fica pendente e o agente transfere para humano.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.appointments import booking
from apps.appointments.models import Appointment, Professional, Service
from apps.appointments.services import AppointmentConflictError

TOOL_DEFINITIONS = [
    {
        "name": "consultar_disponibilidade",
        "label": "Consultar disponibilidade",
        "description": "Consulta horários livres reais para um serviço/profissional.",
    },
    {
        "name": "criar_marcacao",
        "label": "Criar marcação",
        "description": "Cria uma marcação real no horário escolhido pelo cliente.",
    },
    {
        "name": "remarcar_marcacao",
        "label": "Remarcar marcação",
        "description": "Altera a data/hora de uma marcação activa do contacto.",
    },
    {
        "name": "cancelar_marcacao",
        "label": "Cancelar marcação",
        "description": "Cancela uma marcação activa do contacto.",
    },
    {
        "name": "consultar_marcacao",
        "label": "Consultar marcação",
        "description": "Lista as marcações activas do contacto.",
    },
]
TOOL_NAMES = [item["name"] for item in TOOL_DEFINITIONS]


def _normalize(text: str) -> str:
    value = unicodedata.normalize("NFKD", str(text or "").casefold())
    return "".join(ch for ch in value if not unicodedata.combining(ch))


def _parse_local_datetime(query: str) -> datetime | None:
    text = _normalize(query)
    tz = timezone.get_current_timezone()
    today = timezone.localdate()

    match = re.search(r"(\d{4})-(\d{2})-(\d{2})[ t](\d{1,2}):(\d{2})", text)
    if match:
        year, month, day, hour, minute = (int(part) for part in match.groups())
        try:
            return timezone.make_aware(datetime(year, month, day, hour, minute), tz)
        except ValueError:
            return None

    match = re.search(
        r"(?:dia\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s*(?:as|a)?\s*(\d{1,2})[:h](\d{2})",
        text,
    )
    if match:
        day, month = int(match.group(1)), int(match.group(2))
        year_raw = match.group(3)
        year = int(year_raw) if year_raw else today.year
        if year < 100:
            year += 2000
        hour, minute = int(match.group(4)), int(match.group(5))
        try:
            parsed = datetime(year, month, day, hour, minute)
            if not year_raw and parsed.date() < today - timedelta(days=180):
                parsed = parsed.replace(year=year + 1)
            return timezone.make_aware(parsed, tz)
        except ValueError:
            return None

    match = re.search(
        r"(amanha|hoje)\s*(?:as|a)?\s*(\d{1,2})[:h](\d{2})", text
    )
    if match:
        base = today + timedelta(days=1) if match.group(1) == "amanha" else today
        hour, minute = int(match.group(2)), int(match.group(3))
        try:
            return timezone.make_aware(datetime.combine(base, time(hour, minute)), tz)
        except ValueError:
            return None

    match = re.search(r"(?:as)\s*(\d{1,2})[:h](\d{2})", text)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        try:
            return timezone.make_aware(datetime.combine(today, time(hour, minute)), tz)
        except ValueError:
            return None
    return None


def _parse_date(query: str) -> date | None:
    text = _normalize(query)
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    now = timezone.localdate()
    if "amanha" in text:
        return now + timedelta(days=1)
    if "hoje" in text:
        return now
    match = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", text)
    if match:
        day, month = int(match.group(1)), int(match.group(2))
        year_raw = match.group(3)
        year = int(year_raw) if year_raw else now.year
        if year < 100:
            year += 2000
        try:
            parsed = date(year, month, day)
            if not year_raw and parsed < now - timedelta(days=180):
                parsed = parsed.replace(year=year + 1)
            return parsed
        except ValueError:
            return None
    return None


def _service_from_query(tenant, query: str) -> Service | None:
    normalized = _normalize(query)
    services = list(
        Service.objects.filter(tenant=tenant, is_active=True).order_by("position", "name", "id")
    )
    matches = [service for service in services if _normalize(service.name) in normalized]
    if matches:
        return max(matches, key=lambda item: len(item.name))
    return None


def _professional_from_query(tenant, query: str) -> Professional | None:
    normalized = _normalize(query)
    professionals = list(
        Professional.objects.filter(tenant=tenant, is_active=True).order_by("full_name", "id")
    )
    matches = [
        professional
        for professional in professionals
        if _normalize(professional.full_name) in normalized
    ]
    if matches:
        return max(matches, key=lambda item: len(item.full_name))
    return None


def detect_tool(agent, query: str) -> str | None:
    allowed = list(agent.allowed_actions or [])
    if not allowed:
        return None
    text = _normalize(query)
    if not text.strip():
        return None
    has_booking_context = any(
        token in text
        for token in (
            "marcacao",
            "marcacoes",
            "consulta",
            "consultas",
            "agendamento",
            "agendamentos",
            "horario",
            "horarios",
            "marcar",
            "remarcar",
            "reagendar",
            "cancelar",
            "desmarcar",
            "disponibilidade",
            "vaga",
            "vagas",
            "livre",
            "agendar",
        )
    )
    if not has_booking_context:
        return None

    def allowed_tool(name: str) -> str | None:
        return name if name in allowed else None

    if any(token in text for token in ("cancelar", "desmarcar")):
        return allowed_tool("cancelar_marcacao")
    if any(token in text for token in ("remarcar", "reagendar", "alterar a marcacao", "mudar a marcacao")):
        return allowed_tool("remarcar_marcacao")
    if any(
        token in text
        for token in ("minhas marcacoes", "minha marcacao", "a minha marcacao", "consultar marcacao", "marcacoes activas", "marcacoes ativas", "tenho marcacao")
    ):
        return allowed_tool("consultar_marcacao")
    if any(
        token in text
        for token in ("disponibilidade", "horarios disponiveis", "horario disponivel", "que horarios", "horarios livres", "tem vaga", "vagas", "esta disponivel")
    ):
        return allowed_tool("consultar_disponibilidade")
    if any(token in text for token in ("marcar", "agendar", "reservar", "criar marcacao", "quero consulta", "quero uma consulta")):
        if _parse_local_datetime(text) or any(t in text for t in ("disponibilidade", "horarios", "horario")):
            return allowed_tool("criar_marcacao")
        return allowed_tool("consultar_disponibilidade")
    return None


def _slot_labels(slots: list[dict], limit: int = 5) -> str:
    return "; ".join(slot["label"] for slot in slots[:limit])


def _alternatives(tenant, service, *, date_from=None, exclude_pk=None, limit=5) -> list[dict]:
    try:
        return booking.list_available_slots(
            tenant=tenant,
            service=service,
            date_from=date_from or timezone.localdate(),
            days=5,
            limit=limit,
            exclude_appointment=None,
        )
    except ValidationError:
        return []


def _contact_for(conversation):
    if conversation is None:
        return None
    return conversation.contact


def _active_appointment_for(contact, query: str):
    qs = booking.active_appointments_for_contact(contact.tenant, contact)
    appointment = qs.first()
    if appointment is None:
        return None, qs
    # Se houver várias, prefere a que corresponde a serviço/profissional referido.
    service = _service_from_query(contact.tenant, query)
    if service is not None:
        narrowed = qs.filter(service=service).first()
        if narrowed is not None:
            return narrowed, qs
    return appointment, qs


def _consultar_marcacao(tenant, agent, conversation, query):
    contact = _contact_for(conversation)
    if contact is None:
        return {
            "status": "not_found",
            "message": "Não consegui identificar o contacto para consultar marcações.",
            "requires_handoff": True,
            "data": {},
        }
    appointments = list(booking.active_appointments_for_contact(tenant, contact))
    if not appointments:
        return {
            "status": "empty",
            "message": "Não tens marcações activas neste momento.",
            "requires_handoff": False,
            "data": {"appointments": []},
        }
    lines = []
    for appointment in appointments[:5]:
        info = booking.describe_appointment(appointment)
        lines.append(
            f"{info['service']} com {info['professional']} em {info['start_local']} "
            f"({info['status_label']})"
        )
    return {
        "status": "ok",
        "message": "As tuas marcações activas: " + "; ".join(lines) + ".",
        "requires_handoff": False,
        "data": {"appointments": [booking.describe_appointment(a) for a in appointments[:5]]},
    }


def _consultar_disponibilidade(tenant, agent, conversation, query):
    service = _service_from_query(tenant, query)
    if service is None:
        try:
            service = booking.resolve_service(tenant, query)
        except ValidationError as exc:
            return {
                "status": "needs_info",
                "message": " ".join(exc.messages),
                "requires_handoff": False,
                "data": {},
            }
    professional = _professional_from_query(tenant, query)
    date_from = _parse_date(query) or timezone.localdate()
    try:
        slots = booking.list_available_slots(
            tenant=tenant,
            service=service,
            professional=professional,
            date_from=date_from,
            days=7,
            limit=6,
        )
    except ValidationError as exc:
        return {
            "status": "error",
            "message": " ".join(exc.messages),
            "requires_handoff": True,
            "data": {},
        }
    if not slots:
        return {
            "status": "empty",
            "message": (
                f"Não há horários disponíveis para {service.name} nos próximos dias. "
                "Podes indicar outra data ou serviço?"
            ),
            "requires_handoff": False,
            "data": {"slots": []},
        }
    return {
        "status": "ok",
        "message": (
            f"Horários disponíveis para {service.name}: "
            + _slot_labels(slots)
            + ". Qual horário prefere?"
        ),
        "requires_handoff": False,
        "data": {
            "service": service.name,
            "slots": [
                {
                    "start_iso": slot["start_iso"],
                    "label": slot["label"],
                    "professional": slot["professional_name"],
                }
                for slot in slots
            ],
        },
    }


def _criar_marcacao(tenant, agent, conversation, query):
    contact = _contact_for(conversation)
    if contact is None:
        return {
            "status": "not_found",
            "message": "Não consegui identificar o contacto para criar a marcação.",
            "requires_handoff": True,
            "data": {},
        }
    service = _service_from_query(tenant, query)
    if service is None:
        try:
            service = booking.resolve_service(tenant, query)
        except ValidationError as exc:
            return {
                "status": "needs_info",
                "message": " ".join(exc.messages),
                "requires_handoff": False,
                "data": {},
            }
    start_at = _parse_local_datetime(query)
    if start_at is None:
        slots = _alternatives(tenant, service, limit=4)
        message = "Indica a data e hora que pretendes marcar"
        if slots:
            message += ". Horários disponíveis: " + _slot_labels(slots)
        return {
            "status": "needs_info",
            "message": message + ".",
            "requires_handoff": False,
            "data": {"slots": [{"start_iso": s["start_iso"], "label": s["label"]} for s in slots]},
        }
    professional = _professional_from_query(tenant, query)
    if professional is None:
        # Escolhe um profissional livre nesse horário exacto.
        try:
            candidates = booking.list_available_slots(
                tenant=tenant,
                service=service,
                date_from=timezone.localtime(start_at).date(),
                days=1,
                limit=100,
            )
        except ValidationError:
            candidates = []
        exact = next((slot for slot in candidates if slot["start_at"] == start_at), None)
        if exact is None:
            alternatives = _alternatives(tenant, service, date_from=timezone.localtime(start_at).date(), limit=5)
            alternatives_text = _slot_labels(alternatives)
            return {
                "status": "conflict",
                "message": (
                    "Esse horário não está disponível para "
                    f"{service.name}."
                    + (f" Alternativas: {alternatives_text}." if alternatives_text else "")
                ),
                "requires_handoff": False,
                "data": {
                    "alternatives": [
                        {"start_iso": s["start_iso"], "label": s["label"]} for s in alternatives
                    ]
                },
            }
        professional = exact["professional"]
    try:
        result = booking.create_booking(
            tenant=tenant,
            contact=contact,
            service=service,
            professional=professional,
            start_at=start_at,
            origin=Appointment.Origin.WHATSAPP_AI,
        )
    except (AppointmentConflictError, ValidationError) as exc:
        alternatives = _alternatives(
            tenant, service, date_from=timezone.localtime(start_at).date(), limit=5
        )
        message = " ".join(getattr(exc, "messages", None) or [str(exc)])
        if alternatives:
            message += " Alternativas: " + _slot_labels(alternatives) + "."
        return {
            "status": "conflict",
            "message": message,
            "requires_handoff": False,
            "data": {
                "alternatives": [
                    {"start_iso": s["start_iso"], "label": s["label"]} for s in alternatives
                ]
            },
        }
    appointment = result["appointment"]
    info = booking.describe_appointment(appointment)
    if not result["confirmed"]:
        return {
            "status": "pending_sync",
            "message": (
                f"A tua marcação de {info['service']} em {info['start_local']} "
                "ficou pendente de confirmação e foi encaminhada para a equipa. "
                "Ainda não está confirmada."
            ),
            "requires_handoff": True,
            "data": {
                "appointment": info,
                "sync_status": result["sync_status"],
                "error": result["error"],
            },
        }
    return {
        "status": "ok",
        "message": (
            f"Marcação confirmada: {info['service']} com {info['professional']} "
            f"em {info['start_local']}."
        ),
        "requires_handoff": False,
        "data": {"appointment": info, "sync_status": result["sync_status"]},
    }


def _remarcar_marcacao(tenant, agent, conversation, query):
    contact = _contact_for(conversation)
    if contact is None:
        return {
            "status": "not_found",
            "message": "Não consegui identificar o contacto para remarcar.",
            "requires_handoff": True,
            "data": {},
        }
    appointment, _ = _active_appointment_for(contact, query)
    if appointment is None:
        return {
            "status": "not_found",
            "message": "Não encontrei marcações activas para remarcar.",
            "requires_handoff": False,
            "data": {},
        }
    start_at = _parse_local_datetime(query)
    if start_at is None:
        return {
            "status": "needs_info",
            "message": "Indica a nova data e hora para remarcar a tua marcação.",
            "requires_handoff": False,
            "data": {"appointment": booking.describe_appointment(appointment)},
        }
    professional = _professional_from_query(tenant, query) or appointment.professional
    service = _service_from_query(tenant, query) or appointment.service
    try:
        result = booking.reschedule_booking(
            tenant=tenant,
            appointment=appointment,
            start_at=start_at,
            professional=professional,
            service=service,
            reason="Remarcada pelo agente IA a pedido do cliente.",
        )
    except (AppointmentConflictError, ValidationError) as exc:
        alternatives = _alternatives(
            tenant, appointment.service, date_from=timezone.localtime(start_at).date(), limit=5
        )
        message = " ".join(getattr(exc, "messages", None) or [str(exc)])
        if alternatives:
            message += " Alternativas: " + _slot_labels(alternatives) + "."
        return {
            "status": "conflict",
            "message": message,
            "requires_handoff": False,
            "data": {
                "alternatives": [
                    {"start_iso": s["start_iso"], "label": s["label"]} for s in alternatives
                ]
            },
        }
    updated = result["appointment"]
    info = booking.describe_appointment(updated)
    if result["pending"]:
        return {
            "status": "pending_sync",
            "message": (
                f"A remarcação para {info['start_local']} ficou pendente de "
                "sincronização e foi encaminhada para a equipa. Ainda não está confirmada."
            ),
            "requires_handoff": True,
            "data": {"appointment": info, "sync_status": result["sync_status"], "error": result["error"]},
        }
    return {
        "status": "ok",
        "message": (
            f"Marcação remarcada para {info['start_local']} com {info['professional']}."
        ),
        "requires_handoff": False,
        "data": {"appointment": info, "sync_status": result["sync_status"]},
    }


def _cancelar_marcacao(tenant, agent, conversation, query):
    contact = _contact_for(conversation)
    if contact is None:
        return {
            "status": "not_found",
            "message": "Não consegui identificar o contacto para cancelar.",
            "requires_handoff": True,
            "data": {},
        }
    appointment, _ = _active_appointment_for(contact, query)
    if appointment is None:
        return {
            "status": "not_found",
            "message": "Não encontrei marcações activas para cancelar.",
            "requires_handoff": False,
            "data": {},
        }
    reason = "Cancelada pelo agente IA a pedido do cliente."
    match = re.search(r"motivo[:\s]+(.+)", query, flags=re.IGNORECASE)
    if match:
        reason = match.group(1).strip()[:200]
    try:
        result = booking.cancel_booking(
            tenant=tenant,
            appointment=appointment,
            reason=reason,
        )
    except ValidationError as exc:
        return {
            "status": "error",
            "message": " ".join(getattr(exc, "messages", None) or [str(exc)]),
            "requires_handoff": False,
            "data": {},
        }
    info = booking.describe_appointment(result["appointment"])
    if result["pending"]:
        return {
            "status": "pending_sync",
            "message": (
                f"A marcação de {info['service']} em {info['start_local']} foi cancelada "
                "no UmClique, mas a sincronização com o Google Calendar falhou e foi "
                "encaminhada para a equipa."
            ),
            "requires_handoff": True,
            "data": {"appointment": info, "sync_status": result["sync_status"], "error": result["error"]},
        }
    return {
        "status": "ok",
        "message": f"Marcação de {info['service']} em {info['start_local']} cancelada.",
        "requires_handoff": False,
        "data": {"appointment": info, "sync_status": result["sync_status"]},
    }


_HANDLERS = {
    "consultar_disponibilidade": _consultar_disponibilidade,
    "criar_marcacao": _criar_marcacao,
    "remarcar_marcacao": _remarcar_marcacao,
    "cancelar_marcacao": _cancelar_marcacao,
    "consultar_marcacao": _consultar_marcacao,
}


def execute_tool(*, tenant, agent, conversation, query, tool_name: str) -> dict:
    handler = _HANDLERS.get(tool_name)
    if handler is None:
        return {
            "status": "error",
            "message": "Ferramenta não suportada.",
            "requires_handoff": False,
            "data": {},
        }
    if tool_name not in list(agent.allowed_actions or []):
        return {
            "status": "error",
            "message": "Ferramenta não autorizada para este agente.",
            "requires_handoff": False,
            "data": {},
        }
    try:
        result = handler(tenant, agent, conversation, query)
    except Exception:  # noqa: BLE001 - erro de ferramenta nunca deve propagar ao fluxo
        result = {
            "status": "error",
            "message": "Não foi possível concluir a operação de marcação agora.",
            "requires_handoff": True,
            "data": {},
        }
    result.setdefault("requires_handoff", False)
    result.setdefault("data", {})
    return result
