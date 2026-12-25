import json
from datetime import time, timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.appointments import services
from apps.appointments.models import (
    Appointment,
    AppointmentStatusHistory,
    Availability,
    Professional,
    Service,
)
from apps.appointments.tasks import scan_reminders, send_reminder
from apps.crm import services as crm_services
from apps.crm.models import Activity
from apps.notifications.models import Notification
from apps.tenants.context import tenant_context
from apps.whatsapp import services as whatsapp_services
from apps.whatsapp.models import Conversation, Message, WhatsAppAccount
from apps.whatsapp.providers import http
from apps.whatsapp.providers.http import HttpResponseData
from tests.factories import add_user_to, open_session

pytestmark = pytest.mark.django_db


def fake_meta_response(message_id="wamid.out-1"):
    return HttpResponseData(200, {"messages": [{"id": message_id}]}, json.dumps({}))


@pytest.fixture
def meta_send(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return fake_meta_response(f"wamid.out-{len(calls)}")

    monkeypatch.setattr(http, "request_json", fake_request)
    return calls


def api_auth(user, workspace):
    token, _ = Token.objects.get_or_create(user=user)
    return {
        "HTTP_AUTHORIZATION": f"Token {token.key}",
        "HTTP_X_ORGANIZATION_ID": str(workspace.public_id),
    }


def make_channel(workspace, *, name="Atendimento", phone_number_id="111222333444555"):
    return whatsapp_services.create_channel(
        tenant=workspace.tenant,
        name=name,
        provider=WhatsAppAccount.Provider.META_CLOUD,
        phone_number_id=phone_number_id,
        token="token-secreto-de-teste",
        display_phone="+244923456789",
    )


def make_contact(workspace, *, first_name="Ana", phone="+244923456001", email="ana@cliente.ao"):
    with tenant_context(workspace.tenant):
        return crm_services.create_contact(
            tenant=workspace.tenant,
            first_name=first_name,
            last_name="Silva",
            phone=phone,
            email=email,
            source="manual",
        )


def make_service(workspace, *, name="Consulta", duration=30, price="5000.00", is_active=True):
    return services.create_service(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name=name,
        description="Servico de teste",
        duration_minutes=duration,
        price=price,
        is_active=is_active,
        position=0,
    )


def make_professional(workspace, *, name="Dra. Marta", user=None, is_active=True):
    return services.create_professional(
        tenant=workspace.tenant,
        actor=workspace.owner,
        full_name=name,
        specialty="Clinica geral",
        email="marta@clinica.ao",
        phone="+244900111222",
        user=user,
        is_active=is_active,
    )


def make_availability(workspace, professional, *, weekday=0, start="09:00", end="17:00"):
    return services.create_availability(
        tenant=workspace.tenant,
        actor=workspace.owner,
        professional=professional,
        weekday=weekday,
        start_time=start,
        end_time=end,
        is_active=True,
    )


def next_weekday(weekday: int, hour=10, minute=0):
    now = timezone.localtime()
    days_ahead = (weekday - now.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    target = (now + timedelta(days=days_ahead)).replace(
        hour=hour, minute=minute, second=0, microsecond=0
    )
    return target


def make_open_conversation_with_inbound(workspace, *, channel, contact):
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.create(
            tenant=workspace.tenant,
            channel=channel,
            contact=contact,
            status=Conversation.Status.OPEN,
            is_unread=True,
            last_message_at=timezone.now(),
            last_message_preview="Ola",
        )
        Message.objects.create(
            tenant=workspace.tenant,
            conversation=conversation,
            contact=contact,
            direction=Message.Direction.INBOUND,
            sender_type=Message.SenderType.CONTACT,
            message_type=Message.MessageType.TEXT,
            body="Ola",
            provider_message_id=f"wamid.in-{contact.pk}",
        )
        return conversation


def create_appointment_fixture(workspace, *, contact=None, professional=None, service_obj=None, start_at=None, status=Appointment.Status.REQUESTED, ensure_availability=True):
    contact = contact or make_contact(workspace)
    professional = professional or make_professional(workspace)
    service_obj = service_obj or make_service(workspace)
    start_at = start_at or next_weekday(0, 10, 0)  # Monday 10:00
    if ensure_availability:
        weekday = start_at.weekday()
        with tenant_context(workspace.tenant):
            exists = Availability.objects.filter(
                tenant=workspace.tenant, professional=professional, weekday=weekday, is_active=True
            ).exists()
        if not exists:
            make_availability(workspace, professional, weekday=weekday, start="09:00", end="18:00")
    return services.create_appointment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        contact=contact,
        professional=professional,
        service=service_obj,
        start_at=start_at,
        notes="Nota administrativa",
        status=status,
    )
# --- CRUD servicos/profissionais/disponibilidade ----------------------------


def test_crud_servico_profissional_e_disponibilidade(workspace):
    service_obj = make_service(workspace, name="Avaliacao", duration=45, price="10000.00")
    prof = make_professional(workspace, name="Dr. Paulo")

    with tenant_context(workspace.tenant):
        assert Service.objects.count() == 1
        assert service_obj.duration_minutes == 45

    service_obj = services.update_service(
        tenant=workspace.tenant,
        service=service_obj,
        actor=workspace.owner,
        name="Avaliacao Premium",
        price="15000.00",
    )
    assert service_obj.name == "Avaliacao Premium"
    assert str(service_obj.price) == "15000.00"

    prof = services.update_professional(
        tenant=workspace.tenant,
        professional=prof,
        actor=workspace.owner,
        specialty="Dermatologia",
    )
    assert prof.specialty == "Dermatologia"

    availability = make_availability(workspace, prof, weekday=2, start="08:00", end="12:00")
    availability = services.update_availability(
        tenant=workspace.tenant,
        availability=availability,
        actor=workspace.owner,
        end_time="13:00",
    )
    assert str(availability.end_time)[:5] == "13:00"

    # sem marcacoes associadas pode eliminar
    services.delete_availability(tenant=workspace.tenant, availability=availability, actor=workspace.owner)
    services.delete_service(tenant=workspace.tenant, service=service_obj, actor=workspace.owner)
    services.delete_professional(tenant=workspace.tenant, professional=prof, actor=workspace.owner)
    with tenant_context(workspace.tenant):
        assert Service.objects.count() == 0
        assert Professional.objects.count() == 0
        assert Availability.objects.count() == 0


def test_disponibilidade_rejeita_sobreposicao_e_intervalo_invalido(workspace):
    prof = make_professional(workspace)
    make_availability(workspace, prof, weekday=1, start="09:00", end="12:00")
    with pytest.raises(ValidationError):
        make_availability(workspace, prof, weekday=1, start="11:00", end="13:00")
    with pytest.raises(ValidationError):
        services.create_availability(
            tenant=workspace.tenant,
            actor=workspace.owner,
            professional=prof,
            weekday=3,
            start_time="15:00",
            end_time="14:00",
            is_active=True,
        )


# --- Marcacoes: criacao, duracao, historico, conflito -----------------------


def test_criar_marcacao_calcula_fim_regista_historico_e_actividade(workspace):
    contact = make_contact(workspace)
    prof = make_professional(workspace)
    serv = make_service(workspace, duration=45)
    start = next_weekday(0, 10, 0)
    make_availability(workspace, prof, weekday=start.weekday(), start="09:00", end="18:00")

    appointment = services.create_appointment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        contact=contact,
        professional=prof,
        service=serv,
        start_at=start,
        notes="Trazer documento",
    )

    with tenant_context(workspace.tenant):
        appointment = Appointment.objects.select_related("contact", "service", "professional").get(pk=appointment.pk)
        assert appointment.end_at == appointment.start_at + timedelta(minutes=45)
        assert appointment.status == Appointment.Status.REQUESTED
        assert appointment.notes == "Trazer documento"
        history = list(appointment.status_history.order_by("id"))
        assert len(history) == 1
        assert history[0].from_status == ""
        assert history[0].to_status == Appointment.Status.REQUESTED
        activity = Activity.objects.get(contact=contact, type=Activity.Type.APPOINTMENT)
        assert "Marcacao criada" in activity.description
        assert activity.metadata["appointment_id"] == str(appointment.public_id)


def test_conflito_de_horario_para_mesmo_profissional_e_bloqueado(workspace):
    start = next_weekday(1, 11, 0)
    prof = make_professional(workspace)
    serv = make_service(workspace, duration=60)
    make_availability(workspace, prof, weekday=start.weekday(), start="09:00", end="18:00")
    c1 = make_contact(workspace, first_name="Ana", phone="+244923000001", email="a1@c.ao")
    c2 = make_contact(workspace, first_name="Bruno", phone="+244923000002", email="a2@c.ao")

    services.create_appointment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        contact=c1,
        professional=prof,
        service=serv,
        start_at=start,
        status=Appointment.Status.CONFIRMED,
    )

    with pytest.raises(services.AppointmentConflictError):
        services.create_appointment(
            tenant=workspace.tenant,
            actor=workspace.owner,
            contact=c2,
            professional=prof,
            service=serv,
            start_at=start + timedelta(minutes=30),  # sobrepoe
        )

    # profissional diferente no mesmo horario e permitido
    prof2 = make_professional(workspace, name="Dra. Joana")
    make_availability(workspace, prof2, weekday=start.weekday(), start="09:00", end="18:00")
    other = services.create_appointment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        contact=c2,
        professional=prof2,
        service=serv,
        start_at=start + timedelta(minutes=30),
    )
    assert other.pk is not None


def test_marcacao_fora_da_disponibilidade_e_rejeitada(workspace):
    contact = make_contact(workspace)
    prof = make_professional(workspace)
    serv = make_service(workspace, duration=30)
    start = next_weekday(2, 10, 0)  # Wednesday
    make_availability(workspace, prof, weekday=start.weekday(), start="14:00", end="18:00")
    with pytest.raises(ValidationError) as exc:
        services.create_appointment(
            tenant=workspace.tenant,
            actor=workspace.owner,
            contact=contact,
            professional=prof,
            service=serv,
            start_at=start,
        )
    assert "disponibilidade" in str(exc.value).lower()

# --- Transicoes de estado ---------------------------------------------------


def test_transicoes_confirmar_cancelar_remarcar_concluir_no_show(workspace):
    start = next_weekday(3, 9, 0)
    appointment = create_appointment_fixture(workspace, start_at=start)

    appointment = services.confirm_appointment(
        tenant=workspace.tenant, appointment=appointment, actor=workspace.owner
    )
    assert appointment.status == Appointment.Status.CONFIRMED

    new_start = start + timedelta(days=7)
    appointment = services.reschedule_appointment(
        tenant=workspace.tenant,
        appointment=appointment,
        actor=workspace.owner,
        start_at=new_start,
        reason="Pedido do cliente",
    )
    assert appointment.status == Appointment.Status.RESCHEDULED
    assert timezone.localtime(appointment.start_at) == timezone.localtime(new_start)

    appointment = services.complete_appointment(
        tenant=workspace.tenant, appointment=appointment, actor=workspace.owner
    )
    assert appointment.status == Appointment.Status.COMPLETED

    with tenant_context(workspace.tenant):
        history = list(AppointmentStatusHistory.objects.filter(appointment=appointment).order_by("id"))
        assert [h.to_status for h in history] == [
            Appointment.Status.REQUESTED,
            Appointment.Status.CONFIRMED,
            Appointment.Status.RESCHEDULED,
            Appointment.Status.COMPLETED,
        ]


def test_cancelar_regista_motivo_e_bloqueia_transicao_invalida(workspace):
    start = next_weekday(4, 15, 0)
    appointment = create_appointment_fixture(workspace, start_at=start)
    appointment = services.cancel_appointment(
        tenant=workspace.tenant,
        appointment=appointment,
        actor=workspace.owner,
        reason="Cliente indisponivel",
    )
    assert appointment.status == Appointment.Status.CANCELLED
    assert appointment.cancelled_reason == "Cliente indisponivel"
    with pytest.raises(ValidationError):
        services.confirm_appointment(
            tenant=workspace.tenant, appointment=appointment, actor=workspace.owner
        )


def test_no_show(workspace):
    appointment = create_appointment_fixture(workspace, start_at=next_weekday(0, 11, 0))
    appointment = services.mark_no_show(
        tenant=workspace.tenant, appointment=appointment, actor=workspace.owner
    )
    assert appointment.status == Appointment.Status.NO_SHOW


# --- Lembretes, WhatsApp simulado, email ------------------------------------


def test_lembrete_idempotente_e_envio_whatsapp_simulado(workspace, meta_send, settings):
    settings.APPOINTMENT_REMINDER_CHANNELS = ["whatsapp"]
    channel = make_channel(workspace)
    contact = make_contact(workspace, first_name="Lembrete", phone="+244923456789")
    make_open_conversation_with_inbound(workspace, channel=channel, contact=contact)
    appointment = create_appointment_fixture(
        workspace,
        contact=contact,
        start_at=next_weekday(2, 9, 30),
        status=Appointment.Status.CONFIRMED,
    )

    before = len(meta_send)
    result = services.send_appointment_reminder(tenant=workspace.tenant, appointment=appointment)
    assert result["skipped"] is None
    assert result["whatsapp"] is True
    assert len(meta_send) == before + 1

    # idempotente
    result2 = services.send_appointment_reminder(tenant=workspace.tenant, appointment=appointment)
    assert result2["skipped"] == "already_sent"
    assert len(meta_send) == before + 1

    with tenant_context(workspace.tenant):
        appointment.refresh_from_db()
        assert appointment.reminder_sent_at is not None
        activities = list(Activity.objects.filter(contact=contact, type=Activity.Type.APPOINTMENT))
        assert any("Lembrete" in a.description for a in activities)


def test_lembrete_email(workspace, settings, mailoutbox):
    settings.APPOINTMENT_REMINDER_CHANNELS = ["email"]
    contact = make_contact(workspace, first_name="Email", phone="+244923009999", email="lembrete@cliente.ao")
    appointment = create_appointment_fixture(
        workspace, contact=contact, start_at=next_weekday(1, 9, 0), status=Appointment.Status.CONFIRMED
    )
    before = len(mailoutbox)
    result = services.send_appointment_reminder(tenant=workspace.tenant, appointment=appointment)
    assert result["email"] is True
    assert len(mailoutbox) == before + 1
    assert "Lembrete" in mailoutbox[-1].subject
    assert "lembrete@cliente.ao" in mailoutbox[-1].to


def test_scan_due_reminders_agenda_tarefas(workspace, monkeypatch):
    contact = make_contact(workspace, first_name="Scan", phone="+244923007777", email="scan@c.ao")
    prof = make_professional(workspace, name="Prof Scan")
    serv = make_service(workspace)
    now = timezone.now()
    start = now + timedelta(hours=2)
    # Teste determinístico, independente da hora local:
    #  - as regras de disponibilidade não atravessam a meia-noite local, por isso
    #    a marcação (30 min) tem de terminar no mesmo dia local;
    #  - o weekday tem de ser o local (não o UTC), que é o que o serviço valida.
    while timezone.localtime(start).time() >= time(22, 0):
        start += timedelta(minutes=15)
    make_availability(
        workspace,
        prof,
        weekday=timezone.localtime(start).weekday(),
        start="00:00",
        end="23:59",
    )
    appointment = services.create_appointment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        contact=contact,
        professional=prof,
        service=serv,
        start_at=start,
        status=Appointment.Status.CONFIRMED,
    )
    scheduled = []

    def fake_delay(*, tenant_id, appointment_id):
        scheduled.append((tenant_id, appointment_id))

    monkeypatch.setattr("apps.appointments.tasks.send_reminder.delay", fake_delay)
    result = services.scan_due_reminders(tenant=workspace.tenant, now=now)
    assert appointment.pk in result
    assert (workspace.tenant.pk, appointment.pk) in scheduled


def test_task_send_reminder_e_scan_reminders(workspace, meta_send, settings):
    settings.APPOINTMENT_REMINDER_CHANNELS = ["whatsapp"]
    channel = make_channel(workspace)
    contact = make_contact(workspace, first_name="Task", phone="+244923456789")
    make_open_conversation_with_inbound(workspace, channel=channel, contact=contact)
    appointment = create_appointment_fixture(
        workspace, contact=contact, start_at=next_weekday(3, 10, 0), status=Appointment.Status.CONFIRMED
    )
    before = len(meta_send)
    out = send_reminder.run(tenant_id=workspace.tenant.pk, appointment_id=appointment.pk)
    assert out["status"] == "sent"
    assert out["whatsapp"] is True
    assert len(meta_send) == before + 1

    # scan_reminders task (no due items now) should run safely
    out2 = scan_reminders.run()
    assert "scheduled" in out2

# --- Hook e integracao com automacao ---------------------------------------


def test_hook_appointment_created_dispara_workflow(workspace):
    from apps.automation import services as auto_services
    from apps.automation.models import WorkflowExecution, WorkflowNode, WorkflowTrigger

    workflow = auto_services.create_workflow(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Ao criar marcacao",
        trigger_event_type=WorkflowTrigger.EventType.APPOINTMENT_CREATED,
        nodes=[
            {
                "node_type": WorkflowNode.NodeType.ACTION,
                "name": "Notificar",
                "config": {
                    "action": "send_notification",
                    "title": "Marcacao {{appointment.status}}",
                    "user": workspace.owner.email,
                },
            }
        ],
    )
    auto_services.toggle_workflow(tenant=workspace.tenant, workflow=workflow, actor=workspace.owner)

    create_appointment_fixture(workspace, start_at=next_weekday(4, 9, 0))

    with tenant_context(workspace.tenant):
        execution = WorkflowExecution.objects.get(trigger_event_type="appointment.created")
        assert execution.status == WorkflowExecution.Status.SUCCESS
        assert Notification.objects.filter(title="Marcacao requested").exists()


def test_create_appointment_from_action(workspace):
    contact = make_contact(workspace, first_name="Acao", phone="+244923001234")
    prof = make_professional(workspace, name="Prof Acao")
    serv = make_service(workspace, name="Servico Acao", duration=30)
    start = next_weekday(0, 14, 0)
    make_availability(workspace, prof, weekday=start.weekday(), start="09:00", end="18:00")

    appointment = services.create_appointment_from_action(
        tenant=workspace.tenant,
        actor=None,
        config={
            "contact": str(contact.public_id),
            "professional": str(prof.pk),
            "service": serv.name,
            "start_at": start.isoformat(),
            "notes": "Criada por automacao",
        },
        payload={},
    )

    assert appointment.public_id
    with tenant_context(workspace.tenant):
        appointment.refresh_from_db()
        assert appointment.contact_id == contact.pk
        assert appointment.professional_id == prof.pk
        assert appointment.service_id == serv.pk
        assert appointment.notes == "Criada por automacao"


# --- Permissoes e isolamento tenant ----------------------------------------


def test_permissoes_e_isolamento_tenant(workspace, other_workspace):
    contact = make_contact(workspace)
    prof = make_professional(workspace)
    serv = make_service(workspace)
    start = next_weekday(1, 10, 0)
    make_availability(workspace, prof, weekday=start.weekday(), start="09:00", end="18:00")

    viewer = add_user_to(workspace, "viewer@appointments.ao", "analyst")
    with pytest.raises(PermissionDenied):
        services.create_appointment(
            tenant=workspace.tenant,
            actor=viewer.user,
            contact=contact,
            professional=prof,
            service=serv,
            start_at=start,
        )

    # isolamento: outro tenant nao ve/nao mexe
    other_tenant = other_workspace.tenant
    other_contact = None
    with tenant_context(other_tenant):
        other_contact = crm_services.create_contact(
            tenant=other_tenant, first_name="Outro", phone="+244999888777"
        )
    appointment = services.create_appointment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        contact=contact,
        professional=prof,
        service=serv,
        start_at=start,
    )
    with tenant_context(other_tenant):
        assert Appointment.objects.count() == 0
        assert Service.objects.count() == 0
    assert other_contact.pk is not None
    # tentativa cruzada deve falhar
    from apps.tenants.exceptions import TenantError
    with pytest.raises(TenantError):
        services.cancel_appointment(
            tenant=other_tenant, appointment=appointment, actor=workspace.owner
        )

# --- API -------------------------------------------------------------------


def test_api_agenda_criar_listar_filtrar_conflito_e_patch(workspace, client):
    contact = make_contact(workspace, first_name="Api", phone="+244923100100")
    prof = make_professional(workspace, name="Prof API")
    serv = make_service(workspace, name="Servico API", duration=30)
    start = next_weekday(0, 10, 0)
    make_availability(workspace, prof, weekday=start.weekday(), start="09:00", end="18:00")
    headers = api_auth(workspace.owner, workspace)

    create = client.post(
        "/api/v1/appointments/",
        data=json.dumps({
            "contact": str(contact.public_id),
            "professional": prof.pk,
            "service": serv.pk,
            "start_at": start.isoformat(),
            "notes": "Nota API",
        }),
        content_type="application/json",
        **headers,
    )
    assert create.status_code == 201
    body = create.json()
    assert body["contact"]["public_id"] == str(contact.public_id)
    assert body["status"] == "requested"
    appointment_id = body["public_id"]

    # listagem com filtros
    listing = client.get(
        f"/api/v1/appointments/?professional={prof.pk}&status=requested",
        **headers,
    )
    assert listing.status_code == 200
    payload = listing.json()
    assert payload["count"] == 1
    assert payload["results"][0]["public_id"] == appointment_id
    # filtros de data aceites
    day = timezone.localtime(start).date().isoformat()
    listing_date = client.get(f"/api/v1/appointments/?from={day}&to={day}", **headers)
    assert listing_date.status_code == 200

    # conflito
    conflict = client.post(
        "/api/v1/appointments/",
        data=json.dumps({
            "contact": str(contact.public_id),
            "professional": prof.pk,
            "service": serv.pk,
            "start_at": start.isoformat(),
        }),
        content_type="application/json",
        **headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "appointment_conflict"

    # patch status
    patch = client.patch(
        f"/api/v1/appointments/{appointment_id}/",
        data=json.dumps({"status": "confirmed"}),
        content_type="application/json",
        **headers,
    )
    assert patch.status_code == 200
    assert patch.json()["status"] == "confirmed"

    # detalhe
    detail = client.get(f"/api/v1/appointments/{appointment_id}/", **headers)
    assert detail.status_code == 200
    assert len(detail.json()["history"]) >= 2


def test_api_reminder_e_permissao(workspace, client, meta_send, settings):
    settings.APPOINTMENT_REMINDER_CHANNELS = ["whatsapp"]
    channel = make_channel(workspace)
    contact = make_contact(workspace, first_name="ApiRem", phone="+244923456789")
    make_open_conversation_with_inbound(workspace, channel=channel, contact=contact)
    appointment = create_appointment_fixture(
        workspace, contact=contact, start_at=next_weekday(2, 10, 0), status=Appointment.Status.CONFIRMED
    )

    viewer = add_user_to(workspace, "viewer-api@appointments.ao", "analyst")
    denied = client.post(
        f"/api/v1/appointments/{appointment.public_id}/remind/",
        data=json.dumps({}),
        content_type="application/json",
        **api_auth(viewer.user, workspace),
    )
    assert denied.status_code == 403

    before = len(meta_send)
    ok = client.post(
        f"/api/v1/appointments/{appointment.public_id}/remind/",
        data=json.dumps({}),
        content_type="application/json",
        **api_auth(workspace.owner, workspace),
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "sent"
    assert ok.json()["whatsapp"] is True
    assert len(meta_send) == before + 1


def test_api_crud_servicos_profissionais_disponibilidade(workspace, client):
    headers = api_auth(workspace.owner, workspace)
    # servico
    r = client.post(
        "/api/v1/services/",
        data=json.dumps({"name": "API Servico", "duration_minutes": 30, "price": "2000.00"}),
        content_type="application/json",
        **headers,
    )
    assert r.status_code == 201
    service_id = r.json()["id"]

    # profissional
    r = client.post(
        "/api/v1/professionals/",
        data=json.dumps({"full_name": "Prof API 2", "specialty": "Geral"}),
        content_type="application/json",
        **headers,
    )
    assert r.status_code == 201
    prof_id = r.json()["id"]

    # disponibilidade
    r = client.post(
        "/api/v1/availabilities/",
        data=json.dumps({"professional": prof_id, "weekday": 0, "start_time": "09:00", "end_time": "17:00"}),
        content_type="application/json",
        **headers,
    )
    assert r.status_code == 201
    avail_id = r.json()["id"]

    # list
    assert client.get("/api/v1/services/", **headers).status_code == 200
    assert client.get("/api/v1/professionals/", **headers).status_code == 200
    assert client.get(f"/api/v1/availabilities/?professional={prof_id}", **headers).status_code == 200

    # patch/delete
    assert client.patch(f"/api/v1/services/{service_id}/", data=json.dumps({"name": "API Servico 2"}), content_type="application/json", **headers).status_code == 200
    assert client.patch(f"/api/v1/professionals/{prof_id}/", data=json.dumps({"specialty": "Nova"}), content_type="application/json", **headers).status_code == 200
    assert client.patch(f"/api/v1/availabilities/{avail_id}/", data=json.dumps({"end_time": "18:00"}), content_type="application/json", **headers).status_code == 200

    assert client.delete(f"/api/v1/availabilities/{avail_id}/", **headers).status_code == 204
    assert client.delete(f"/api/v1/services/{service_id}/", **headers).status_code == 204
    assert client.delete(f"/api/v1/professionals/{prof_id}/", **headers).status_code == 204

# --- UI --------------------------------------------------------------------


def test_ui_agenda_e_detalhe_e_criar_marcacao(workspace):
    client = Client()
    open_session(client, workspace.owner, workspace)
    contact = make_contact(workspace, first_name="UI", phone="+244923222333")
    prof = make_professional(workspace, name="Prof UI")
    serv = make_service(workspace, name="Servico UI", duration=30)
    start = next_weekday(1, 9, 0)
    make_availability(workspace, prof, weekday=start.weekday(), start="08:00", end="18:00")

    # agenda vazia
    resp = client.get(reverse("appointments:agenda"))
    assert resp.status_code == 200
    assert "Marcações" in resp.content.decode("utf-8")

    # criar
    resp = client.post(
        reverse("appointments:appointment_create"),
        data={
            "contact": contact.pk,
            "professional": prof.pk,
            "service": serv.pk,
            "start_at": start.strftime("%Y-%m-%dT%H:%M"),
            "notes": "Nota UI",
        },
        follow=True,
    )
    assert resp.status_code == 200

    with tenant_context(workspace.tenant):
        appointment = Appointment.objects.get(contact=contact)
        assert appointment.notes == "Nota UI"

    # detalhe
    detail = client.get(reverse("appointments:appointment_detail", args=[appointment.public_id]))
    assert detail.status_code == 200
    html = detail.content.decode("utf-8")
    assert "Prof UI" in html
    assert "Servico UI" in html

    # confirmar
    resp = client.post(reverse("appointments:appointment_confirm", args=[appointment.public_id]), follow=True)
    assert resp.status_code == 200
    with tenant_context(workspace.tenant):
        appointment.refresh_from_db()
        assert appointment.status == Appointment.Status.CONFIRMED


def test_ui_permissao_manage(workspace):
    viewer = add_user_to(workspace, "viewer-ui@appointments.ao", "analyst")
    client = Client()
    open_session(client, viewer.user, workspace)
    resp = client.get(reverse("appointments:service_list"))
    assert resp.status_code == 200  # pode ver
    resp = client.post(reverse("appointments:service_create"), data={"name": "X", "duration_minutes": 30, "position": 0})
    assert resp.status_code == 403
