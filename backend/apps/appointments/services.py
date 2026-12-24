"""Servicos de Appointments & Scheduling (PRD Modulo 06 / DATABASE_DESIGN.md 6).

Toda a operacao recebe o `tenant` explicito e corre dentro do contexto desse tenant.
As transicoes de estado registam sempre `AppointmentStatusHistory`, e a prevencao
de conflitos de horario do mesmo profissional existe na camada de servico e,
como defesa em profundidade, na constraint de exclusao Postgres.
"""

import logging
import uuid
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime, parse_time

from apps.notifications.services import notify
from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch

from .models import (
    Appointment,
    AppointmentStatusHistory,
    Availability,
    Professional,
    Service,
)

logger = logging.getLogger(__name__)

_UNSET = object()
_REMINDER_APPOINTMENT: ContextVar = ContextVar("appointments_reminder_appointment", default=None)


class AppointmentConflictError(ValidationError):
    """Conflito de horario para o mesmo profissional (erro de negocio, nao 500)."""


# --- Apoio: tenant, permissoes, validacoes basicas ---------------------------


def _assert_tenant(tenant, obj, label: str = "O registo") -> None:
    if obj is None or getattr(obj, "tenant_id", None) != tenant.pk:
        raise TenantMismatch(f"{label} nao pertence a esta organizacao.")


def _resolve_membership(tenant, actor, membership=None):
    if membership is not None:
        if membership.tenant_id != tenant.pk:
            raise PermissionDenied("A permissao indicada nao pertence a esta organizacao.")
        if actor is not None and membership.user_id != actor.pk:
            raise PermissionDenied("A permissao indicada nao pertence a este utilizador.")
        return membership
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None
    return (
        Membership.objects.unscoped()
        .filter(
            organization__tenant_id=tenant.pk,
            user=actor,
            status=Membership.Status.ACTIVE,
        )
        .select_related("role", "organization", "tenant")
        .first()
    )


def _require_permission(tenant, actor, membership, key: str):
    resolved = _resolve_membership(tenant, actor, membership)
    if not has_permission(actor, key, resolved):
        raise PermissionDenied("Nao tens permissao para gerir marcacoes nesta organizacao.")
    return resolved


def _clean_name(value, label: str, *, max_length: int = 120, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValidationError(f"{label} e obrigatorio.")
    if len(text) > max_length:
        raise ValidationError(f"{label} nao pode ter mais de {max_length} caracteres.")
    return text


def _clean_int(value, label: str, *, minimum: int | None = None, maximum: int | None = None) -> int:
    if isinstance(value, bool):
        raise ValidationError(f"{label} tem de ser numerico.")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{label} tem de ser numerico.") from None
    if minimum is not None and number < minimum:
        raise ValidationError(f"{label} tem de ser pelo menos {minimum}.")
    if maximum is not None and number > maximum:
        raise ValidationError(f"{label} nao pode ser superior a {maximum}.")
    return number


def _clean_decimal(value, label: str, *, required: bool = False) -> Decimal | None:
    if value in (None, ""):
        if required:
            raise ValidationError(f"{label} e obrigatorio.")
        return None
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, bool):
        raise ValidationError(f"{label} invalido.")
    else:
        try:
            number = Decimal(str(value).strip().replace(",", "."))
        except (InvalidOperation, ValueError, AttributeError):
            raise ValidationError(f"{label} invalido.") from None
    if not number.is_finite() or number < 0:
        raise ValidationError(f"{label} tem de ser um valor nao negativo.")
    quantized = number.quantize(Decimal("0.01"))
    if quantized >= Decimal(100000000):
        raise ValidationError(f"{label} excede o valor maximo permitido.")
    return quantized


def _parse_time(value, label: str) -> time:
    if isinstance(value, datetime):
        return value.time().replace(microsecond=0)
    if isinstance(value, time):
        return value.replace(microsecond=0)
    text = str(value or "").strip()
    parsed = parse_time(text)
    if parsed is None:
        raise ValidationError(f"{label} tem de estar no formato HH:MM.")
    return parsed.replace(microsecond=0)


def _parse_date(value, label: str) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parsed = parse_date(str(value).strip())
    if parsed is None:
        raise ValidationError(f"{label} tem de estar no formato AAAA-MM-DD.")
    return parsed


def _parse_datetime(value, label: str = "A data/hora") -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value or "").strip()
        parsed = parse_datetime(text) if text else None
    if parsed is None:
        raise ValidationError(f"{label} tem de ser uma data/hora valida (ISO 8601).")
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _safe_text(value, *, max_length: int | None = None) -> str:
    text = "" if value is None else str(value).strip()
    if max_length is not None:
        text = text[:max_length]
    return text


# --- Servicos -----------------------------------------------------------------


def _clean_service_values(name, description, duration_minutes, price, is_active, position) -> dict:
    return {
        "name": _clean_name(name, "O nome do servico", max_length=120),
        "description": _safe_text(description),
        "duration_minutes": _clean_int(
            duration_minutes, "A duracao", minimum=1, maximum=24 * 60
        ),
        "price": _clean_decimal(price, "O preco"),
        "is_active": bool(is_active),
        "position": _clean_int(position, "A posicao", minimum=0, maximum=100000),
    }


@transaction.atomic
def create_service(
    *,
    tenant,
    actor,
    membership=None,
    name: str,
    description: str = "",
    duration_minutes=30,
    price=None,
    is_active: bool = True,
    position=0,
) -> Service:
    resolved = _require_permission(tenant, actor, membership, "services.manage")
    with tenant_context(tenant, resolved):
        values = _clean_service_values(
            name, description, duration_minutes, price, is_active, position
        )
        return Service.objects.create(tenant=tenant, **values)


@transaction.atomic
def update_service(
    *,
    tenant,
    service: Service,
    actor,
    membership=None,
    name=_UNSET,
    description=_UNSET,
    duration_minutes=_UNSET,
    price=_UNSET,
    is_active=_UNSET,
    position=_UNSET,
) -> Service:
    _assert_tenant(tenant, service, "O servico")
    resolved = _require_permission(tenant, actor, membership, "services.manage")
    with tenant_context(tenant, resolved):
        service = Service.objects.get(pk=service.pk)
        values = _clean_service_values(
            service.name if name is _UNSET else name,
            service.description if description is _UNSET else description,
            service.duration_minutes if duration_minutes is _UNSET else duration_minutes,
            service.price if price is _UNSET else price,
            service.is_active if is_active is _UNSET else is_active,
            service.position if position is _UNSET else position,
        )
        for field_name, value in values.items():
            setattr(service, field_name, value)
        service.save()
        return service


@transaction.atomic
def delete_service(*, tenant, service: Service, actor, membership=None) -> None:
    _assert_tenant(tenant, service, "O servico")
    resolved = _require_permission(tenant, actor, membership, "services.manage")
    with tenant_context(tenant, resolved):
        if service.appointments.exists():
            raise ValidationError(
                "O servico tem marcacoes associadas. Desactiva-o em vez de eliminar."
            )
        service.delete()


# --- Profissionais ------------------------------------------------------------


def _clean_user_ref(tenant, user):
    if user in (None, ""):
        return None
    belongs = (
        Membership.objects.unscoped()
        .filter(
            organization__tenant_id=tenant.pk,
            user=user,
            status=Membership.Status.ACTIVE,
        )
        .exists()
    )
    if not belongs:
        raise ValidationError("O utilizador indicado tem de ser um membro activo da organizacao.")
    return user


def _clean_professional_values(
    tenant, full_name, specialty, email, phone, user, is_active
) -> dict:
    from apps.crm.services import normalize_phone

    email_text = _safe_text(email, max_length=254)
    if email_text:
        validate_email(email_text)
    phone_text = normalize_phone(phone)
    if len(phone_text) > 20:
        raise ValidationError("O telefone do profissional e demasiado longo.")
    return {
        "full_name": _clean_name(full_name, "O nome do profissional", max_length=120),
        "specialty": _safe_text(specialty, max_length=120),
        "email": email_text,
        "phone": phone_text,
        "user": _clean_user_ref(tenant, user),
        "is_active": bool(is_active),
    }


@transaction.atomic
def create_professional(
    *,
    tenant,
    actor,
    membership=None,
    full_name: str,
    specialty: str = "",
    email: str = "",
    phone: str = "",
    user=None,
    is_active: bool = True,
) -> Professional:
    resolved = _require_permission(tenant, actor, membership, "professionals.manage")
    with tenant_context(tenant, resolved):
        values = _clean_professional_values(
            tenant, full_name, specialty, email, phone, user, is_active
        )
        return Professional.objects.create(tenant=tenant, **values)


@transaction.atomic
def update_professional(
    *,
    tenant,
    professional: Professional,
    actor,
    membership=None,
    full_name=_UNSET,
    specialty=_UNSET,
    email=_UNSET,
    phone=_UNSET,
    user=_UNSET,
    is_active=_UNSET,
) -> Professional:
    _assert_tenant(tenant, professional, "O profissional")
    resolved = _require_permission(tenant, actor, membership, "professionals.manage")
    with tenant_context(tenant, resolved):
        professional = Professional.objects.get(pk=professional.pk)
        values = _clean_professional_values(
            tenant,
            professional.full_name if full_name is _UNSET else full_name,
            professional.specialty if specialty is _UNSET else specialty,
            professional.email if email is _UNSET else email,
            professional.phone if phone is _UNSET else phone,
            professional.user if user is _UNSET else user,
            professional.is_active if is_active is _UNSET else is_active,
        )
        for field_name, value in values.items():
            setattr(professional, field_name, value)
        professional.save()
        return professional


@transaction.atomic
def delete_professional(*, tenant, professional: Professional, actor, membership=None) -> None:
    _assert_tenant(tenant, professional, "O profissional")
    resolved = _require_permission(tenant, actor, membership, "professionals.manage")
    with tenant_context(tenant, resolved):
        if professional.appointments.exists():
            raise ValidationError(
                "O profissional tem marcacoes associadas. Desactiva-o em vez de eliminar."
            )
        professional.delete()


# --- Disponibilidade ----------------------------------------------------------


def _clean_availability_values(
    tenant,
    professional,
    weekday,
    start_time,
    end_time,
    valid_from,
    valid_to,
    is_active,
) -> dict:
    _assert_tenant(tenant, professional, "O profissional")
    weekday_number = _clean_int(weekday, "O dia da semana", minimum=0, maximum=6)
    start = _parse_time(start_time, "A hora de inicio")
    end = _parse_time(end_time, "A hora de fim")
    if start >= end:
        raise ValidationError("A hora de fim tem de ser posterior a hora de inicio.")
    start_date = _parse_date(valid_from, "A data de inicio")
    end_date = _parse_date(valid_to, "A data de fim")
    if start_date and end_date and start_date > end_date:
        raise ValidationError("A data de inicio nao pode ser posterior a data de fim.")
    return {
        "professional": professional,
        "weekday": weekday_number,
        "start_time": start,
        "end_time": end,
        "valid_from": start_date,
        "valid_to": end_date,
        "is_active": bool(is_active),
    }


def _date_ranges_overlap(a_from, a_to, b_from, b_to) -> bool:
    if a_to is not None and b_from is not None and a_to < b_from:
        return False
    return not (a_from is not None and b_to is not None and a_from > b_to)


def _check_availability_overlap(tenant, values: dict, *, exclude_pk=None) -> None:
    if not values["is_active"]:
        return
    qs = Availability.objects.filter(
        professional=values["professional"],
        weekday=values["weekday"],
        is_active=True,
        start_time__lt=values["end_time"],
        end_time__gt=values["start_time"],
    )
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    for other in qs:
        if _date_ranges_overlap(
            values["valid_from"], values["valid_to"], other.valid_from, other.valid_to
        ):
            raise ValidationError(
                "Ja existe uma regra de disponibilidade sobreposta para este profissional."
            )


@transaction.atomic
def create_availability(
    *,
    tenant,
    actor,
    membership=None,
    professional: Professional,
    weekday,
    start_time,
    end_time,
    valid_from=None,
    valid_to=None,
    is_active: bool = True,
) -> Availability:
    resolved = _require_permission(tenant, actor, membership, "availability.manage")
    with tenant_context(tenant, resolved):
        values = _clean_availability_values(
            tenant, professional, weekday, start_time, end_time, valid_from, valid_to, is_active
        )
        _check_availability_overlap(tenant, values)
        return Availability.objects.create(tenant=tenant, **values)


@transaction.atomic
def update_availability(
    *,
    tenant,
    availability: Availability,
    actor,
    membership=None,
    professional=_UNSET,
    weekday=_UNSET,
    start_time=_UNSET,
    end_time=_UNSET,
    valid_from=_UNSET,
    valid_to=_UNSET,
    is_active=_UNSET,
) -> Availability:
    _assert_tenant(tenant, availability, "A disponibilidade")
    resolved = _require_permission(tenant, actor, membership, "availability.manage")
    with tenant_context(tenant, resolved):
        availability = Availability.objects.select_related("professional").get(
            pk=availability.pk
        )
        values = _clean_availability_values(
            tenant,
            availability.professional if professional is _UNSET else professional,
            availability.weekday if weekday is _UNSET else weekday,
            availability.start_time if start_time is _UNSET else start_time,
            availability.end_time if end_time is _UNSET else end_time,
            availability.valid_from if valid_from is _UNSET else valid_from,
            availability.valid_to if valid_to is _UNSET else valid_to,
            availability.is_active if is_active is _UNSET else is_active,
        )
        _check_availability_overlap(tenant, values, exclude_pk=availability.pk)
        for field_name, value in values.items():
            setattr(availability, field_name, value)
        availability.save()
        return availability


@transaction.atomic
def delete_availability(*, tenant, availability: Availability, actor, membership=None) -> None:
    _assert_tenant(tenant, availability, "A disponibilidade")
    resolved = _require_permission(tenant, actor, membership, "availability.manage")
    with tenant_context(tenant, resolved):
        availability.delete()


# --- Apoio a marcacoes: disponibilidade, conflitos, historico, notificacoes ---


def _format_when(value) -> str:
    return timezone.localtime(value).strftime("%d/%m/%Y as %H:%M")


def appointment_end(service_duration_minutes: int, start_at) -> datetime:
    return start_at + timedelta(minutes=int(service_duration_minutes))


def _check_within_availability(tenant, professional, start_at, end_at) -> None:
    local_start = timezone.localtime(start_at)
    local_end = timezone.localtime(end_at)
    rules = Availability.objects.filter(
        professional=professional,
        weekday=local_start.weekday(),
        is_active=True,
    )
    if not any(rule.covers(local_start, local_end) for rule in rules):
        raise ValidationError(
            "O horario esta fora da disponibilidade configurada para este profissional."
        )


def _check_external_busy(
    tenant, professional, start_at, end_at, *, exclude_appointment_public_id: str = ""
) -> None:
    """Bloqueia horários ocupados em calendários Google associados ao profissional."""
    from . import google_sync

    intervals = google_sync.external_busy_intervals(
        tenant,
        professional,
        start_at,
        end_at,
        ignore_appointment_public_id=exclude_appointment_public_id,
    )
    for busy_start, busy_end in intervals:
        if busy_start < end_at and busy_end > start_at:
            raise AppointmentConflictError(
                "Este horário está ocupado na agenda Google do profissional. "
                "Escolhe outro horário disponível."
            )


def _check_no_conflict(tenant, professional, start_at, end_at, *, exclude_pk=None) -> None:
    qs = Appointment.objects.filter(
        professional=professional,
        status__in=Appointment.ACTIVE_STATUSES,
        start_at__lt=end_at,
        end_at__gt=start_at,
    )
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        raise AppointmentConflictError(
            "Ja existe uma marcacao neste horario para este profissional."
        )


def _record_history(
    *, tenant, appointment: Appointment, from_status: str, to_status: str, actor=None, reason: str = ""
) -> AppointmentStatusHistory:
    actor_value = actor if getattr(actor, "is_authenticated", False) else None
    return AppointmentStatusHistory.objects.create(
        tenant=tenant,
        appointment=appointment,
        from_status=from_status or "",
        to_status=to_status,
        actor=actor_value,
        reason=_safe_text(reason, max_length=255),
    )


def _log_appointment_activity(
    *, tenant, appointment: Appointment, description: str, actor=None, metadata: dict | None = None
) -> None:
    from apps.crm.models import Activity
    from apps.crm.services import log_activity

    try:
        log_activity(
            tenant=tenant,
            contact=appointment.contact,
            type=Activity.Type.APPOINTMENT,
            description=description,
            actor=actor if getattr(actor, "is_authenticated", False) else None,
            metadata={
                "appointment_id": str(appointment.public_id),
                "status": appointment.status,
                "service_id": appointment.service_id,
                "professional_id": appointment.professional_id,
                **(metadata or {}),
            },
        )
    except Exception:
        logger.exception("Falha ao registar actividade de marcacao %s", appointment.public_id)


def _notify_professional(
    *, tenant, appointment: Appointment, actor, title: str, body: str = ""
) -> None:
    user = appointment.professional.user
    if user is None:
        return
    if actor is not None and getattr(actor, "pk", None) == user.pk:
        return
    try:
        notify(
            tenant=tenant,
            user=user,
            type="appointment",
            title=title[:120],
            body=body,
            link=reverse("appointments:appointment_detail", args=[appointment.public_id]),
        )
    except Exception:
        logger.exception("Falha ao notificar profissional da marcacao %s", appointment.public_id)


def _configured_channels(channels=None) -> list[str]:
    raw = channels if channels is not None else getattr(
        settings, "APPOINTMENT_REMINDER_CHANNELS", ["whatsapp", "email"]
    )
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",") if part.strip()]
    result = []
    for item in raw or []:
        key = str(item).strip().lower()
        if key in ("whatsapp", "email") and key not in result:
            result.append(key)
    return result


def appointment_message_body(appointment: Appointment, event: str) -> str:
    """Texto administrativo da notificacao (nunca inclui dados clinicos)."""
    when = _format_when(appointment.start_at)
    service = appointment.service.name
    professional = appointment.professional.full_name
    if event == "requested":
        return (
            f"A marcacao de {service} foi registada para {when} com {professional}. "
            "Aguarda confirmacao."
        )
    if event == "confirmed":
        return f"A marcacao de {service} para {when} com {professional} foi confirmada."
    if event == "rescheduled":
        return f"A marcacao de {service} foi remarcada para {when} com {professional}."
    if event == "cancelled":
        reason = (appointment.cancelled_reason or "").strip()
        suffix = f" Motivo: {reason}." if reason else ""
        return f"A marcacao de {service} em {when} foi cancelada.{suffix}"
    if event == "completed":
        return f"A marcacao de {service} em {when} foi concluida."
    if event == "no_show":
        return f"A marcacao de {service} em {when} foi registada como nao comparência."
    if event == "reminder":
        return (
            f"Lembrete: tens marcacao de {service} em {when} com {professional}. "
            "Se nao puderes comparecer, contacta-nos."
        )
    return f"Actualizacao da marcacao de {service} em {when}."


def _send_contact_email(*, tenant, contact, subject: str, body: str) -> bool:
    recipient = (contact.email or "").strip()
    if not recipient:
        return False
    try:
        sent = send_mail(
            subject,
            body,
            getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@bomclique.com"),
            [recipient],
            fail_silently=False,
        )
        return bool(sent)
    except Exception:
        logger.exception("Falha ao enviar email de marcacao para %s", recipient)
        return False


def _get_or_create_contact_conversation(tenant, contact, channel):
    from apps.whatsapp.models import Conversation

    conversation = (
        Conversation.objects.filter(
            tenant=tenant,
            channel=channel,
            contact=contact,
            status__in=[Conversation.Status.OPEN, Conversation.Status.PENDING],
        )
        .order_by("-id")
        .first()
    )
    if conversation is not None:
        return conversation
    try:
        with transaction.atomic():
            return Conversation.objects.create(
                tenant=tenant,
                channel=channel,
                contact=contact,
                status=Conversation.Status.OPEN,
                opened_at=timezone.now(),
            )
    except IntegrityError:
        return Conversation.objects.filter(
            tenant=tenant,
            channel=channel,
            contact=contact,
            status__in=[Conversation.Status.OPEN, Conversation.Status.PENDING],
        ).first()


def _approved_reminder_template(account, template_name: str):
    from apps.whatsapp.models import WhatsAppAccount, WhatsAppTemplate

    if account.provider != WhatsAppAccount.Provider.META_CLOUD:
        return None
    return (
        WhatsAppTemplate.objects.filter(
            tenant=account.tenant_id,
            whatsapp_account=account,
            name=template_name,
            status=WhatsAppTemplate.Status.APPROVED,
        )
        .order_by("-synced_at", "id")
        .first()
    )


def _template_variables_for(template, contact, appointment: Appointment, when_text: str) -> dict:
    values = {
        "1": contact.full_name,
        "2": appointment.service.name,
        "3": when_text,
        "4": appointment.professional.full_name,
    }
    indexes: list[str] = []
    for item in template.variables or []:
        if isinstance(item, dict) and item.get("index") is not None:
            indexes.append(str(item["index"]))
        elif isinstance(item, int):
            indexes.append(str(item))
    if not indexes:
        return {}
    return {index: values.get(index, "") for index in indexes}


def _send_contact_whatsapp(*, tenant, contact, body: str, use_reminder_template: bool = False) -> bool:
    from apps.whatsapp import services as whatsapp_services
    from apps.whatsapp.models import (
        Channel,
        Message,
        WhatsAppAccount,
    )

    phone = (contact.phone or "").strip()
    if not phone:
        return False
    account = (
        WhatsAppAccount.objects.select_related("channel")
        .filter(
            channel__is_active=True,
            channel__type=Channel.Type.WHATSAPP,
        )
        .order_by("channel_id")
        .first()
    )
    if account is None:
        return False
    conversation = _get_or_create_contact_conversation(tenant, contact, account.channel)
    if conversation is None:
        return False
    try:
        if use_reminder_template:
            template_name = (getattr(settings, "APPOINTMENT_REMINDER_TEMPLATE_NAME", "") or "").strip()
            if template_name:
                template = _approved_reminder_template(account, template_name)
                context = _REMINDER_APPOINTMENT.get()
                if template is not None and context is not None:
                    variables = _template_variables_for(
                        template, contact, context, _format_when(context.start_at)
                    )
                    whatsapp_services.send_message(
                        tenant=tenant,
                        conversation=conversation,
                        sender=None,
                        body=body,
                        message_type=Message.MessageType.TEMPLATE,
                        template=template,
                        template_variables=variables,
                        sender_type=Message.SenderType.SYSTEM,
                    )
                    return True
        whatsapp_services.send_message(
            tenant=tenant,
            conversation=conversation,
            sender=None,
            body=body,
            message_type=Message.MessageType.TEXT,
            sender_type=Message.SenderType.SYSTEM,
        )
        return True
    except ValidationError as exc:
        logger.info(
            "Notificacao WhatsApp ignorada para marcacao (contacto %s): %s",
            contact.pk,
            "; ".join(getattr(exc, "messages", [str(exc)])),
        )
        return False
    except Exception:
        logger.exception("Falha ao enviar notificacao WhatsApp para contacto %s", contact.pk)
        return False


def _notify_contact(*, tenant, appointment: Appointment, event: str, channels=None) -> dict:
    contact = appointment.contact
    body = appointment_message_body(appointment, event)
    subject = {
        "confirmed": "Marcacao confirmada",
        "cancelled": "Marcacao cancelada",
        "rescheduled": "Marcacao remarcada",
        "reminder": "Lembrete de marcacao",
        "completed": "Marcacao concluida",
        "no_show": "Marcacao nao comparada",
    }.get(event, "Actualizacao de marcacao")
    result = {"whatsapp": False, "email": False}
    selected = _configured_channels(channels)
    if "whatsapp" in selected:
        result["whatsapp"] = _send_contact_whatsapp(
            tenant=tenant,
            contact=contact,
            body=body,
            use_reminder_template=(event == "reminder"),
        )
    if "email" in selected:
        result["email"] = _send_contact_email(
            tenant=tenant, contact=contact, subject=subject, body=body
        )
    return result


def _notify_status_change(*, tenant, appointment: Appointment, actor, event: str, channels=None):
    title = {
        "confirmed": "Marcacao confirmada",
        "cancelled": "Marcacao cancelada",
        "rescheduled": "Marcacao remarcada",
        "completed": "Marcacao concluida",
        "no_show": "Marcacao nao comparada",
    }.get(event, "Actualizacao de marcacao")
    body = appointment_message_body(appointment, event)
    _notify_professional(
        tenant=tenant,
        appointment=appointment,
        actor=actor,
        title=f"{title}: {appointment.contact.full_name}",
        body=body,
    )
    if event in ("confirmed", "cancelled", "rescheduled"):
        _notify_contact(
            tenant=tenant, appointment=appointment, event=event, channels=channels
        )



# --- Marcacoes: criacao e transicoes -----------------------------------------


def _validate_appointment_entities(tenant, contact, professional, service) -> None:
    from apps.crm.models import Contact

    _assert_tenant(tenant, contact, "O contacto")
    _assert_tenant(tenant, professional, "O profissional")
    _assert_tenant(tenant, service, "O servico")
    if contact.status == Contact.Status.ARCHIVED or not contact.is_active:
        raise ValidationError("O contacto esta arquivado e nao pode ter novas marcacoes.")
    if not professional.is_active:
        raise ValidationError("O profissional esta desactivado.")
    if not service.is_active:
        raise ValidationError("O servico esta desactivado.")


def _create_appointment_core(
    *,
    tenant,
    contact,
    professional,
    service,
    start_at,
    notes: str = "",
    status: str = Appointment.Status.REQUESTED,
    actor=None,
    reason: str = "",
    notify_professional: bool = True,
    origin: str = Appointment.Origin.AGENDA,
    exclude_google_public_id: str = "",
) -> Appointment:
    if status not in (Appointment.Status.REQUESTED, Appointment.Status.CONFIRMED):
        raise ValidationError("Uma nova marcacao so pode comecar como solicitada ou confirmada.")
    _validate_appointment_entities(tenant, contact, professional, service)
    start = _parse_datetime(start_at, "A data/hora de inicio")
    end = appointment_end(service.duration_minutes, start)
    _check_no_conflict(tenant, professional, start, end)
    _check_within_availability(tenant, professional, start, end)
    from . import google_sync

    try:
        _check_external_busy(
            tenant,
            professional,
            start,
            end,
            exclude_appointment_public_id=exclude_google_public_id,
        )
    except google_sync.ExternalAvailabilityUnavailableError:
        # Google indisponível/expirado: não oferece horários falsos, mas a
        # marcação avança como pendente (sem confirmação) e o sync obrigatório
        # decide depois — se falhar, fica FAILED + handoff humano.
        pass

    requires_google_sync = bool(google_sync.active_calendars(tenant, professional))
    pending_confirmation = False
    if requires_google_sync and status == Appointment.Status.CONFIRMED:
        # Só confirma depois de o evento ser escrito no Google Calendar.
        status = Appointment.Status.REQUESTED
        pending_confirmation = True
    with transaction.atomic():
        appointment = Appointment(
            tenant=tenant,
            contact=contact,
            professional=professional,
            service=service,
            start_at=start,
            end_at=end,
            status=status,
            origin=origin,
            notes=_safe_text(notes),
            created_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
        if requires_google_sync:
            google_sync.prepare_create(
                tenant,
                appointment,
                pending_confirmation=pending_confirmation or None,
            )
        try:
            appointment.save()
        except IntegrityError as exc:
            if "appointment_no_overlap_professional" in str(exc) or "exclude" in str(exc).lower():
                raise AppointmentConflictError(
                    "Ja existe uma marcacao neste horario para este profissional."
                ) from exc
            raise
        _record_history(
            tenant=tenant,
            appointment=appointment,
            from_status="",
            to_status=status,
            actor=actor,
            reason=reason or "Marcacao criada.",
        )
        if requires_google_sync:
            google_sync.enqueue_sync(
                tenant_id=tenant.pk, appointment_id=appointment.pk, action="create"
            )
    with tenant_context(tenant):
        _log_appointment_activity(
            tenant=tenant,
            appointment=appointment,
            description=f"Marcacao criada para {service.name} em {_format_when(start)}.",
            actor=actor,
            metadata={"event": "created", "origin": origin},
        )
        if notify_professional and status == Appointment.Status.CONFIRMED:
            _notify_status_change(
                tenant=tenant, appointment=appointment, actor=actor, event="confirmed"
            )
        elif notify_professional:
            _notify_professional(
                tenant=tenant,
                appointment=appointment,
                actor=actor,
                title=f"Nova marcacao: {contact.full_name}",
                body=appointment_message_body(appointment, "requested"),
            )
    return appointment


def create_appointment(
    *,
    tenant,
    actor=None,
    membership=None,
    contact,
    professional,
    service,
    start_at,
    notes: str = "",
    status: str = Appointment.Status.REQUESTED,
    enforce_permission: bool = True,
    origin: str = Appointment.Origin.AGENDA,
) -> Appointment:
    "Cria uma marcacao. actor=None representa pedido de cliente/automacao autorizado."
    resolved = None
    if enforce_permission and actor is not None:
        resolved = _require_permission(tenant, actor, membership, "appointments.manage")
    with tenant_context(tenant, resolved):
        from apps.billing.services import require_feature_if_subscribed

        require_feature_if_subscribed(tenant=tenant, feature="appointments")
        appointment = _create_appointment_core(
            tenant=tenant,
            contact=contact,
            professional=professional,
            service=service,
            start_at=start_at,
            notes=notes,
            status=status,
            actor=actor,
            origin=origin,
        )
        try:
            from apps.automation.hooks import appointment_created

            appointment_created(appointment)
        except Exception:
            logger.exception("Falha ao disparar automacao appointment.created")
        return appointment


def _reload_locked_appointment(tenant, appointment: Appointment) -> Appointment:
    # select_related evita joins externos nulos (incompativeis com FOR UPDATE no Postgres).
    return (
        Appointment.objects.select_for_update()
        .select_related("contact", "professional", "service")
        .filter(pk=appointment.pk)
        .first()
    )


@transaction.atomic
def confirm_appointment(*, tenant, appointment: Appointment, actor, membership=None) -> Appointment:
    _assert_tenant(tenant, appointment, "A marcacao")
    resolved = _require_permission(tenant, actor, membership, "appointments.manage")
    with tenant_context(tenant, resolved):
        appointment = _reload_locked_appointment(tenant, appointment)
        if appointment is None:
            raise ValidationError("Marcacao nao encontrada nesta organizacao.")
        if appointment.status not in (Appointment.Status.REQUESTED, Appointment.Status.RESCHEDULED):
            raise ValidationError("So marcacoes solicitadas ou remarcadas podem ser confirmadas.")
        from . import google_sync

        if google_sync.sync_required(tenant, appointment) and appointment.sync_status != Appointment.SyncStatus.SYNCED:
            appointment.sync_pending_confirmation = True
            appointment.save(update_fields=["sync_pending_confirmation", "updated_at"])
            action = "update" if appointment.google_event_id else "create"
            synced = google_sync.perform_sync(tenant, appointment, action)
            appointment.refresh_from_db()
            if not synced:
                raise ValidationError(
                    appointment.sync_last_error
                    or "Não foi possível sincronizar a marcação com o Google Calendar."
                )
            if appointment.status == Appointment.Status.CONFIRMED:
                return appointment
            if appointment.status not in (
                Appointment.Status.REQUESTED,
                Appointment.Status.RESCHEDULED,
            ):
                raise ValidationError("A marcacao mudou de estado durante a sincronizacao.")
        previous = appointment.status
        appointment.status = Appointment.Status.CONFIRMED
        appointment.sync_pending_confirmation = False
        appointment.save(update_fields=["status", "sync_pending_confirmation", "updated_at"])
        _record_history(tenant=tenant, appointment=appointment, from_status=previous, to_status=appointment.status, actor=actor)
    with tenant_context(tenant):
        _log_appointment_activity(tenant=tenant, appointment=appointment, description="Marcacao confirmada.", actor=actor, metadata={"event": "confirmed", "from_status": previous})
        _notify_status_change(tenant=tenant, appointment=appointment, actor=actor, event="confirmed")
    return appointment


def _require_active_for_change(appointment: Appointment, action_label: str) -> None:
    if appointment.status not in Appointment.ACTIVE_STATUSES:
        raise ValidationError(f"Nao e possivel {action_label} uma marcacao no estado actual ({appointment.get_status_display()}).")


@transaction.atomic
def cancel_appointment(*, tenant, appointment: Appointment, actor, membership=None, reason: str = "", enforce_permission: bool = True) -> Appointment:
    _assert_tenant(tenant, appointment, "A marcacao")
    resolved = None
    if enforce_permission and actor is not None:
        resolved = _require_permission(tenant, actor, membership, "appointments.manage")
    with tenant_context(tenant, resolved):
        appointment = _reload_locked_appointment(tenant, appointment)
        _require_active_for_change(appointment, "cancelar")
        previous = appointment.status
        appointment.status = Appointment.Status.CANCELLED
        appointment.cancelled_reason = _safe_text(reason, max_length=255)
        appointment.sync_pending_confirmation = False
        from . import google_sync

        sync_needed = google_sync.prepare_delete(tenant, appointment)
        appointment.save(
            update_fields=[
                "status",
                "cancelled_reason",
                "sync_status",
                "sync_token",
                "sync_pending_confirmation",
                "updated_at",
            ]
        )
        _record_history(tenant=tenant, appointment=appointment, from_status=previous, to_status=appointment.status, actor=actor, reason=reason)
        if sync_needed:
            google_sync.enqueue_sync(
                tenant_id=tenant.pk, appointment_id=appointment.pk, action="delete"
            )
    with tenant_context(tenant):
        _log_appointment_activity(tenant=tenant, appointment=appointment, description="Marcacao cancelada." + (f" Motivo: {appointment.cancelled_reason}" if appointment.cancelled_reason else ""), actor=actor, metadata={"event": "cancelled", "from_status": previous, "reason": appointment.cancelled_reason})
        _notify_status_change(tenant=tenant, appointment=appointment, actor=actor, event="cancelled")
    return appointment


@transaction.atomic
def reschedule_appointment(*, tenant, appointment: Appointment, actor, membership=None, start_at, professional=None, service=None, notes=None, reason: str = "", enforce_permission: bool = True) -> Appointment:
    _assert_tenant(tenant, appointment, "A marcacao")
    resolved = None
    if enforce_permission and actor is not None:
        resolved = _require_permission(tenant, actor, membership, "appointments.manage")
    with tenant_context(tenant, resolved):
        appointment = _reload_locked_appointment(tenant, appointment)
        _require_active_for_change(appointment, "remarcar")
        new_professional = professional or appointment.professional
        new_service = service or appointment.service
        _validate_appointment_entities(tenant, appointment.contact, new_professional, new_service)
        start = _parse_datetime(start_at, "A nova data/hora")
        end = appointment_end(new_service.duration_minutes, start)
        _check_no_conflict(tenant, new_professional, start, end, exclude_pk=appointment.pk)
        _check_within_availability(tenant, new_professional, start, end)
        _check_external_busy(
            tenant,
            new_professional,
            start,
            end,
            exclude_appointment_public_id=str(appointment.public_id),
        )
        previous = appointment.status
        appointment.professional = new_professional
        appointment.service = new_service
        appointment.start_at = start
        appointment.end_at = end
        appointment.status = Appointment.Status.RESCHEDULED
        # Invalida lembretes antigos: a nova data/hora precisa de novo lembrete.
        appointment.reminder_sent_at = None
        update_fields = [
            "professional",
            "service",
            "start_at",
            "end_at",
            "status",
            "reminder_sent_at",
            "updated_at",
        ]
        if notes is not None:
            appointment.notes = _safe_text(notes)
            update_fields.append("notes")
        from . import google_sync

        sync_needed = google_sync.prepare_update(tenant, appointment)
        if sync_needed:
            update_fields.extend(["sync_status", "sync_token"])
        appointment.save(update_fields=update_fields)
        _record_history(tenant=tenant, appointment=appointment, from_status=previous, to_status=appointment.status, actor=actor, reason=reason or f"Remarcada para {_format_when(start)}.")
        if sync_needed:
            google_sync.enqueue_sync(
                tenant_id=tenant.pk, appointment_id=appointment.pk, action="update"
            )
    with tenant_context(tenant):
        _log_appointment_activity(tenant=tenant, appointment=appointment, description=f"Marcacao remarcada para {_format_when(appointment.start_at)} com {appointment.professional.full_name}.", actor=actor, metadata={"event": "rescheduled", "from_status": previous, "reason": reason})
        _notify_status_change(tenant=tenant, appointment=appointment, actor=actor, event="rescheduled")
    return appointment


@transaction.atomic
def complete_appointment(*, tenant, appointment: Appointment, actor, membership=None) -> Appointment:
    _assert_tenant(tenant, appointment, "A marcacao")
    resolved = _require_permission(tenant, actor, membership, "appointments.manage")
    with tenant_context(tenant, resolved):
        appointment = _reload_locked_appointment(tenant, appointment)
        _require_active_for_change(appointment, "concluir")
        previous = appointment.status
        appointment.status = Appointment.Status.COMPLETED
        appointment.save(update_fields=["status", "updated_at"])
        _record_history(tenant=tenant, appointment=appointment, from_status=previous, to_status=appointment.status, actor=actor)
    with tenant_context(tenant):
        _log_appointment_activity(tenant=tenant, appointment=appointment, description="Marcacao concluida.", actor=actor, metadata={"event": "completed", "from_status": previous})
        _notify_status_change(tenant=tenant, appointment=appointment, actor=actor, event="completed")
    return appointment


@transaction.atomic
def mark_no_show(*, tenant, appointment: Appointment, actor, membership=None) -> Appointment:
    _assert_tenant(tenant, appointment, "A marcacao")
    resolved = _require_permission(tenant, actor, membership, "appointments.manage")
    with tenant_context(tenant, resolved):
        appointment = _reload_locked_appointment(tenant, appointment)
        _require_active_for_change(appointment, "marcar como nao compar?ncia")
        previous = appointment.status
        appointment.status = Appointment.Status.NO_SHOW
        appointment.save(update_fields=["status", "updated_at"])
        _record_history(tenant=tenant, appointment=appointment, from_status=previous, to_status=appointment.status, actor=actor)
    with tenant_context(tenant):
        _log_appointment_activity(tenant=tenant, appointment=appointment, description="Marcacao marcada como nao compar?ncia.", actor=actor, metadata={"event": "no_show", "from_status": previous})
        _notify_status_change(tenant=tenant, appointment=appointment, actor=actor, event="no_show")
    return appointment


@transaction.atomic
def update_appointment_status(*, tenant, appointment: Appointment, actor, membership=None, status: str, reason: str = "", start_at=None, professional=None, service=None, notes=None) -> Appointment:
    "Transicao generica usada pela API PATCH (status e campos de remarcacao)."
    target = str(status or "").strip()
    if target == Appointment.Status.CONFIRMED:
        return confirm_appointment(tenant=tenant, appointment=appointment, actor=actor, membership=membership)
    if target == Appointment.Status.CANCELLED:
        return cancel_appointment(tenant=tenant, appointment=appointment, actor=actor, membership=membership, reason=reason)
    if target == Appointment.Status.RESCHEDULED:
        if start_at in (None, ""):
            raise ValidationError("Indica a nova data/hora para remarcar a marcacao.")
        return reschedule_appointment(tenant=tenant, appointment=appointment, actor=actor, membership=membership, start_at=start_at, professional=professional, service=service, notes=notes, reason=reason)
    if target == Appointment.Status.COMPLETED:
        return complete_appointment(tenant=tenant, appointment=appointment, actor=actor, membership=membership)
    if target == Appointment.Status.NO_SHOW:
        return mark_no_show(tenant=tenant, appointment=appointment, actor=actor, membership=membership)
    if target in (Appointment.Status.REQUESTED, ""):
        raise ValidationError("Escolhe um estado final ou de confirmacao valido.")
    raise ValidationError("Estado de marcacao invalido.")


def send_appointment_reminder(*, tenant, appointment: Appointment, actor=None, membership=None, channels=None, force: bool = False) -> dict:
    "Envia o lembrete pelos canais configurados, de forma idempotente."
    _assert_tenant(tenant, appointment, "A marcacao")
    resolved = None
    if actor is not None:
        resolved = _require_permission(tenant, actor, membership, "appointments.manage")
    with tenant_context(tenant, resolved):
        appointment = Appointment.objects.select_related("contact", "professional__user", "service").filter(pk=appointment.pk).first()
        if appointment is None:
            raise ValidationError("Marcacao nao encontrada nesta organizacao.")
        if appointment.status not in Appointment.ACTIVE_STATUSES:
            raise ValidationError("So e possivel enviar lembretes de marcacoes activas.")
        if appointment.reminder_sent_at is not None and not force:
            return {"appointment_id": appointment.pk, "public_id": str(appointment.public_id), "status": appointment.status, "skipped": "already_sent", "whatsapp": False, "email": False, "reminder_sent_at": appointment.reminder_sent_at.isoformat()}
        token = _REMINDER_APPOINTMENT.set(appointment)
        try:
            result = _notify_contact(tenant=tenant, appointment=appointment, event="reminder", channels=channels)
        finally:
            _REMINDER_APPOINTMENT.reset(token)
        sent_at = timezone.now()
        appointment.reminder_sent_at = sent_at
        appointment.save(update_fields=["reminder_sent_at", "updated_at"])
        delivered = [name for name, ok in result.items() if ok]
        _log_appointment_activity(tenant=tenant, appointment=appointment, description=("Lembrete de marcacao enviado (" + ", ".join(delivered) + ")." if delivered else "Lembrete de marcacao processado sem canais disponiveis."), actor=actor, metadata={"event": "reminder", "channels": result})
        return {"appointment_id": appointment.pk, "public_id": str(appointment.public_id), "status": appointment.status, "skipped": None, "whatsapp": result["whatsapp"], "email": result["email"], "reminder_sent_at": sent_at.isoformat()}


def scan_due_reminders(*, tenant, now=None) -> list[int]:
    "Seleciona marcacoes activas dentro da janela configurada e agenda os lembretes."
    from .tasks import send_reminder

    now = now or timezone.now()
    hours = max(1, int(getattr(settings, "APPOINTMENT_REMINDER_HOURS_BEFORE", 24) or 24))
    window_end = now + timedelta(hours=hours)
    with tenant_context(tenant):
        appointment_ids = list(Appointment.objects.filter(status__in=Appointment.ACTIVE_STATUSES, reminder_sent_at__isnull=True, start_at__gte=now, start_at__lte=window_end).order_by("start_at", "id").values_list("pk", flat=True))
    scheduled: list[int] = []
    for appointment_id in appointment_ids:
        try:
            send_reminder.delay(tenant_id=tenant.pk, appointment_id=appointment_id)
            scheduled.append(appointment_id)
        except Exception:
            logger.exception("Falha ao agendar lembrete da marcacao %s (tenant %s)", appointment_id, tenant.pk)
    return scheduled


def _lookup_contact(tenant, raw, payload):
    from apps.crm.models import Contact

    candidate = raw
    if candidate in (None, ""):
        candidate = payload.get("contact_id") or payload.get("contact")
    if isinstance(candidate, dict):
        candidate = candidate.get("public_id") or candidate.get("id")
    if candidate in (None, ""):
        raise ValidationError("Accao create_appointment exige um contacto.")
    text = str(candidate).strip()
    if not text:
        raise ValidationError("Accao create_appointment exige um contacto.")
    qs = Contact.objects.filter()
    contact = None
    try:
        contact = qs.filter(public_id=uuid.UUID(text)).first()
    except ValueError:
        pass
    if contact is None and text.isdigit():
        contact = qs.filter(pk=int(text)).first()
    if contact is None and "@" in text:
        contact = qs.filter(email__iexact=text).first()
    if contact is None and text.startswith("+"):
        contact = qs.filter(phone=text).first()
    if contact is None:
        raise ValidationError("Accao create_appointment: contacto nao encontrado.")
    return contact


def _lookup_professional(tenant, raw):
    if raw in (None, ""):
        raise ValidationError("Accao create_appointment exige um profissional.")
    if isinstance(raw, Professional):
        _assert_tenant(tenant, raw, "O profissional")
        return raw
    text = str(raw).strip()
    if not text:
        raise ValidationError("Accao create_appointment exige um profissional.")
    qs = Professional.objects.filter()
    professional = qs.filter(pk=int(text)).first() if text.isdigit() else None
    if professional is None:
        professional = qs.filter(full_name__iexact=text).first()
    if professional is None:
        professional = qs.filter(full_name__icontains=text).order_by("id").first()
    if professional is None:
        raise ValidationError("Accao create_appointment: profissional nao encontrado.")
    return professional


def _lookup_service(tenant, raw):
    if raw in (None, ""):
        raise ValidationError("Accao create_appointment exige um servico.")
    if isinstance(raw, Service):
        _assert_tenant(tenant, raw, "O servico")
        return raw
    text = str(raw).strip()
    if not text:
        raise ValidationError("Accao create_appointment exige um servico.")
    qs = Service.objects.filter()
    service = qs.filter(pk=int(text)).first() if text.isdigit() else None
    if service is None:
        service = qs.filter(name__iexact=text).first()
    if service is None:
        service = qs.filter(name__icontains=text).order_by("id").first()
    if service is None:
        raise ValidationError("Accao create_appointment: servico nao encontrado.")
    return service


def create_appointment_from_action(*, tenant, actor, config, payload) -> Appointment:
    "Cria uma marcacao a partir de uma accao autorizada do Automation Engine."
    config = config if isinstance(config, dict) else {}
    payload = payload if isinstance(payload, dict) else {}
    with tenant_context(tenant):
        contact = _lookup_contact(tenant, config.get("contact") or config.get("contact_id"), payload)
        professional = _lookup_professional(tenant, config.get("professional") if config.get("professional") not in (None, "") else config.get("professional_id") or payload.get("professional_id"))
        service = _lookup_service(tenant, config.get("service") if config.get("service") not in (None, "") else config.get("service_id") or payload.get("service_id"))
        start_at = config.get("start_at") or config.get("start") or payload.get("start_at")
        if start_at in (None, ""):
            raise ValidationError("Accao create_appointment exige `start_at`.")
        status = str(config.get("status") or Appointment.Status.REQUESTED).strip()
        if status not in (Appointment.Status.REQUESTED, Appointment.Status.CONFIRMED):
            raise ValidationError("Accao create_appointment: estado inicial tem de ser requested ou confirmed.")
        notes = _safe_text(config.get("notes") or "")
        resolved_actor = actor if getattr(actor, "is_authenticated", False) else None
        appointment = _create_appointment_core(
            tenant=tenant,
            contact=contact,
            professional=professional,
            service=service,
            start_at=start_at,
            notes=notes,
            status=status,
            actor=resolved_actor,
            reason="Criada por automacao.",
        )
        try:
            from apps.automation.hooks import appointment_created

            appointment_created(appointment)
        except Exception:
            logger.exception("Falha ao disparar automacao appointment.created")
        return appointment
