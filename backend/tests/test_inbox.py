"""Sprint 06 — Unified Inbox: listagem, chat, envio, atribuição, notas, etiquetas, estados,
permissões, isolamento multi-tenant, API REST e actualização por polling HTMX."""

import json

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.crm.models import ContactTag
from apps.crm.services import create_contact
from apps.notifications.models import Notification
from apps.tenants.context import tenant_context
from apps.whatsapp import inbox_services, services
from apps.whatsapp.models import (
    Conversation,
    ConversationAssignment,
    ConversationLabel,
    InternalNote,
    Message,
    WhatsAppAccount,
)
from apps.whatsapp.providers import http
from apps.whatsapp.providers.base import InboundMessage
from apps.whatsapp.providers.http import HttpResponseData
from tests.factories import add_user_to, open_session

pytestmark = pytest.mark.django_db

INBOX_LIST = reverse("inbox:conversation_list")


# --- Helpers -----------------------------------------------------------------


def make_channel(workspace, *, name="Atendimento", phone_number_id="111222333444555"):
    return services.create_channel(
        tenant=workspace.tenant,
        name=name,
        provider=WhatsAppAccount.Provider.META_CLOUD,
        phone_number_id=phone_number_id,
        token="token-secreto-de-teste",
        display_phone="+244923456789",
    )


def make_conversation(
    workspace,
    *,
    channel,
    first_name="Ana",
    last_name="Silva",
    phone="+244923456001",
    status=Conversation.Status.OPEN,
    assigned_to=None,
    is_unread=True,
    preview="Olá, preciso de ajuda",
    company="Empresa Cliente",
):
    with tenant_context(workspace.tenant):
        contact = create_contact(
            tenant=workspace.tenant,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            email="ana@cliente.ao",
            company=company,
        )
        conversation = Conversation.objects.create(
            tenant=workspace.tenant,
            channel=channel,
            contact=contact,
            status=status,
            assigned_to=assigned_to,
            is_unread=is_unread,
            last_message_at=timezone.now(),
            last_message_preview=preview,
        )
        return contact, conversation


def add_message(
    workspace,
    conversation,
    body,
    *,
    direction=Message.Direction.INBOUND,
    sender=None,
    provider_message_id=None,
    client_message_id="",
):
    with tenant_context(workspace.tenant):
        return Message.objects.create(
            tenant=workspace.tenant,
            conversation=conversation,
            contact=conversation.contact,
            direction=direction,
            sender_type=(
                Message.SenderType.AGENT if sender else Message.SenderType.CONTACT
            ),
            sender=sender,
            message_type=Message.MessageType.TEXT,
            body=body,
            provider_message_id=provider_message_id or "",
            client_message_id=client_message_id,
        )


def fake_meta_response(message_id="wamid.out-1"):
    return HttpResponseData(200, {"messages": [{"id": message_id}]}, json.dumps({}))


@pytest.fixture
def meta_send(monkeypatch):
    """Substitui a chamada HTTP à Meta por respostas simuladas e contabiliza envios."""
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


def make_other_user(workspace, email, role="agent"):
    return add_user_to(workspace, email, role).user


# --- Interface web: listagem e detalhe --------------------------------------


def test_lista_de_conversas_mostra_contactos_indicadores_e_filtros(client, workspace):
    channel = make_channel(workspace)
    _, open_conv = make_conversation(
        workspace, channel=channel, first_name="Ana", phone="+244923456001"
    )
    _, pending_conv = make_conversation(
        workspace,
        channel=channel,
        first_name="Bruno",
        phone="+244923456002",
        status=Conversation.Status.PENDING,
        is_unread=False,
        preview="Aguarda resposta",
    )
    open_session(client, workspace.owner, workspace)

    response = client.get(INBOX_LIST)
    assert response.status_code == 200
    html = response.content.decode()
    assert "Lista de conversas" in html
    assert "Ana Silva" in html
    assert "Bruno Silva" in html
    assert "Aberta" in html
    assert "Pendente" in html
    assert response.context["stats"]["open"] == 1
    assert response.context["stats"]["pending"] == 1
    assert response.context["stats"]["unread"] == 1
    assert response.context["stats"]["unassigned"] == 2

    # Filtros no servidor: estado, não lidas, pesquisa e responsável.
    by_status = client.get(INBOX_LIST, {"status": "pending"})
    assert [c.pk for c in by_status.context["conversations"]] == [pending_conv.pk]
    unread = client.get(INBOX_LIST, {"unread": "1"})
    assert [c.pk for c in unread.context["conversations"]] == [open_conv.pk]
    search = client.get(INBOX_LIST, {"q": "Bruno"})
    assert [c.pk for c in search.context["conversations"]] == [pending_conv.pk]
    unassigned = client.get(INBOX_LIST, {"assignment": "unassigned"})
    assert unassigned.context["conversations"].count() == 2
    mine = client.get(INBOX_LIST, {"assignment": "mine"})
    assert mine.context["conversations"].count() == 0


def test_detalhe_do_inbox_tem_tres_areas_contacto_historico_e_marca_lida(client, workspace):
    channel = make_channel(workspace)
    contact, conversation = make_conversation(workspace, channel=channel)
    add_message(workspace, conversation, "Mensagem antiga do cliente")
    open_session(client, workspace.owner, workspace)

    response = client.get(reverse("inbox:conversation_detail", args=[conversation.public_id]))
    assert response.status_code == 200
    html = response.content.decode()
    assert "Lista de conversas" in html
    assert "Contacto" in html
    assert "Mensagem antiga do cliente" in html
    assert contact.phone in html
    assert contact.company in html
    assert reverse("crm:contact_detail", args=[contact.public_id]) in html

    conversation.refresh_from_db()
    assert conversation.is_unread is False
    # A ficha do contacto está consultável sem sair da conversa.
    contact_page = client.get(reverse("crm:contact_detail", args=[contact.public_id]))
    assert contact_page.status_code == 200


def test_detalhe_de_outro_tenant_devolve_404(client, workspace, other_workspace):
    other_channel = make_channel(other_workspace, name="Outro")
    _, other_conversation = make_conversation(
        other_workspace, channel=other_channel, first_name="Segredo"
    )
    open_session(client, workspace.owner, workspace)

    response = client.get(
        reverse("inbox:conversation_detail", args=[other_conversation.public_id])
    )
    assert response.status_code == 404
    listing = client.get(INBOX_LIST)
    assert "Segredo" not in listing.content.decode()


# --- Atendimento, envio e histórico ----------------------------------------


def test_atendente_responde_por_texto_e_historico_e_preservado(
    client, workspace, meta_send
):
    channel = make_channel(workspace)
    agent = make_other_user(workspace, "agente1@example.com", "agent")
    _, conversation = make_conversation(
        workspace, channel=channel, assigned_to=agent, first_name="Cliente"
    )
    add_message(workspace, conversation, "Pergunta original", provider_message_id="wamid.in-1")
    open_session(client, agent, workspace)

    detail_url = reverse("inbox:conversation_detail", args=[conversation.public_id])
    response = client.post(
        reverse("inbox:conversation_send", args=[conversation.public_id]),
        {"body": "Resposta do atendente"},
        follow=True,
    )
    assert response.status_code == 200
    html = response.content.decode()
    assert "Resposta do atendente" in html
    assert "Pergunta original" in html
    assert len(meta_send) == 1
    assert meta_send[0][2]["json_body"]["text"]["body"] == "Resposta do atendente"

    with tenant_context(workspace.tenant):
        outbound = Message.objects.get(direction=Message.Direction.OUTBOUND)
        assert outbound.sender_id == agent.pk
        assert outbound.sender_type == Message.SenderType.AGENT
        assert outbound.status == Message.Status.SENT
        conversation.refresh_from_db()
        assert conversation.last_message_preview == "Resposta do atendente"
        assert conversation.first_response_at is not None
        # Histórico preservado: a mensagem recebida mantém-se.
        assert Message.objects.filter(conversation=conversation).count() == 2

    # Nova resposta continua a acumular histórico (sem substituir).
    response = client.post(
        reverse("inbox:conversation_send", args=[conversation.public_id]),
        {"body": "Segunda resposta"},
        follow=True,
    )
    assert "Segunda resposta" in response.content.decode()
    assert "Pergunta original" in response.content.decode()
    assert "Resposta do atendente" in response.content.decode()
    assert detail_url in response.content.decode()


def test_envio_valida_permissao_mensagem_vazia_e_estado(client, workspace, meta_send):
    channel = make_channel(workspace)
    agent = make_other_user(workspace, "agente2@example.com", "agent")
    _, conversation = make_conversation(workspace, channel=channel, assigned_to=agent)
    analyst = make_other_user(workspace, "analista@example.com", "analyst")

    open_session(client, analyst, workspace)
    response = client.post(
        reverse("inbox:conversation_send", args=[conversation.public_id]),
        {"body": "Não devia enviar"},
    )
    assert response.status_code == 403
    assert Message.objects.unscoped().filter(direction=Message.Direction.OUTBOUND).count() == 0

    open_session(client, agent, workspace)
    response = client.post(
        reverse("inbox:conversation_send", args=[conversation.public_id]),
        {"body": "   "},
        follow=True,
    )
    assert response.status_code == 200
    assert "inválida ou está vazia" in response.content.decode()
    assert len(meta_send) == 0

    with tenant_context(workspace.tenant):
        conversation.status = Conversation.Status.RESOLVED
        conversation.save(update_fields=["status", "updated_at"])
    response = client.post(
        reverse("inbox:conversation_send", args=[conversation.public_id]),
        {"body": "Depois de resolvida"},
        follow=True,
    )
    assert response.status_code == 200
    assert len(meta_send) == 0
    assert Message.objects.unscoped().filter(direction=Message.Direction.OUTBOUND).count() == 0


def test_agente_so_ve_conversas_atribuidas_ou_abertas_sem_responsavel(client, workspace):
    channel = make_channel(workspace)
    agent = make_other_user(workspace, "agente3@example.com", "agent")
    other_agent = make_other_user(workspace, "agente4@example.com", "agent")
    _, mine = make_conversation(
        workspace, channel=channel, first_name="Minha", phone="+244923456011", assigned_to=agent
    )
    _, queue = make_conversation(
        workspace,
        channel=channel,
        first_name="Fila",
        phone="+244923456012",
        status=Conversation.Status.OPEN,
    )
    _, colleague = make_conversation(
        workspace,
        channel=channel,
        first_name="Colega",
        phone="+244923456013",
        assigned_to=other_agent,
    )
    _, closed_mine = make_conversation(
        workspace,
        channel=channel,
        first_name="Fechada",
        phone="+244923456014",
        assigned_to=agent,
        status=Conversation.Status.CLOSED,
    )
    open_session(client, agent, workspace)

    listing = client.get(INBOX_LIST)
    ids = {c.pk for c in listing.context["conversations"]}
    assert ids == {mine.pk, queue.pk, closed_mine.pk}
    assert "Colega" not in listing.content.decode()
    assert (
        client.get(
            reverse("inbox:conversation_detail", args=[colleague.public_id])
        ).status_code
        == 404
    )
    # A conversa do colega não pode ser acionada por URL direto.
    assert (
        client.post(
            reverse("inbox:conversation_send", args=[colleague.public_id]),
            {"body": "Intrusão"},
        ).status_code
        == 404
    )


# --- Atribuição, transferência, notas, etiquetas e estados ------------------


def test_supervisor_atribui_transfere_e_remove_responsavel_com_historico(client, workspace):
    channel = make_channel(workspace)
    supervisor = make_other_user(workspace, "supervisor@example.com", "supervisor")
    agent1 = make_other_user(workspace, "agente-a@example.com", "agent")
    agent2 = make_other_user(workspace, "agente-b@example.com", "agent")
    _, conversation = make_conversation(
        workspace, channel=channel, first_name="Distribuir", status=Conversation.Status.PENDING
    )
    open_session(client, supervisor, workspace)

    assign_url = reverse("inbox:conversation_assign", args=[conversation.public_id])
    response = client.post(assign_url, {"assigned_to": str(agent1.pk)}, follow=True)
    assert response.status_code == 200
    assert "Conversa atribuída" in response.content.decode()
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.assigned_to_id == agent1.pk
        assignment = ConversationAssignment.objects.get()
        assert assignment.action == ConversationAssignment.Action.ASSIGNED
        assert assignment.from_user is None
        assert assignment.to_user_id == agent1.pk
        assert assignment.actor_id == supervisor.pk
        assert Notification.objects.filter(
            user=agent1, type="conversation.assigned", link=f"/inbox/{conversation.public_id}/"
        ).exists()

    transfer_url = reverse("inbox:conversation_transfer", args=[conversation.public_id])
    response = client.post(transfer_url, {"to_user": str(agent2.pk)}, follow=True)
    assert response.status_code == 200
    assert "transferida" in response.content.decode()
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.assigned_to_id == agent2.pk
        transfer = ConversationAssignment.objects.order_by("-created_at", "-id").first()
        assert transfer.action == ConversationAssignment.Action.TRANSFERRED
        assert transfer.from_user_id == agent1.pk
        assert transfer.to_user_id == agent2.pk
        assert Notification.objects.filter(user=agent2, type="conversation.assigned").exists()

    response = client.post(assign_url, {"assigned_to": ""}, follow=True)
    assert response.status_code == 200
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.assigned_to is None
        unassigned = ConversationAssignment.objects.order_by("-created_at", "-id").first()
        assert unassigned.action == ConversationAssignment.Action.UNASSIGNED
        assert unassigned.from_user_id == agent2.pk
        assert unassigned.to_user_id is None
        assert ConversationAssignment.objects.count() == 3

    # O histórico de atribuições aparece no painel lateral.
    html = response.content.decode()
    assert "Histórico de atribuições" in html


def test_agente_transfere_apenas_as_suas_conversas(client, workspace):
    channel = make_channel(workspace)
    agent1 = make_other_user(workspace, "agente-t1@example.com", "agent")
    agent2 = make_other_user(workspace, "agente-t2@example.com", "agent")
    _, mine = make_conversation(
        workspace, channel=channel, first_name="Minha", phone="+244923456021", assigned_to=agent1
    )
    _, da_fila = make_conversation(
        workspace,
        channel=channel,
        first_name="Fila",
        phone="+244923456022",
        status=Conversation.Status.OPEN,
    )
    open_session(client, agent1, workspace)

    # Agente sem `inbox.assign` não pode atribuir.
    assert (
        client.post(
            reverse("inbox:conversation_assign", args=[mine.public_id]),
            {"assigned_to": str(agent2.pk)},
        ).status_code
        == 403
    )

    response = client.post(
        reverse("inbox:conversation_transfer", args=[mine.public_id]),
        {"to_user": str(agent2.pk)},
    )
    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        mine.refresh_from_db()
        assert mine.assigned_to_id == agent2.pk

    # Conversa aberta sem responsável é visível, mas não lhe pertence: não pode transferir.
    response = client.post(
        reverse("inbox:conversation_transfer", args=[da_fila.public_id]),
        {"to_user": str(agent2.pk)},
    )
    assert response.status_code == 403
    with tenant_context(workspace.tenant):
        da_fila.refresh_from_db()
        assert da_fila.assigned_to is None


def test_notas_internas_e_etiquetas_sem_nunca_enviar_ao_contacto(client, workspace):
    channel = make_channel(workspace)
    agent = make_other_user(workspace, "agente-notas@example.com", "agent")
    _, conversation = make_conversation(workspace, channel=channel, assigned_to=agent)
    with tenant_context(workspace.tenant):
        vip = ContactTag.objects.create(tenant=workspace.tenant, name="VIP", color="#ff0000")
        urgencia = ContactTag.objects.create(
            tenant=workspace.tenant, name="Urgente", color="#00ff00"
        )
    open_session(client, agent, workspace)

    note_response = client.post(
        reverse("inbox:conversation_note", args=[conversation.public_id]),
        {"body": "Cliente já tem processo aberto"},
        follow=True,
    )
    assert note_response.status_code == 200
    assert "Nota interna adicionada" in note_response.content.decode()
    assert "Cliente já tem processo aberto" in note_response.content.decode()
    with tenant_context(workspace.tenant):
        note = InternalNote.objects.get()
        assert note.author_id == agent.pk
        assert note.conversation_id == conversation.pk
        assert Message.objects.filter(direction=Message.Direction.OUTBOUND).count() == 0

    labels_response = client.post(
        reverse("inbox:conversation_labels", args=[conversation.public_id]),
        {"tags": [str(vip.pk), str(urgencia.pk)]},
        follow=True,
    )
    assert labels_response.status_code == 200
    html = labels_response.content.decode()
    assert "Etiquetas actualizadas" in html
    assert "VIP" in html
    assert "Urgente" in html
    with tenant_context(workspace.tenant):
        assert set(
            ConversationLabel.objects.filter(conversation=conversation).values_list(
                "tag__name", flat=True
            )
        ) == {"VIP", "Urgente"}

    # Actualizar remove as que não vêm no pedido.
    client.post(
        reverse("inbox:conversation_labels", args=[conversation.public_id]),
        {"tags": [str(vip.pk)]},
        follow=True,
    )
    with tenant_context(workspace.tenant):
        assert list(
            ConversationLabel.objects.filter(conversation=conversation).values_list(
                "tag__name", flat=True
            )
        ) == ["VIP"]
    listing = client.get(INBOX_LIST, {"label": str(vip.pk)})
    assert [c.pk for c in listing.context["conversations"]] == [conversation.pk]

    # Analista tem apenas leitura: vê notas mas não escreve.
    analyst = make_other_user(workspace, "analista-notas@example.com", "analyst")
    open_session(client, analyst, workspace)
    assert (
        client.get(reverse("inbox:conversation_detail", args=[conversation.public_id])).status_code
        == 200
    )
    assert (
        client.post(
            reverse("inbox:conversation_note", args=[conversation.public_id]),
            {"body": "Sem permissão"},
        ).status_code
        == 403
    )


def test_etiquetas_de_outro_tenant_nao_sao_aceites(client, workspace, other_workspace):
    channel = make_channel(workspace)
    _, conversation = make_conversation(workspace, channel=channel)
    with tenant_context(other_workspace.tenant):
        foreign_tag = ContactTag.objects.create(
            tenant=other_workspace.tenant, name="Alheia", color="#000000"
        )
    open_session(client, workspace.owner, workspace)

    response = client.post(
        reverse("inbox:conversation_labels", args=[conversation.public_id]),
        {"tags": [str(foreign_tag.pk)]},
        follow=True,
    )
    assert response.status_code == 200
    assert ConversationLabel.objects.unscoped().filter(conversation=conversation).count() == 0


def test_fecho_reabertura_e_transicoes_de_estado_validas(client, workspace):
    channel = make_channel(workspace)
    supervisor = make_other_user(workspace, "supervisor-estado@example.com", "supervisor")
    agent = make_other_user(workspace, "agente-estado@example.com", "agent")
    _, conversation = make_conversation(
        workspace, channel=channel, assigned_to=agent, status=Conversation.Status.OPEN
    )
    open_session(client, supervisor, workspace)
    close_url = reverse("inbox:conversation_close", args=[conversation.public_id])
    reopen_url = reverse("inbox:conversation_reopen", args=[conversation.public_id])

    client.post(close_url, {"status": Conversation.Status.PENDING}, follow=True)
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.status == Conversation.Status.PENDING

    client.post(close_url, {"status": Conversation.Status.RESOLVED}, follow=True)
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.status == Conversation.Status.RESOLVED
        assert conversation.resolved_at is not None

    response = client.post(reopen_url, follow=True)
    assert response.status_code == 200
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.status == Conversation.Status.OPEN
        assert conversation.resolved_at is None

    client.post(close_url, {"status": Conversation.Status.CLOSED}, follow=True)
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.status == Conversation.Status.CLOSED
        assert conversation.closed_at is not None

    # `closed -> resolved` não é permitido; estado mantém-se.
    response = client.post(close_url, {"status": Conversation.Status.RESOLVED}, follow=True)
    assert "Transição inválida" in response.content.decode()
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.status == Conversation.Status.CLOSED

    # Reabertura de `closed` por supervisor é permitida.
    client.post(reopen_url, follow=True)
    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.status == Conversation.Status.OPEN

    # Agente não pode reabrir nem fechar conversas de outra pessoa.
    open_session(client, agent, workspace)
    assert client.post(reopen_url).status_code == 403
    _, other = make_conversation(
        workspace, channel=channel, first_name="Outro", phone="+244923456031"
    )
    response = client.post(
        reverse("inbox:conversation_close", args=[other.public_id]),
        {"status": Conversation.Status.CLOSED},
    )
    assert response.status_code == 403
    with tenant_context(workspace.tenant):
        other.refresh_from_db()
        assert other.status == Conversation.Status.OPEN


def test_reabertura_pelo_cliente_de_resolvida_para_aberta(workspace):
    channel = make_channel(workspace)
    contact, conversation = make_conversation(
        workspace, channel=channel, status=Conversation.Status.RESOLVED
    )
    with tenant_context(workspace.tenant):
        conversation.resolved_at = timezone.now()
        conversation.save(update_fields=["resolved_at", "updated_at"])
        inbound = InboundMessage(
            provider_message_id="wamid.reabre-1",
            from_phone=contact.phone,
            profile_name=contact.full_name,
            body="Voltei com outra dúvida",
        )
        message = services._process_inbound_message(
            tenant=workspace.tenant,
            channel=channel,
            inbound=inbound,
            webhook_event=None,
        )
        assert message is not None
        conversation.refresh_from_db()
        assert conversation.status == Conversation.Status.OPEN
        assert conversation.resolved_at is None
        assert conversation.is_unread is True
        assert Message.objects.filter(conversation=conversation).count() == 1


def test_agente_fecha_apenas_conversas_proprias(client, workspace):
    channel = make_channel(workspace)
    agent = make_other_user(workspace, "agente-fecho@example.com", "agent")
    _, own = make_conversation(
        workspace, channel=channel, first_name="Própria", phone="+244923456041", assigned_to=agent
    )
    _, queue = make_conversation(
        workspace, channel=channel, first_name="Fila", phone="+244923456042"
    )
    open_session(client, agent, workspace)

    response = client.post(
        reverse("inbox:conversation_close", args=[own.public_id]),
        {"status": Conversation.Status.RESOLVED},
    )
    assert response.status_code == 302
    with tenant_context(workspace.tenant):
        own.refresh_from_db()
        assert own.status == Conversation.Status.RESOLVED

    response = client.post(
        reverse("inbox:conversation_close", args=[queue.public_id]),
        {"status": Conversation.Status.RESOLVED},
    )
    assert response.status_code == 403
    with tenant_context(workspace.tenant):
        queue.refresh_from_db()
        assert queue.status == Conversation.Status.OPEN


def test_servico_exige_permissao_e_tenant_correcto(workspace, other_workspace):
    channel = make_channel(workspace)
    analyst = make_other_user(workspace, "analista-servico@example.com", "analyst")
    _, conversation = make_conversation(workspace, channel=channel)
    with pytest.raises(PermissionDenied):
        inbox_services.reply_to_conversation(
            tenant=workspace.tenant,
            conversation=conversation,
            actor=analyst,
            body="Não permitido",
        )
    with pytest.raises(PermissionDenied):
        inbox_services.assign_conversation(
            tenant=workspace.tenant,
            conversation=conversation,
            actor=analyst,
            to_user=workspace.owner,
        )
    with pytest.raises(ValidationError):
        inbox_services.add_internal_note(
            tenant=workspace.tenant,
            conversation=conversation,
            author=workspace.owner,
            body="   ",
        )
    assert Conversation.objects.unscoped().filter(pk=conversation.pk).exists()
    with tenant_context(other_workspace.tenant):
        assert not Conversation.objects.filter(pk=conversation.pk).exists()


def test_navegacao_do_inbox_visivel_e_activa_conforme_permissao(client, workspace):
    open_session(client, workspace.owner, workspace)
    response = client.get(INBOX_LIST)
    html = response.content.decode()
    assert f'href="{INBOX_LIST}"' in html
    assert 'aria-current="page"' in html

    analyst = make_other_user(workspace, "analista-nav@example.com", "analyst")
    open_session(client, analyst, workspace)
    assert client.get(INBOX_LIST).status_code == 200


# --- Actualização quase em tempo real (HTMX polling) ------------------------


def test_polling_htmx_actualiza_lista_e_mensagens_sem_recarregar(client, workspace):
    channel = make_channel(workspace)
    _, conversation = make_conversation(workspace, channel=channel, preview="Primeira")
    add_message(workspace, conversation, "Primeira mensagem")
    open_session(client, workspace.owner, workspace)

    detail = client.get(reverse("inbox:conversation_detail", args=[conversation.public_id]))
    html = detail.content.decode()
    messages_url = reverse("inbox:conversation_messages", args=[conversation.public_id])
    panel_url = reverse("inbox:conversation_list_panel")
    assert messages_url in html
    assert 'hx-trigger="every 3000ms"' in html
    assert panel_url in html

    # Novo evento chega ao serviço; o fragmento HTMX seguinte já o mostra.
    add_message(workspace, conversation, "Mensagem acabada de chegar")
    with tenant_context(workspace.tenant):
        conversation.last_message_preview = "Mensagem acabada de chegar"
        conversation.is_unread = True
        conversation.save(update_fields=["last_message_preview", "is_unread", "updated_at"])

    partial_messages = client.get(messages_url)
    assert partial_messages.status_code == 200
    assert "Mensagem acabada de chegar" in partial_messages.content.decode()
    assert 'hx-get="/inbox/' in partial_messages.content.decode()

    partial_list = client.get(panel_url, {"active": str(conversation.public_id)})
    assert partial_list.status_code == 200
    assert "Mensagem acabada de chegar" in partial_list.content.decode()
    assert str(conversation.public_id) in partial_list.content.decode()


# --- API REST (/api/v1/conversations/...) -----------------------------------


def test_api_lista_filtros_autenticacao_e_isolamento(
    api_client, workspace, other_workspace
):
    channel = make_channel(workspace)
    agent = make_other_user(workspace, "agente-api@example.com", "agent")
    other_agent = make_other_user(workspace, "agente-api2@example.com", "agent")
    _, my_open = make_conversation(
        workspace,
        channel=channel,
        first_name="Minha",
        phone="+244923456051",
        assigned_to=agent,
        status=Conversation.Status.OPEN,
    )
    _, queue_open = make_conversation(
        workspace,
        channel=channel,
        first_name="Fila",
        phone="+244923456052",
        status=Conversation.Status.OPEN,
    )
    _, other_assigned = make_conversation(
        workspace,
        channel=channel,
        first_name="DeOutro",
        phone="+244923456053",
        assigned_to=other_agent,
        status=Conversation.Status.OPEN,
    )
    _, my_resolved = make_conversation(
        workspace,
        channel=channel,
        first_name="Resolvida",
        phone="+244923456054",
        assigned_to=agent,
        status=Conversation.Status.RESOLVED,
    )

    # Sem token / sem header de organização.
    assert api_client.get("/api/v1/conversations/").status_code == 401
    auth = api_auth(agent, workspace)
    no_org = {"HTTP_AUTHORIZATION": auth["HTTP_AUTHORIZATION"]}
    assert api_client.get("/api/v1/conversations/", **no_org).status_code == 403
    other_headers = api_auth(agent, other_workspace)
    response = api_client.get("/api/v1/conversations/", **other_headers)
    assert response.status_code == 403
    assert response.data["error"]["code"] == "tenant_mismatch"

    response = api_client.get("/api/v1/conversations/", **auth)
    assert response.status_code == 200
    ids = {item["public_id"] for item in response.data["results"]}
    assert ids == {str(my_open.public_id), str(queue_open.public_id), str(my_resolved.public_id)}
    assert str(other_assigned.public_id) not in ids

    response = api_client.get(
        "/api/v1/conversations/?status=open&assigned_to=me", **auth
    )
    assert response.status_code == 200
    assert [item["public_id"] for item in response.data["results"]] == [
        str(my_open.public_id)
    ]
    result = response.data["results"][0]
    assert result["contact"]["full_name"] == "Minha Silva"
    assert result["assigned_to"]["email"] == agent.email
    assert result["channel"]["name"] == "Atendimento"

    response = api_client.get("/api/v1/conversations/?assigned_to=unassigned", **auth)
    assert [item["public_id"] for item in response.data["results"]] == [str(queue_open.public_id)]


def test_api_envio_exige_idempotency_key_e_e_idempotente(
    api_client, workspace, meta_send
):
    channel = make_channel(workspace)
    agent = make_other_user(workspace, "agente-envio@example.com", "agent")
    analyst = make_other_user(workspace, "analista-api@example.com", "analyst")
    _, conversation = make_conversation(workspace, channel=channel, assigned_to=agent)
    add_message(workspace, conversation, "Pergunta do cliente", provider_message_id="wamid.in-api")
    auth = api_auth(agent, workspace)
    url = f"/api/v1/conversations/{conversation.public_id}/messages/"

    response = api_client.post(url, {"body": "Olá"}, format="json", **auth)
    assert response.status_code == 400
    assert response.data["error"]["code"] == "validation_error"

    response = api_client.post(
        url, {"body": "Olá pelo atendente"}, format="json", HTTP_IDEMPOTENCY_KEY="chave-1", **auth
    )
    assert response.status_code == 201
    assert response.data["body"] == "Olá pelo atendente"
    assert response.data["direction"] == Message.Direction.OUTBOUND
    message_public_id = response.data["public_id"]
    assert len(meta_send) == 1

    # Repetição com a mesma chave e conteúdo devolve a mesma mensagem, sem reenviar.
    response = api_client.post(
        url, {"body": "Olá pelo atendente"}, format="json", HTTP_IDEMPOTENCY_KEY="chave-1", **auth
    )
    assert response.status_code == 201
    assert response.data["public_id"] == message_public_id
    assert len(meta_send) == 1
    with tenant_context(workspace.tenant):
        assert Message.objects.filter(
            conversation=conversation, direction=Message.Direction.OUTBOUND
        ).count() == 1

    # Mesma chave com conteúdo diferente é conflito.
    response = api_client.post(
        url, {"body": "Conteúdo diferente"}, format="json", HTTP_IDEMPOTENCY_KEY="chave-1", **auth
    )
    assert response.status_code == 409
    assert response.data["error"]["code"] == "duplicate"

    # Analista só lê: não pode enviar.
    analyst_auth = api_auth(analyst, workspace)
    response = api_client.post(
        url,
        {"body": "Sem permissão"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="chave-2",
        **analyst_auth,
    )
    assert response.status_code == 403


def test_api_atribuicao_transferencia_fecho_e_isolamento_tenant(
    api_client, workspace, other_workspace
):
    channel = make_channel(workspace)
    supervisor = make_other_user(workspace, "supervisor-api@example.com", "supervisor")
    agent1 = make_other_user(workspace, "agente-api-a@example.com", "agent")
    agent2 = make_other_user(workspace, "agente-api-b@example.com", "agent")
    _, conversation = make_conversation(workspace, channel=channel, status=Conversation.Status.OPEN)
    auth = api_auth(supervisor, workspace)
    endpoint = f"/api/v1/conversations/{conversation.public_id}"

    # Atribuir por public_id do utilizador.
    response = api_client.post(
        f"{endpoint}/assign/", {"assigned_to": str(agent1.public_id)}, format="json", **auth
    )
    assert response.status_code == 200
    assert response.data["assigned_to"]["email"] == agent1.email

    # Transferir por email.
    response = api_client.post(
        f"{endpoint}/transfer/", {"to_user": agent2.email}, format="json", **auth
    )
    assert response.status_code == 200
    assert response.data["assigned_to"]["email"] == agent2.email

    # Fechar e reabrir.
    response = api_client.post(f"{endpoint}/close/", {"status": "resolved"}, format="json", **auth)
    assert response.status_code == 200
    assert response.data["status"] == Conversation.Status.RESOLVED
    response = api_client.post(f"{endpoint}/reopen/", {}, format="json", **auth)
    assert response.status_code == 200
    assert response.data["status"] == Conversation.Status.OPEN

    # Agente não pode atribuir (permissão) nem transferir conversa de outro.
    agent_auth = api_auth(agent1, workspace)
    response = api_client.post(
        f"{endpoint}/assign/", {"assigned_to": str(agent1.public_id)}, format="json", **agent_auth
    )
    assert response.status_code == 403
    response = api_client.post(
        f"{endpoint}/transfer/", {"to_user": agent2.email}, format="json", **agent_auth
    )
    assert response.status_code == 404  # agente1 não vê a conversa atribuída a agent2

    # Outro tenant não vê nem altera a conversa.
    other_channel = make_channel(
        other_workspace, name="Canal B", phone_number_id="999888777666555"
    )
    _, other_conv = make_conversation(other_workspace, channel=other_channel)
    response = api_client.get(
        f"/api/v1/conversations/{other_conv.public_id}/",
        **api_auth(supervisor, workspace),
    )
    assert response.status_code == 404
    response = api_client.post(
        f"/api/v1/conversations/{other_conv.public_id}/close/",
        {},
        format="json",
        **api_auth(supervisor, workspace),
    )
    assert response.status_code == 404

    # Permissões: analista não fecha; agente não reabre.
    analyst = make_other_user(workspace, "analista-fecho@example.com", "analyst")
    response = api_client.post(
        f"{endpoint}/close/", {}, format="json", **api_auth(analyst, workspace)
    )
    assert response.status_code == 403
    # Reatribui a conversa ao agent1 para este a poder fechar, mas não reabrir.
    api_client.post(
        f"{endpoint}/assign/", {"assigned_to": str(agent1.public_id)}, format="json", **auth
    )
    response = api_client.post(
        f"{endpoint}/close/", {}, format="json", **api_auth(agent1, workspace)
    )
    assert response.status_code == 200
    assert response.data["status"] == Conversation.Status.CLOSED
    response = api_client.post(
        f"{endpoint}/reopen/", {}, format="json", **api_auth(agent1, workspace)
    )
    assert response.status_code == 403
