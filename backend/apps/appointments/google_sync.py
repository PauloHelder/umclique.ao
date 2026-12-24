"""Sincronização unidirecional UmClique -> Google Calendar.

O UmClique é sempre a fonte de verdade. Este módulo garante:
- apenas calendários explicitamente associados ao profissional são escritos;
- `eventId` estável por marcação (sem duplicados em retries);
- estados visíveis (`pending`/`failed`/`synced`) e erro seguro, sem tokens;
- confirmação apenas depois de uma sincronização bem-sucedida;
- disponibilidade externa (free/busy) bloqueia horários externos.
"""

from __future__ import annotations

import logging
import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import google_calendar
from .google_calendar import GoogleAuthExpiredError, GoogleCalendarError
from .models import (
    Appointment,
    AppointmentStatusHistory,
    GoogleCalendarConnection,
    ProfessionalCalendar,
)

logger = logging.getLogger(__name__)


class ExternalAvailabilityUnavailableError(ValidationError):
    """Google indisponível/expirado: não é possível verificar a disponibilidade externa.

    Diferente de "horário ocupado" (bloqueio duro), este erro deixa a marcação
    avançar como pendente/sem confirmação (fonte de verdade = UmClique), sem
    oferecer nem confirmar horários falsos.
    """


def active_calendars(tenant, professional) -> list[ProfessionalCalendar]:
    if professional is None:
        return []
    return list(
        ProfessionalCalendar.objects.filter(
            tenant=tenant,
            professional=professional,
            is_active=True,
        )
        .select_related("connection")
        .order_by("id")
    )


def sync_required(tenant, appointment: Appointment) -> bool:
    return bool(active_calendars(tenant, appointment.professional))


def _mark_pending(tenant, appointment: Appointment, *, pending_confirmation: bool = False) -> None:
    if not appointment.sync_token:
        appointment.sync_token = uuid.uuid4().hex
    appointment.sync_status = Appointment.SyncStatus.PENDING
    if pending_confirmation:
        appointment.sync_pending_confirmation = True


def enqueue_sync(*, tenant_id: int, appointment_id: int, action: str) -> None:
    """Enfileira a sincronização apenas depois do commit da transacção."""
    from .tasks import sync_google_calendar

    def _dispatch():
        try:
            sync_google_calendar.delay(
                tenant_id=tenant_id,
                appointment_id=appointment_id,
                action=action,
            )
        except Exception:
            logger.exception(
                "Falha ao enfileirar sincronização Google da marcação %s (tenant %s)",
                appointment_id,
                tenant_id,
            )

    transaction.on_commit(_dispatch)


def prepare_create(tenant, appointment: Appointment, *, pending_confirmation=None) -> bool:
    """Marca a marcação como pendente de sincronização, se aplicável."""
    if not sync_required(tenant, appointment):
        return False
    if pending_confirmation is None:
        pending_confirmation = appointment.status == Appointment.Status.CONFIRMED
    _mark_pending(tenant, appointment, pending_confirmation=pending_confirmation)
    return True


def prepare_update(tenant, appointment: Appointment) -> bool:
    if not sync_required(tenant, appointment) and not (
        appointment.google_synced_calendar_ids or appointment.google_event_id
    ):
        return False
    if not sync_required(tenant, appointment):
        # Deixou de existir calendário associado: remover evento antigo se existir.
        appointment.sync_status = Appointment.SyncStatus.PENDING
        appointment.sync_token = appointment.sync_token or uuid.uuid4().hex
        return True
    _mark_pending(tenant, appointment)
    return True


def prepare_delete(tenant, appointment: Appointment) -> bool:
    if not sync_required(tenant, appointment) and not (
        appointment.google_synced_calendar_ids or appointment.google_event_id
    ):
        return False
    appointment.sync_status = Appointment.SyncStatus.PENDING
    appointment.sync_token = appointment.sync_token or uuid.uuid4().hex
    return True


def _safe_error_message(exc: Exception) -> str:
    message = getattr(exc, "message", None) or str(exc)
    message = str(message or "Falha ao sincronizar com o Google Calendar.")
    # Nunca expor tokens nem payloads HTTP.
    for marker in ("Bearer ", "access_token", "refresh_token", "client_secret"):
        if marker.lower() in message.lower():
            return "Falha ao sincronizar com o Google Calendar."
    return message[:500]


def _mark_failure(tenant, appointment: Appointment, exc: Exception, connections) -> None:
    message = _safe_error_message(exc)
    now = timezone.now()
    appointment.sync_status = Appointment.SyncStatus.FAILED
    appointment.sync_attempts = (appointment.sync_attempts or 0) + 1
    appointment.sync_last_attempt_at = now
    appointment.sync_last_error = message
    if exc.__class__ is GoogleAuthExpiredError or isinstance(exc, GoogleAuthExpiredError):
        appointment.sync_pending_confirmation = True
    appointment.save(
        update_fields=[
            "sync_status",
            "sync_attempts",
            "sync_last_attempt_at",
            "sync_last_error",
            "sync_pending_confirmation",
            "updated_at",
        ]
    )
    for connection in connections:
        connection.status = (
            GoogleCalendarConnection.Status.EXPIRED
            if isinstance(exc, GoogleAuthExpiredError)
            else GoogleCalendarConnection.Status.ERROR
        )
        connection.last_error = message
        connection.save(update_fields=["status", "last_error", "updated_at"])
    logger.warning(
        "Sincronização Google falhou para a marcação %s (tenant %s): %s",
        appointment.public_id,
        tenant.pk,
        message,
    )


def _validate_connection(connection: GoogleCalendarConnection) -> None:
    if connection is None:
        raise GoogleAuthExpiredError(
            "A organização não tem ligação activa ao Google Calendar. Ligue em Marcações › Google Calendar."
        )
    if connection.status == GoogleCalendarConnection.Status.DISCONNECTED:
        raise GoogleAuthExpiredError(
            "A ligação ao Google Calendar foi desligada. Volta a ligar em Marcações › Google Calendar."
        )
    if not connection.has_credentials:
        raise GoogleAuthExpiredError(
            "A ligação ao Google Calendar não tem credenciais. Reautoriza em Marcações › Google Calendar."
        )


def _confirm_after_sync(tenant, appointment: Appointment) -> None:
    """Confirma a marcação pendente apenas depois de o evento ser escrito."""
    if not appointment.sync_pending_confirmation:
        return
    if appointment.status not in (
        Appointment.Status.REQUESTED,
        Appointment.Status.RESCHEDULED,
    ):
        appointment.sync_pending_confirmation = False
        return
    previous = appointment.status
    appointment.status = Appointment.Status.CONFIRMED
    appointment.sync_pending_confirmation = False
    appointment.save(
        update_fields=["status", "sync_pending_confirmation", "updated_at"]
    )
    AppointmentStatusHistory.objects.create(
        tenant=tenant,
        appointment=appointment,
        from_status=previous,
        to_status=Appointment.Status.CONFIRMED,
        actor=None,
        reason="Confirmada após sincronização com o Google Calendar.",
    )
    try:
        from . import services

        with transaction.atomic():
            services._notify_status_change(
                tenant=tenant, appointment=appointment, actor=None, event="confirmed"
            )
    except Exception:
        logger.exception(
            "Falha ao notificar confirmação da marcação %s", appointment.public_id
        )


def perform_sync(tenant, appointment: Appointment, action: str = "update") -> bool:
    """Executa a sincronização de forma idempotente. Devolve True em sucesso."""
    appointment = (
        Appointment.objects.select_related("contact", "professional", "service")
        .filter(pk=appointment.pk, tenant=tenant)
        .first()
    )
    if appointment is None:
        return False
    links = active_calendars(tenant, appointment.professional)
    connections = list({link.connection_id: link.connection for link in links}.values())
    old_calendar_ids = list(appointment.google_synced_calendar_ids or [])
    now = timezone.now()

    if action == "delete" or appointment.status == Appointment.Status.CANCELLED:
        if not old_calendar_ids and not appointment.google_event_id:
            if appointment.sync_status != Appointment.SyncStatus.SYNCED:
                appointment.sync_status = Appointment.SyncStatus.NOT_REQUIRED
                appointment.sync_last_error = ""
                appointment.save(update_fields=["sync_status", "sync_last_error", "updated_at"])
            return True
        if not old_calendar_ids:
            old_calendar_ids = [link.google_calendar_id for link in links]
        event_id = appointment.google_event_id or google_calendar.event_id_for(appointment)
        # Usa a ligação actual para apagar; se não existir, tenta qualquer ligação da org.
        connection_by_calendar = {
            link.google_calendar_id: link.connection for link in links if link.is_active
        }
        for calendar_id in old_calendar_ids:
            connection = connection_by_calendar.get(calendar_id)
            if connection is None:
                connection = (
                    GoogleCalendarConnection.objects.filter(
                        tenant=tenant,
                        calendars__google_calendar_id=calendar_id,
                    )
                    .order_by("id")
                    .first()
                    or GoogleCalendarConnection.objects.filter(tenant=tenant).order_by("id").first()
                )
            try:
                _validate_connection(connection)
                google_calendar.delete_event(
                    connection=connection, calendar_id=calendar_id, event_id=event_id
                )
            except GoogleCalendarError as exc:
                _mark_failure(tenant, appointment, exc, [connection] if connection else [])
                return False
        appointment.google_synced_calendar_ids = []
        appointment.sync_status = Appointment.SyncStatus.SYNCED
        appointment.sync_token = uuid.uuid4().hex
        appointment.google_event_id = ""
        appointment.sync_attempts = (appointment.sync_attempts or 0) + 1
        appointment.sync_last_attempt_at = now
        appointment.sync_last_success_at = now
        appointment.sync_last_error = ""
        appointment.sync_pending_confirmation = False
        appointment.save(
            update_fields=[
                "google_synced_calendar_ids",
                "google_event_id",
                "sync_status",
                "sync_token",
                "sync_attempts",
                "sync_last_attempt_at",
                "sync_last_success_at",
                "sync_last_error",
                "sync_pending_confirmation",
                "updated_at",
            ]
        )
        return True

    # create/update
    if not links:
        # Sem calendários associados: não há nada a escrever; limpar eventos antigos.
        if old_calendar_ids:
            old = appointment
            old.status = appointment.status
            # remove eventos antigos com a ligação disponível (se existir)
            for calendar_id in old_calendar_ids:
                connection = (
                    GoogleCalendarConnection.objects.filter(
                        tenant=tenant, calendars__google_calendar_id=calendar_id
                    )
                    .order_by("id")
                    .first()
                )
                if connection is None:
                    continue
                try:
                    _validate_connection(connection)
                    google_calendar.delete_event(
                        connection=connection,
                        calendar_id=calendar_id,
                        event_id=old.google_event_id or google_calendar.event_id_for(old),
                    )
                except GoogleCalendarError:
                    pass
        appointment.google_synced_calendar_ids = []
        appointment.google_event_id = ""
        appointment.sync_status = Appointment.SyncStatus.NOT_REQUIRED
        appointment.sync_last_error = ""
        appointment.sync_attempts = (appointment.sync_attempts or 0) + 1
        appointment.sync_last_attempt_at = now
        appointment.save(
            update_fields=[
                "google_synced_calendar_ids",
                "google_event_id",
                "sync_status",
                "sync_last_error",
                "sync_attempts",
                "sync_last_attempt_at",
                "updated_at",
            ]
        )
        _confirm_after_sync(tenant, appointment)
        return True

    try:
        for link in links:
            _validate_connection(link.connection)
    except GoogleCalendarError as exc:
        _mark_failure(tenant, appointment, exc, connections)
        return False

    event_id = appointment.google_event_id or google_calendar.event_id_for(appointment)
    payload = google_calendar.event_payload_for(appointment)
    new_calendar_ids = [link.google_calendar_id for link in links]

    # Calendários que deixaram de estar associados: remover evento antigo (idempotente).
    for old_id in old_calendar_ids:
        if old_id in new_calendar_ids:
            continue
        for connection in connections:
            if any(link.google_calendar_id == old_id for link in links):
                continue
            try:
                google_calendar.delete_event(
                    connection=connection, calendar_id=old_id, event_id=event_id
                )
            except GoogleCalendarError:
                pass

    try:
        for link in links:
            google_calendar.upsert_event(
                connection=link.connection,
                calendar_id=link.google_calendar_id,
                event_id=event_id,
                payload=payload,
            )
            link.connection.status = GoogleCalendarConnection.Status.CONNECTED
            link.connection.last_error = ""
            link.connection.last_success_at = now
            link.connection.save(
                update_fields=["status", "last_error", "last_success_at", "updated_at"]
            )
    except GoogleCalendarError as exc:
        _mark_failure(tenant, appointment, exc, connections)
        return False

    appointment.google_event_id = event_id
    appointment.google_synced_calendar_ids = new_calendar_ids
    appointment.sync_status = Appointment.SyncStatus.SYNCED
    appointment.sync_token = uuid.uuid4().hex
    appointment.sync_attempts = (appointment.sync_attempts or 0) + 1
    appointment.sync_last_attempt_at = now
    appointment.sync_last_success_at = now
    appointment.sync_last_error = ""
    appointment.save(
        update_fields=[
            "google_event_id",
            "google_synced_calendar_ids",
            "sync_status",
            "sync_token",
            "sync_attempts",
            "sync_last_attempt_at",
            "sync_last_success_at",
            "sync_last_error",
            "updated_at",
        ]
    )
    _confirm_after_sync(tenant, appointment)
    appointment.refresh_from_db()
    return True


def retry_sync(*, tenant, appointment: Appointment, actor=None, membership=None) -> Appointment:
    """Retry único e autorizado para uma sincronização falhada."""
    from . import services

    services._assert_tenant(tenant, appointment, "A marcação")
    if actor is None:
        raise ValidationError("É necessária autorização para repetir a sincronização.")
    services._require_permission(tenant, actor, membership, "appointments.manage")
    appointment = (
        Appointment.objects.select_related("contact", "professional", "service")
        .filter(pk=appointment.pk, tenant=tenant)
        .first()
    )
    if appointment is None:
        raise ValidationError("Marcação não encontrada nesta organização.")
    if appointment.sync_status != Appointment.SyncStatus.FAILED:
        raise ValidationError("Só é possível repetir uma sincronização que falhou.")
    if appointment.status not in Appointment.ACTIVE_STATUSES and appointment.status != Appointment.Status.CANCELLED:
        raise ValidationError("Esta marcação já não pode ser sincronizada.")
    action = "delete" if appointment.status == Appointment.Status.CANCELLED else (
        "update" if appointment.google_event_id else "create"
    )
    perform_sync(tenant, appointment, action)
    appointment.refresh_from_db()
    return appointment


def external_busy_intervals(
    tenant,
    professional,
    start,
    end,
    *,
    ignore_appointment_public_id: str = "",
) -> list[tuple]:
    """Intervalos ocupados em calendários Google associados ao profissional."""
    links = active_calendars(tenant, professional)
    if not links:
        return []
    by_connection: dict[int, tuple[GoogleCalendarConnection, list[str]]] = {}
    for link in links:
        entry = by_connection.setdefault(
            link.connection_id, (link.connection, [])
        )
        entry[1].append(link.google_calendar_id)
    intervals: list[tuple] = []
    for connection, calendar_ids in by_connection.values():
        try:
            _validate_connection(connection)
            if google_calendar.is_simulated():
                busy = google_calendar.get_free_busy(
                    connection=connection,
                    calendar_ids=calendar_ids,
                    time_min=start,
                    time_max=end,
                )
                # No adaptador simulado, os eventos criados pelo próprio UmClique
                # não devem bloquear a própria marcação (ex.: remarcação).
                own_slots = set()
                for key, entry in (connection.simulated_events or {}).items():
                    if not isinstance(entry, dict):
                        continue
                    if entry.get("calendar_id") not in calendar_ids:
                        continue
                    prop = (
                        (entry.get("event") or {})
                        .get("extendedProperties", {})
                        .get("private", {})
                        .get("umclique_appointment_id")
                    )
                    if prop and prop == ignore_appointment_public_id:
                        own_slots.add(key)
                for calendar_id in calendar_ids:
                    busy[calendar_id] = []
                for key, entry in (connection.simulated_events or {}).items():
                    if key in own_slots or not isinstance(entry, dict):
                        continue
                    cal = entry.get("calendar_id")
                    if cal not in calendar_ids:
                        continue
                    event = entry.get("event") or {}
                    ev_start = google_calendar._parse_rfc3339(
                        (event.get("start") or {}).get("dateTime", "")
                    )
                    ev_end = google_calendar._parse_rfc3339(
                        (event.get("end") or {}).get("dateTime", "")
                    )
                    if ev_start and ev_end and ev_start < end and ev_end > start:
                        busy.setdefault(cal, []).append(
                            {"start": ev_start, "end": ev_end}
                        )
                for link in links:
                    if link.connection_id != connection.pk:
                        continue
                    if link.google_calendar_id not in calendar_ids:
                        continue
                    for interval in link.simulated_busy or []:
                        s = google_calendar._parse_rfc3339(str(interval.get("start") or ""))
                        e = google_calendar._parse_rfc3339(str(interval.get("end") or ""))
                        if s and e and s < end and e > start:
                            busy.setdefault(link.google_calendar_id, []).append(
                                {"start": s, "end": e}
                            )
            else:
                busy = google_calendar.get_free_busy(
                    connection=connection,
                    calendar_ids=calendar_ids,
                    time_min=start,
                    time_max=end,
                )
        except GoogleCalendarError as exc:
            connection.status = (
                GoogleCalendarConnection.Status.EXPIRED
                if isinstance(exc, GoogleAuthExpiredError)
                else GoogleCalendarConnection.Status.ERROR
            )
            connection.last_error = _safe_error_message(exc)
            connection.save(update_fields=["status", "last_error", "updated_at"])
            raise ExternalAvailabilityUnavailableError(
                "Não foi possível verificar a disponibilidade no Google Calendar. "
                "Tenta novamente ou escolhe outro horário."
            ) from None
        for items in busy.values():
            for item in items:
                s, e = item.get("start"), item.get("end")
                if s and e and s < end and e > start:
                    intervals.append((s, e))
    intervals.sort(key=lambda pair: pair[0])
    return intervals
