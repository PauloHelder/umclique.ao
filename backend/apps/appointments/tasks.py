"""Tasks Celery de Appointments (API_SPECIFICATION.md 5).

`appointments.send_reminder` recebe `appointment_id` e `tenant_id`, e idempotente
(`reminder_sent_at`) e repete com backoff em falhas temporarias.
`appointments.scan_reminders` e a tarefa periodica (beat) que percorre os tenants
activos e agenda os lembretes dentro da janela configurada.
"""

import logging
import uuid

from celery import shared_task
from django.utils import timezone

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant
from apps.tenants.tasks import TenantTask

from . import services
from .models import Appointment

logger = logging.getLogger(__name__)


def _find_appointment(appointment_id):
    if isinstance(appointment_id, Appointment):
        return Appointment.objects.filter(pk=appointment_id.pk).first()
    if isinstance(appointment_id, int):
        return Appointment.objects.filter(pk=appointment_id).first()
    text = str(appointment_id or "").strip()
    if not text:
        return None
    if text.isdigit():
        return Appointment.objects.filter(pk=int(text)).first()
    try:
        public_id = uuid.UUID(text)
    except ValueError:
        return None
    return Appointment.objects.filter(public_id=public_id).first()


@shared_task(name="appointments.send_reminder", base=TenantTask, bind=True, max_retries=3)
def send_reminder(self, *, tenant_id, appointment_id):
    """Envia o lembrete de uma marcacao de forma idempotente."""
    tenant = Tenant._default_manager.get(pk=tenant_id)
    try:
        with tenant_context(tenant):
            appointment = _find_appointment(appointment_id)
            if appointment is None:
                logger.warning(
                    "Lembrete ignorado: marcacao %s nao encontrada (tenant %s).",
                    appointment_id,
                    tenant_id,
                )
                return {"status": "missing", "appointment_id": appointment_id}
            if appointment.status not in Appointment.ACTIVE_STATUSES:
                return {
                    "status": "skipped",
                    "reason": "inactive",
                    "appointment_id": appointment.pk,
                }
            if appointment.reminder_sent_at is not None:
                return {
                    "status": "skipped",
                    "reason": "already_sent",
                    "appointment_id": appointment.pk,
                }
            result = services.send_appointment_reminder(
                tenant=tenant, appointment=appointment
            )
    except Exception as exc:
        if (
            not getattr(self.request, "is_eager", False)
            and self.request.retries < self.max_retries
        ):
            countdown = min(60 * (2 ** self.request.retries), 600)
            logger.warning(
                "Falha ao enviar lembrete da marcacao %s (tenant %s); nova tentativa em %ss.",
                appointment_id,
                tenant_id,
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown) from exc
        logger.exception(
            "Falha definitiva ao enviar lembrete da marcacao %s (tenant %s).",
            appointment_id,
            tenant_id,
        )
        return {"status": "failed", "appointment_id": appointment_id}
    if result.get("skipped"):
        return {
            "status": "skipped",
            "reason": result["skipped"],
            "appointment_id": result["appointment_id"],
        }
    return {
        "status": "sent",
        "appointment_id": result["appointment_id"],
        "public_id": result["public_id"],
        "whatsapp": result["whatsapp"],
        "email": result["email"],
    }


@shared_task(
    name="appointments.sync_google_calendar",
    base=TenantTask,
    bind=True,
    max_retries=0,
)
def sync_google_calendar(self, *, tenant_id, appointment_id, action="update"):
    """Sincroniza uma marcação com o Google Calendar (idempotente por eventId)."""
    from . import google_sync

    tenant = Tenant._default_manager.get(pk=tenant_id)
    try:
        with tenant_context(tenant):
            appointment = _find_appointment(appointment_id)
            if appointment is None:
                return {"status": "missing", "appointment_id": appointment_id}
            ok = google_sync.perform_sync(tenant, appointment, action)
            appointment.refresh_from_db(fields=["sync_status", "status"])
            return {
                "status": "synced" if ok else "failed",
                "appointment_id": appointment.pk,
                "sync_status": appointment.sync_status,
                "appointment_status": appointment.status,
            }
    except Exception:
        logger.exception(
            "Falha inesperada ao sincronizar marcação %s com Google Calendar (tenant %s).",
            appointment_id,
            tenant_id,
        )
        return {"status": "failed", "appointment_id": appointment_id}


@shared_task(name="appointments.scan_reminders")
def scan_reminders():
    """Tarefa periodica: agenda lembretes para todos os tenants activos."""
    now = timezone.now()
    total = 0
    for tenant in Tenant._default_manager.filter(status=Tenant.Status.ACTIVE):
        with tenant_context(tenant):
            total += len(services.scan_due_reminders(tenant=tenant, now=now))
    return {"scheduled": total}
