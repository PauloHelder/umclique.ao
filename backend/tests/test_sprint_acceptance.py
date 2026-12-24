"""Acceptance tests do Sprint (whatsapp + IA + agenda + Google Calendar + Omnichat).

Cenários pedidos no PRD (adapters simulados, sem clientes reais):
- webhook sintético válido → uma conversa, uma resposta e replay idempotente;
- handoff sem resposta tardia da IA e reautorização humana;
- resposta só com fontes da KB do próprio tenant, sem preços inventados;
- reserva com opções reais, evento Google apenas após resultado consistente;
- conflito no mesmo recurso (uma reserva vence, a outra recebe alternativas);
- indisponibilidade/expiração do Google → pendente, sem confirmação falsa;
- retry sem duplicar eventos; remarcar/cancelar actualizam evento e histórico;
- isolamento multi-tenant e credenciais cifradas nunca expostas;
- Omnichat: off-canvas 360–440px, separadores, fecho por teclado e botão,
  contexto preservado, fragmentos HTMX e vista mobile.
"""

from datetime import datetime, time, timedelta

import pytest
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.appointments import booking, google_sync
from apps.appointments import services as appointment_services
from apps.appointments.models import (
    Appointment,
    Availability,
    GoogleCalendarConnection,
    Professional,
    ProfessionalCalendar,
    Service,
)
from apps.crm.services import create_contact
from apps.knowledge import services as knowledge_services
from apps.knowledge.models import AIAgent, AIAgentExecution
from apps.tenants.context import tenant_context
from apps.whatsapp import inbox_services
from apps.whatsapp.models import Conversation, Message
from apps.whatsapp.signals import message_received
from tests.factories import open_session

pytestmark = pytest.mark.django_db


# --- Helpers -----------------------------------------------------------------


def _future_start(*, days_ahead: int = 1, hour: int = 9, minute: int = 0):
    """Data futura com disponibilidade (todos os dias da semana, 08:00-18:00)."""
    date = timezone.localdate() + timedelta(days=days_ahead)
    start = timezone.make_aware(
        datetime.combine(date, time(hour, minute)), timezone.get_current_timezone()
    )
    if start <= timezone.now():
        start += timedelta(days=7)
    return start


def _seed_scheduling(workspace):
    with tenant_context(workspace.tenant):
        contact = create_contact(
            tenant=workspace.tenant,
            actor=workspace.owner,
            first_name="Aceite",
            last_name="Teste",
            phone="+244923000999",
            source="whatsapp",
        )
        professional = Professional.objects.create(
            tenant=workspace.tenant, full_name="Dra. Aceite", is_active=True
        )
        service = Service.objects.create(
            tenant=workspace.tenant, name="Consulta Aceite", duration_minutes=30
        )
        for weekday in range(7):
            Availability.objects.create(
                tenant=workspace.tenant,
                professional=professional,
                weekday=weekday,
                start_time=time(8, 0),
                end_time=time(18, 0),
                is_active=True,
            )
        return contact, professional, service


def _connect_google(
    workspace,
    *,
    professional=None,
    status=GoogleCalendarConnection.Status.CONNECTED,
    busy=None,
    with_credentials=True,
):
    with tenant_context(workspace.tenant):
        connection = GoogleCalendarConnection.objects.create(
            tenant=workspace.tenant,
            status=status,
            google_account_email="calendar-demo@umclique.test",
            connected_by=workspace.owner,
        )
        if with_credentials:
            connection.access_token = "sim-access-token-aceite"
            connection.refresh_token = "sim-refresh-token-aceite"
            connection.token_expires_at = timezone.now() + timedelta(hours=1)
            connection.scopes = "https://www.googleapis.com/auth/calendar"
        connection.save()
        if professional is not None:
            link = ProfessionalCalendar.objects.create(
                tenant=workspace.tenant,
                connection=connection,
                professional=professional,
                google_calendar_id="primary",
                summary="Agenda da organização",
                timezone="Africa/Luanda",
                access_role="owner",
                is_active=True,
            )
            if busy:
                link.simulated_busy = busy
                link.save(update_fields=["simulated_busy", "updated_at"])
        return connection


def _event_keys(connection, appointment):
    connection.refresh_from_db()
    suffix = appointment.public_id.hex
    return [key for key in connection.simulated_events or {} if suffix in key]


# --- Webhook WhatsApp: aceitação, resposta e idempotência --------------------


def test_webhook_sintetico_uma_conversa_uma_resposta_e_replay_idempotente(
    client, workspace, monkeypatch, settings
):
    from apps.whatsapp.providers import http as whatsapp_http
    from apps.whatsapp.providers.http import HttpResponseData
    from tests.test_whatsapp import (
        META_APP_SECRET,
        make_meta_channel,
        meta_message_payload,
        post_meta,
    )

    settings.META_APP_SECRET = META_APP_SECRET
    channel = make_meta_channel(workspace)
    kb = knowledge_services.create_knowledge_base(
        tenant=workspace.tenant, actor=workspace.owner, name="FAQ webhook"
    )
    doc = knowledge_services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="Horário",
        source_type="text",
        content_text="O horário de atendimento é das oito às dezassete, de segunda a sexta.",
    )
    knowledge_services.process_document(tenant=workspace.tenant, document=doc)
    knowledge_services.create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Agente Webhook",
        channel=channel,
        knowledge_base_ids=[kb.pk],
        chat_provider=AIAgent.ChatProvider.OPENAI,
        chat_model="simulated-chat-model",
        chat_api_key="not-used-by-simulator",
    )
    sent = []

    def fake_request(method, url, **kwargs):
        sent.append((method, url, kwargs))
        return HttpResponseData(200, {"messages": [{"id": f"wamid.out-{len(sent)}"}]}, "{}")

    monkeypatch.setattr(whatsapp_http, "request_json", fake_request)

    payload = meta_message_payload(
        text="Qual é o horário de atendimento?"
    )
    first = post_meta(client, payload)
    assert first.status_code == 200
    assert first.json()["status"] in ("processed", "accepted", "pending", "ok")

    with tenant_context(workspace.tenant):
        assert Conversation.objects.filter(channel=channel).count() == 1
        inbound = Message.objects.filter(direction=Message.Direction.INBOUND)
        outbound_ai = Message.objects.filter(
            direction=Message.Direction.OUTBOUND,
            sender_type=Message.SenderType.AI,
        )
        assert inbound.count() == 1
        assert outbound_ai.count() == 1
        assert "horário" in outbound_ai.get().body.lower()

    with tenant_context(workspace.tenant):
        counts_before = (Conversation.objects.count(), Message.objects.count())
    second = post_meta(client, payload)
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    with tenant_context(workspace.tenant):
        assert Conversation.objects.count() == counts_before[0]
        assert Message.objects.count() == counts_before[1]


# --- Handoff: sem resposta tardia da IA + reautorização humana ---------------


def test_handoff_pausa_ia_sem_resposta_tardia_e_reautorizacao_humana(
    workspace, monkeypatch
):
    from tests.test_ai_agents_whatsapp import _create_channel_agent, _inbound_message

    channel, conversation, message = _inbound_message(workspace)
    agent = _create_channel_agent(workspace, channel, "Assistente Handoff")

    execution = knowledge_services.run_agent(
        tenant=workspace.tenant,
        agent=agent,
        conversation=conversation,
        message=message,
        query="Preciso falar com um humano sobre o meu processo.",
    )
    assert execution.status == AIAgentExecution.Status.HANDOFF
    conversation.refresh_from_db()
    assert conversation.ai_paused is True
    assert conversation.assigned_to_id is not None

    queued = []
    monkeypatch.setattr(
        "apps.knowledge.receivers.process_inbound_agent_message.delay",
        lambda **kwargs: queued.append(kwargs),
    )
    with tenant_context(workspace.tenant):
        late_message = Message.objects.create(
            tenant=workspace.tenant,
            conversation=conversation,
            contact=conversation.contact,
            direction=Message.Direction.INBOUND,
            sender_type=Message.SenderType.CONTACT,
            body="Ainda preciso de ajuda",
        )
    message_received.send(
        sender=Message,
        tenant_id=workspace.tenant.pk,
        conversation_id=conversation.pk,
        message_id=late_message.pk,
    )
    assert queued == []

    # Reautorização humana: a IA volta a responder às próximas mensagens.
    inbox_services.resume_ai_conversation(
        tenant=workspace.tenant,
        conversation=conversation,
        actor=workspace.owner,
        organization=workspace.organization,
        membership=workspace.membership,
    )
    conversation.refresh_from_db()
    assert conversation.ai_paused is False
    assert conversation.assigned_to_id is None
    message_received.send(
        sender=Message,
        tenant_id=workspace.tenant.pk,
        conversation_id=conversation.pk,
        message_id=late_message.pk,
    )
    assert len(queued) == 1
    assert queued[0]["agent_id"] == agent.pk


# --- RAG: resposta só com fontes do tenant, sem preço inventado ---------------


def test_resposta_kb_com_fontes_sem_preco_inventado_e_isolamento_tenant(
    workspace, other_workspace
):
    kb = knowledge_services.create_knowledge_base(
        tenant=workspace.tenant, actor=workspace.owner, name="FAQ preços"
    )
    doc = knowledge_services.create_document(
        tenant=workspace.tenant,
        actor=workspace.owner,
        knowledge_base=kb,
        title="Preços",
        source_type="text",
        content_text="A consulta geral custa 5000 Kz. Não trabalhamos aos fins-de-semana.",
    )
    knowledge_services.process_document(tenant=workspace.tenant, document=doc)

    other_kb = knowledge_services.create_knowledge_base(
        tenant=other_workspace.tenant, actor=other_workspace.owner, name="FAQ B"
    )
    other_doc = knowledge_services.create_document(
        tenant=other_workspace.tenant,
        actor=other_workspace.owner,
        knowledge_base=other_kb,
        title="Segredo",
        source_type="text",
        content_text="O preço do outro tenant é 99999 Kz.",
    )
    knowledge_services.process_document(tenant=other_workspace.tenant, document=other_doc)

    agent = knowledge_services.create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Agente Preços",
        knowledge_base_ids=[kb.pk],
    )
    execution = knowledge_services.run_agent(
        tenant=workspace.tenant,
        agent=agent,
        query="Quanto custa a consulta geral? Precisa de 99999 Kz?",
    )
    assert execution.status == AIAgentExecution.Status.SUCCESS
    assert execution.execution_type == AIAgentExecution.ExecutionType.RAG
    assert "5000" in execution.result_summary
    assert "99999" not in execution.result_summary
    assert execution.sources, "A resposta deve indicar as fontes da KB usadas."
    assert all(source["knowledge_base_id"] == kb.pk for source in execution.sources)


# --- Reserva + Google: evento apenas após resultado consistente ---------------


def test_reserva_com_opcoes_reais_e_evento_google_apos_resultado_consistente(
    workspace,
):
    contact, professional, service = _seed_scheduling(workspace)
    _connect_google(workspace, professional=professional)
    start = _future_start()

    result = booking.create_booking(
        tenant=workspace.tenant,
        contact=contact,
        service=service,
        professional=professional,
        start_at=start,
    )
    assert result["confirmed"] is True
    assert result["sync_status"] == Appointment.SyncStatus.SYNCED
    appointment = result["appointment"]
    appointment.refresh_from_db()
    assert appointment.status == Appointment.Status.CONFIRMED
    assert appointment.google_event_id
    with tenant_context(workspace.tenant):
        connection = GoogleCalendarConnection.objects.get(tenant=workspace.tenant)
    assert _event_keys(connection, appointment), "O evento Google deve existir após a confirmação."


def test_reserva_com_google_indisponivel_fica_pendente_sem_confirmacao_falsa(
    workspace,
):
    contact, professional, service = _seed_scheduling(workspace)
    _connect_google(
        workspace,
        professional=professional,
        status=GoogleCalendarConnection.Status.EXPIRED,
        with_credentials=False,
    )
    start = _future_start()

    result = booking.create_booking(
        tenant=workspace.tenant,
        contact=contact,
        service=service,
        professional=professional,
        start_at=start,
    )
    appointment = result["appointment"]
    appointment.refresh_from_db()
    assert result["confirmed"] is False
    assert appointment.status == Appointment.Status.REQUESTED
    assert appointment.sync_status == Appointment.SyncStatus.FAILED
    assert appointment.sync_pending_confirmation is True
    assert result["error"], "O erro seguro deve ser visível para retry/handoff."
    with tenant_context(workspace.tenant):
        connection = GoogleCalendarConnection.objects.get(tenant=workspace.tenant)
        assert connection.simulated_events == {}
        assert "sim-access-token" not in (connection.last_error or "")


def test_retry_autorizado_de_sync_nao_duplica_evento_e_so_repete_uma_vez(
    workspace,
):
    contact, professional, service = _seed_scheduling(workspace)
    _connect_google(workspace, professional=professional)
    start = _future_start()
    result = booking.create_booking(
        tenant=workspace.tenant,
        contact=contact,
        service=service,
        professional=professional,
        start_at=start,
    )
    appointment = result["appointment"]
    with tenant_context(workspace.tenant):
        appointment.sync_status = Appointment.SyncStatus.FAILED
        appointment.sync_last_error = "Falha transiente do Google."
        appointment.save(
            update_fields=["sync_status", "sync_last_error", "updated_at"]
        )
        connection = GoogleCalendarConnection.objects.get(tenant=workspace.tenant)
        events_before = len(connection.simulated_events or {})
        assert events_before == 1

        updated = google_sync.retry_sync(
            tenant=workspace.tenant,
            appointment=appointment,
            actor=workspace.owner,
            membership=workspace.membership,
        )
        assert updated.sync_status == Appointment.SyncStatus.SYNCED
        connection.refresh_from_db()
        assert len(connection.simulated_events or {}) == events_before, (
            "O retry não pode duplicar o evento Google."
        )
        with pytest.raises(ValidationError):
            google_sync.retry_sync(
                tenant=workspace.tenant,
                appointment=updated,
                actor=workspace.owner,
                membership=workspace.membership,
            )


def test_remarcar_e_cancelar_actualizam_evento_historico_e_invalidam_lembretes(
    workspace,
):
    contact, professional, service = _seed_scheduling(workspace)
    _connect_google(workspace, professional=professional)
    start = _future_start()
    result = booking.create_booking(
        tenant=workspace.tenant,
        contact=contact,
        service=service,
        professional=professional,
        start_at=start,
    )
    appointment = result["appointment"]
    with tenant_context(workspace.tenant):
        appointment.reminder_sent_at = timezone.now()
        appointment.save(update_fields=["reminder_sent_at", "updated_at"])

    new_start = start + timedelta(days=3)
    rescheduled = booking.reschedule_booking(
        tenant=workspace.tenant,
        appointment=appointment,
        start_at=new_start,
        reason="Pedido do cliente",
    )
    updated = rescheduled["appointment"]
    updated.refresh_from_db()
    assert updated.status == Appointment.Status.RESCHEDULED
    assert updated.reminder_sent_at is None, "Lembretes antigos devem ser invalidados."
    with tenant_context(workspace.tenant):
        connection = GoogleCalendarConnection.objects.get(tenant=workspace.tenant)
        key = _event_keys(connection, updated)[0]
        event_start = connection.simulated_events[key]["event"]["start"]["dateTime"]
    from django.utils.dateparse import parse_datetime

    assert parse_datetime(event_start) == updated.start_at
    with tenant_context(workspace.tenant):
        history = [
            entry.to_status
            for entry in updated.status_history.order_by("created_at", "id")
        ]
        assert Appointment.Status.RESCHEDULED in history

    cancelled = booking.cancel_booking(
        tenant=workspace.tenant,
        appointment=updated,
        reason="Cliente desistiu",
    )
    assert cancelled["cancelled"] is True
    with tenant_context(workspace.tenant):
        connection.refresh_from_db()
        assert _event_keys(connection, updated) == [], (
            "O cancelamento deve remover o evento Google."
        )
        history = [
            entry.to_status
            for entry in updated.status_history.order_by("created_at", "id")
        ]
        assert Appointment.Status.CANCELLED in history


# --- Disponibilidade externa e conflito no mesmo recurso --------------------


def test_evento_externo_bloqueia_disponibilidade_e_sem_marcacao(workspace):
    contact, professional, service = _seed_scheduling(workspace)
    start = _future_start()
    connection = _connect_google(
        workspace,
        professional=professional,
        busy=[
            {
                "start": start.isoformat(),
                "end": (start + timedelta(minutes=30)).isoformat(),
            }
        ],
    )
    with tenant_context(workspace.tenant):
        slots = booking.list_available_slots(
            tenant=workspace.tenant,
            service=service,
            professional=professional,
            date_from=start.date(),
            days=2,
            limit=100,
        )
        assert all(slot["start_at"] != start for slot in slots), (
            "O horário ocupado no Google não pode ser oferecido."
        )
        with pytest.raises(ValidationError):
            booking.create_booking(
                tenant=workspace.tenant,
                contact=contact,
                service=service,
                professional=professional,
                start_at=start,
            )
        connection.refresh_from_db()
        assert connection.simulated_events == {}


def test_conflito_no_mesmo_recurso_uma_reserva_vence_e_a_outra_recebe_alternativas(
    workspace,
):
    contact, professional, service = _seed_scheduling(workspace)
    _connect_google(workspace, professional=professional)
    start = _future_start()

    first = booking.create_booking(
        tenant=workspace.tenant,
        contact=contact,
        service=service,
        professional=professional,
        start_at=start,
    )
    assert first["confirmed"] is True

    with pytest.raises(appointment_services.AppointmentConflictError):
        booking.create_booking(
            tenant=workspace.tenant,
            contact=contact,
            service=service,
            professional=professional,
            start_at=start,
        )

    with tenant_context(workspace.tenant):
        slots = booking.list_available_slots(
            tenant=workspace.tenant,
            service=service,
            professional=professional,
            date_from=start.date(),
            days=2,
            limit=100,
        )
    assert all(slot["start_at"] != start for slot in slots)
    assert any(slot["start_at"] > start for slot in slots), (
        "A alternativa deve ser outro horário real."
    )


# --- Isolamento multi-tenant e credenciais ---------------------------------


def test_isolamento_tenant_e_credenciais_google_cifradas_sem_exposicao(
    client, workspace, other_workspace
):
    contact, professional, service = _seed_scheduling(workspace)
    connection = _connect_google(workspace, professional=professional)
    appointment = appointment_services.create_appointment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        membership=workspace.membership,
        contact=contact,
        professional=professional,
        service=service,
        start_at=_future_start(),
    )

    open_session(client, workspace.owner, workspace)
    html = client.get(reverse("appointments:google_settings")).content.decode()
    assert "calendar-demo@umclique.test" in html
    assert "sim-access-token-aceite" not in html
    assert "sim-refresh-token-aceite" not in html
    connection.refresh_from_db()
    assert connection.access_token_encrypted != "sim-access-token-aceite"
    assert connection.refresh_token_encrypted != "sim-refresh-token-aceite"

    # Outra organização não vê a ligação nem os dados da primeira.
    other_client = Client()
    open_session(other_client, other_workspace.owner, other_workspace)
    other_html = other_client.get(reverse("appointments:google_settings")).content.decode()
    assert "calendar-demo@umclique.test" not in other_html
    assert "sim-access-token-aceite" not in other_html
    with tenant_context(other_workspace.tenant):
        assert not GoogleCalendarConnection.objects.filter(
            tenant=other_workspace.tenant
        ).exists()

    # Marcacao inacessível noutro tenant.
    other_client.get(
        reverse("appointments:appointment_detail", args=[appointment.public_id])
    )
    assert other_client.get(
        reverse("appointments:appointment_detail", args=[appointment.public_id])
    ).status_code == 404


# --- Omnichat: off-canvas, separadores, fragmentos e mobile -----------------


def test_omnichat_offcanvas_contexto_tabs_htmx_e_mobile(client, workspace):
    from tests.test_inbox import add_message, make_channel, make_conversation

    channel = make_channel(workspace)
    contact, conversation = make_conversation(workspace, channel=channel)
    add_message(workspace, conversation, "Mensagem antiga do cliente")
    kb = knowledge_services.create_knowledge_base(
        tenant=workspace.tenant, actor=workspace.owner, name="FAQ Omnichat"
    )
    knowledge_services.create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Agente Omnichat",
        channel=channel,
        knowledge_base_ids=[kb.pk],
        chat_provider=AIAgent.ChatProvider.OPENAI,
        chat_model="simulated-chat-model",
        chat_api_key="not-used-by-simulator",
    )
    open_session(client, workspace.owner, workspace)

    detail_url = reverse("inbox:conversation_detail", args=[conversation.public_id])
    response = client.get(detail_url)
    html = response.content.decode()
    assert response.status_code == 200

    # 3 painéis no desktop + off-canvas 360–440px à direita.
    assert "lg:grid-cols-[280px_minmax(0,1fr)]" in html
    assert 'id="inbox-context-panel"' in html
    assert 'class="absolute inset-y-0 right-0 flex w-[400px] max-w-[92vw]' in html
    assert 'role="dialog"' in html
    assert 'aria-modal="true"' in html
    assert 'aria-label="Fechar painel de contexto"' in html
    assert '@keydown.escape.window' in html
    assert "closeContext()" in html
    assert "openContext(" in html

    # Separadores e dados iniciais do contexto.
    for label in ("Contacto", "Histórico", "Marcações", "Agente"):
        assert label in html
    assert contact.phone in html
    assert contact.company in html
    assert reverse("crm:contact_detail", args=[contact.public_id]) in html
    assert "Histórico de atribuições" in html

    # HTMX lazy + polling preservados.
    assert reverse("inbox:conversation_context", args=[conversation.public_id]) in html
    assert "hx-trigger=\"every 3000ms\"" in html
    assert reverse("inbox:conversation_list_panel") in html
    # Mobile: lista escondida e navegação de regresso visível.
    assert "lg:hidden" in html
    assert 'class="hidden ' in html
    assert "lg:flex" in html

    marcacoes_url = (
        reverse("inbox:conversation_context", args=[conversation.public_id])
        + "?tab=marcacoes"
    )
    marcacoes = client.get(marcacoes_url)
    assert marcacoes.status_code == 200
    assert "Marcações do contacto" in marcacoes.content.decode()

    agente_url = (
        reverse("inbox:conversation_context", args=[conversation.public_id])
        + "?tab=agente"
    )
    agente = client.get(agente_url)
    assert agente.status_code == 200
    assert "Agente Omnichat" in agente.content.decode()


def test_omnichat_reautoriza_ia_pela_offcanvas(client, workspace):
    from tests.test_inbox import make_channel, make_conversation

    channel = make_channel(workspace)
    _, conversation = make_conversation(workspace, channel=channel)
    with tenant_context(workspace.tenant):
        conversation.ai_paused = True
        conversation.status = Conversation.Status.PENDING
        conversation.assigned_to = workspace.owner
        conversation.save(
            update_fields=["ai_paused", "status", "assigned_to", "updated_at"]
        )
    open_session(client, workspace.owner, workspace)

    detail = client.get(reverse("inbox:conversation_detail", args=[conversation.public_id]))
    html = detail.content.decode()
    assert "IA pausada" in html
    assert "Reautorizar IA" in html
    agente_url = (
        reverse("inbox:conversation_context", args=[conversation.public_id])
        + "?tab=agente"
    )
    agente_html = client.get(agente_url).content.decode()
    assert "Reautorizar IA" in agente_html

    response = client.post(
        reverse("inbox:conversation_resume_ai", args=[conversation.public_id]),
        follow=True,
    )
    assert response.status_code == 200
    conversation.refresh_from_db()
    assert conversation.ai_paused is False
    assert conversation.assigned_to_id is None
    assert conversation.status == Conversation.Status.OPEN


# --- Ecraãs de canal, agente, OAuth e retry de sync --------------------------


def test_ui_canal_detalhe_e_agente_detalhe_sem_expor_credenciais(client, workspace):
    from apps.whatsapp import services as whatsapp_services
    from apps.whatsapp.models import WhatsAppAccount

    channel = whatsapp_services.create_channel(
        tenant=workspace.tenant,
        name="Canal Smoke",
        provider=WhatsAppAccount.Provider.META_CLOUD,
        phone_number_id="999888777666",
        token="token-super-secreto-smoke",
        display_phone="+244900000001",
    )
    kb = knowledge_services.create_knowledge_base(
        tenant=workspace.tenant, actor=workspace.owner, name="FAQ Canal"
    )
    agent = knowledge_services.create_agent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Agente do Canal",
        channel=channel,
        knowledge_base_ids=[kb.pk],
        allowed_actions=["consultar_disponibilidade", "criar_marcacao"],
        chat_provider=AIAgent.ChatProvider.OPENAI,
        chat_model="simulated-chat-model",
        chat_api_key="chave-secreta-nao-expor",
    )
    open_session(client, workspace.owner, workspace)

    detail = client.get(reverse("whatsapp:channel_detail", args=[channel.public_id]))
    html = detail.content.decode()
    assert detail.status_code == 200
    assert "token-super-secreto-smoke" not in html
    assert "Credenciais protegidas" in html
    assert "Agente do Canal" in html
    assert reverse("webhook_meta_whatsapp") in html

    agent_html = client.get(
        reverse("knowledge:agent_detail", args=[agent.public_id])
    ).content.decode()
    assert "Ferramentas permitidas" in agent_html
    assert "Histórico de execuções" in agent_html
    assert "chave-secreta-nao-expor" not in agent_html


def test_ui_oauth_callback_liga_e_desliga_google(client, workspace):
    open_session(client, workspace.owner, workspace)

    start = client.get(reverse("appointments:google_oauth_start"))
    assert start.status_code == 302
    state = client.session["google_oauth_state"]["state"]

    callback = client.get(
        reverse("appointments:google_oauth_callback"),
        {"code": "sim-code-aceite", "state": state},
    )
    assert callback.status_code == 302
    with tenant_context(workspace.tenant):
        connection = GoogleCalendarConnection.objects.get(tenant=workspace.tenant)
        assert connection.status == GoogleCalendarConnection.Status.CONNECTED
        assert connection.has_credentials is True
        assert "sim-code-aceite" not in connection.access_token_encrypted
        assert connection.google_account_email

    # Callback com state inválido não cria nem altera credenciais.
    other_state = client.get(
        reverse("appointments:google_oauth_callback"),
        {"code": "sim-code", "state": "state-invalido"},
    )
    assert other_state.status_code == 302

    disconnect = client.post(reverse("appointments:google_disconnect"))
    assert disconnect.status_code == 302
    with tenant_context(workspace.tenant):
        connection.refresh_from_db()
        assert connection.status == GoogleCalendarConnection.Status.DISCONNECTED
        assert connection.has_credentials is False


def test_ui_agenda_filtros_e_retry_de_sync(client, workspace):
    contact, professional, service = _seed_scheduling(workspace)
    _connect_google(workspace, professional=professional)
    start = _future_start()
    result = booking.create_booking(
        tenant=workspace.tenant,
        contact=contact,
        service=service,
        professional=professional,
        start_at=start,
    )
    appointment = result["appointment"]
    with tenant_context(workspace.tenant):
        appointment.sync_status = Appointment.SyncStatus.FAILED
        appointment.sync_last_error = "Falha temporária."
        appointment.save(
            update_fields=["sync_status", "sync_last_error", "updated_at"]
        )
    open_session(client, workspace.owner, workspace)

    agenda = client.get(
        reverse("appointments:agenda"),
        {
            "date": start.date().isoformat(),
            "view": "day",
            "service": str(service.pk),
            "status": Appointment.Status.CONFIRMED,
            "origin": Appointment.Origin.WHATSAPP_AI,
        },
    )
    html = agenda.content.decode()
    assert agenda.status_code == 200
    for control in ("agenda-service", "agenda-status", "agenda-origin"):
        assert control in html
    assert "Consulta Aceite" in html

    retry = client.post(
        reverse("appointments:appointment_sync_retry", args=[appointment.public_id]),
        follow=True,
    )
    assert retry.status_code == 200
    appointment.refresh_from_db()
    assert appointment.sync_status == Appointment.SyncStatus.SYNCED
    assert "Sincronização com o Google Calendar concluída" in retry.content.decode()
