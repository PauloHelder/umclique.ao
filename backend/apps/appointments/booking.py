"""Disponibilidade e marcações usadas pela agenda e pelas ferramentas do agente IA.

O UmClique é a fonte de verdade: os horários resultam da disponibilidade local e das
marcações activas, cruzados com os períodos ocupados (free/busy) do Google Calendar
dos profissionais que têm calendário associado. Alterações externas no Google nunca
são importadas como marcações; apenas bloqueiam disponibilidade.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import Appointment, Availability, Professional, Service


def _day_bounds(day):
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(day, time.min), tz),
        timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min), tz),
    )


def resolve_service(tenant, name: str = "", *, service_id=None) -> Service:
    if service_id:
        service = Service.objects.filter(tenant=tenant, pk=service_id).first()
        if service:
            return service
    query = (name or "").strip().casefold()
    services = list(Service.objects.filter(tenant=tenant, is_active=True).order_by("position", "name", "id"))
    if not services and not query:
        raise ValidationError("Não existem serviços activos nesta organização.")
    if query:
        for service in services:
            if service.name.casefold() == query or query in service.name.casefold():
                return service
        raise ValidationError(
            "Serviço não encontrado. Serviços disponíveis: "
            + ", ".join(item.name for item in services)
        )
    if len(services) == 1:
        return services[0]
    raise ValidationError(
        "É necessário indicar o serviço. Serviços disponíveis: "
        + ", ".join(item.name for item in services)
    )


def resolve_professional(tenant, name: str = "", *, professional_id=None) -> Professional | None:
    if professional_id:
        professional = Professional.objects.filter(tenant=tenant, pk=professional_id).first()
        if professional:
            return professional
    query = (name or "").strip().casefold()
    professionals = list(
        Professional.objects.filter(tenant=tenant, is_active=True).order_by("full_name", "id")
    )
    if not query:
        return professionals[0] if len(professionals) == 1 else None
    for professional in professionals:
        if professional.full_name.casefold() == query or query in professional.full_name.casefold():
            return professional
    raise ValidationError(
        "Profissional não encontrado. Profissionais disponíveis: "
        + ", ".join(item.full_name for item in professionals)
    )


def _local_overlap(tenant, professional, start, end, *, exclude_pk=None) -> bool:
    qs = Appointment.objects.filter(
        tenant=tenant,
        professional=professional,
        status__in=Appointment.ACTIVE_STATUSES,
        start_at__lt=end,
        end_at__gt=start,
    )
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


def _external_busy(tenant, professional, start, end, *, exclude_public_id=""):
    from . import google_sync

    # Sem confiança na disponibilidade externa: não oferecer horários falsos.
    return google_sync.external_busy_intervals(
        tenant,
        professional,
        start,
        end,
        ignore_appointment_public_id=exclude_public_id,
    )


def list_available_slots(
    *,
    tenant,
    service: Service | None = None,
    professional: Professional | None = None,
    date_from=None,
    days: int = 7,
    limit: int = 8,
    exclude_appointment: Appointment | None = None,
) -> list[dict]:
    if service is None:
        service = resolve_service(tenant)
    if not service.is_active:
        raise ValidationError("O serviço está desactivado.")
    if professional is not None:
        professionals = [professional]
    else:
        professionals = list(
            Professional.objects.filter(tenant=tenant, is_active=True).order_by("full_name", "id")
        )
    if not professionals:
        return []
    today = timezone.localdate()
    start_day = date_from or today
    if isinstance(start_day, datetime):
        start_day = timezone.localtime(start_day).date()
    start_day = max(start_day, today)
    now = timezone.now()
    duration = max(1, int(service.duration_minutes))
    results: list[dict] = []
    exclude_pk = exclude_appointment.pk if exclude_appointment is not None else None
    exclude_public = str(exclude_appointment.public_id) if exclude_appointment is not None else ""

    for offset in range(max(1, int(days))):
        day = start_day + timedelta(days=offset)
        for prof in professionals:
            rules = list(
                Availability.objects.filter(
                    tenant=tenant,
                    professional=prof,
                    weekday=day.weekday(),
                    is_active=True,
                ).order_by("start_time", "id")
            )
            if not rules:
                continue
            day_start, day_end = _day_bounds(day)
            try:
                busy_intervals = _external_busy(
                    tenant, prof, day_start, day_end, exclude_public_id=exclude_public
                )
            except ValidationError:
                continue
            for rule in rules:
                if rule.valid_from and day < rule.valid_from:
                    continue
                if rule.valid_to and day > rule.valid_to:
                    continue
                cursor = datetime.combine(day, rule.start_time)
                window_end = datetime.combine(day, rule.end_time)
                tz = timezone.get_current_timezone()
                while cursor + timedelta(minutes=duration) <= window_end:
                    slot_start = timezone.make_aware(cursor, tz)
                    slot_end = slot_start + timedelta(minutes=duration)
                    cursor += timedelta(minutes=15)
                    if slot_start <= now:
                        continue
                    if _local_overlap(tenant, prof, slot_start, slot_end, exclude_pk=exclude_pk):
                        continue
                    if any(s < slot_end and e > slot_start for s, e in busy_intervals):
                        continue
                    local_start = timezone.localtime(slot_start)
                    local_end = timezone.localtime(slot_end)
                    results.append(
                        {
                            "start_at": slot_start,
                            "end_at": slot_end,
                            "start_iso": slot_start.isoformat(),
                            "end_iso": slot_end.isoformat(),
                            "label": (
                                f"{local_start:%d/%m/%Y %H:%M}–{local_end:%H:%M} "
                                f"· {prof.full_name}"
                            ),
                            "professional": prof,
                            "professional_id": prof.pk,
                            "professional_name": prof.full_name,
                            "service": service,
                            "service_id": service.pk,
                            "service_name": service.name,
                        }
                    )
                    if len(results) >= max(1, int(limit)):
                        return results
    return results


def create_booking(
    *,
    tenant,
    contact,
    service,
    professional,
    start_at,
    origin=Appointment.Origin.WHATSAPP_AI,
    actor=None,
    notes: str = "",
) -> dict:
    """Cria e tenta confirmar uma marcação; nunca confirma se o sync obrigatório falhar."""
    from apps.tenants.context import tenant_context

    from . import google_sync, services

    with tenant_context(tenant):
        appointment = services.create_appointment(
            tenant=tenant,
            actor=actor,
            contact=contact,
            professional=professional,
            service=service,
            start_at=start_at,
            notes=notes,
            status=Appointment.Status.CONFIRMED,
            enforce_permission=actor is not None,
            origin=origin,
        )
        error = ""
        if appointment.sync_status in (Appointment.SyncStatus.PENDING, Appointment.SyncStatus.FAILED):
            if google_sync.sync_required(tenant, appointment):
                action = "update" if appointment.google_event_id else "create"
                google_sync.perform_sync(tenant, appointment, action)
                appointment.refresh_from_db()
            else:
                # Sem calendários associados: a criação confirmada já é suficiente.
                google_sync.perform_sync(tenant, appointment, "update")
                appointment.refresh_from_db()
        if appointment.sync_status == Appointment.SyncStatus.FAILED:
            error = appointment.sync_last_error or "Falha ao sincronizar com o Google Calendar."
        return {
            "appointment": appointment,
            "confirmed": appointment.status == Appointment.Status.CONFIRMED,
            "pending": appointment.status != Appointment.Status.CONFIRMED,
            "sync_status": appointment.sync_status,
            "error": error,
        }


def reschedule_booking(
    *,
    tenant,
    appointment: Appointment,
    start_at,
    professional=None,
    service=None,
    actor=None,
    reason: str = "",
) -> dict:
    from apps.tenants.context import tenant_context

    from . import google_sync, services

    with tenant_context(tenant):
        appointment = services.reschedule_appointment(
            tenant=tenant,
            appointment=appointment,
            actor=actor,
            start_at=start_at,
            professional=professional,
            service=service,
            reason=reason,
            enforce_permission=actor is not None,
        )
        if appointment.sync_status == Appointment.SyncStatus.PENDING:
            google_sync.perform_sync(tenant, appointment, "update")
            appointment.refresh_from_db()
        return {
            "appointment": appointment,
            "confirmed": appointment.status != Appointment.Status.CANCELLED,
            "pending": appointment.sync_status == Appointment.SyncStatus.FAILED,
            "sync_status": appointment.sync_status,
            "error": appointment.sync_last_error if appointment.sync_status == Appointment.SyncStatus.FAILED else "",
        }


def cancel_booking(*, tenant, appointment: Appointment, actor=None, reason: str = "") -> dict:
    from apps.tenants.context import tenant_context

    from . import google_sync, services

    with tenant_context(tenant):
        appointment = services.cancel_appointment(
            tenant=tenant,
            appointment=appointment,
            actor=actor,
            reason=reason,
            enforce_permission=actor is not None,
        )
        if appointment.sync_status == Appointment.SyncStatus.PENDING:
            google_sync.perform_sync(tenant, appointment, "delete")
            appointment.refresh_from_db()
        return {
            "appointment": appointment,
            "cancelled": appointment.status == Appointment.Status.CANCELLED,
            "pending": appointment.sync_status == Appointment.SyncStatus.FAILED,
            "sync_status": appointment.sync_status,
            "error": appointment.sync_last_error if appointment.sync_status == Appointment.SyncStatus.FAILED else "",
        }


def active_appointments_for_contact(tenant, contact):
    return (
        Appointment.objects.filter(
            tenant=tenant,
            contact=contact,
            status__in=Appointment.ACTIVE_STATUSES,
        )
        .select_related("service", "professional", "contact")
        .order_by("start_at", "id")
    )


def describe_appointment(appointment: Appointment) -> dict:
    local_start = timezone.localtime(appointment.start_at)
    local_end = timezone.localtime(appointment.end_at)
    return {
        "public_id": str(appointment.public_id),
        "service": appointment.service.name,
        "professional": appointment.professional.full_name,
        "start_local": f"{local_start:%d/%m/%Y %H:%M}",
        "end_local": f"{local_end:%H:%M}",
        "start_iso": appointment.start_at.isoformat(),
        "status": appointment.status,
        "status_label": appointment.get_status_display(),
        "sync_status": appointment.sync_status,
    }
