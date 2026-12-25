"""Sprint 05 — WhatsApp Integration: adaptadores, webhooks, envio, estados, UI e permissões."""

import hashlib
import hmac
import json
import logging
import re
from datetime import timedelta

import pytest
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.crm.models import Activity, Contact
from apps.crm.services import create_contact
from apps.notifications.models import Notification
from apps.tenants.context import tenant_context
from apps.whatsapp import services
from apps.whatsapp.crypto import CredentialError, decrypt_value, encrypt_value
from apps.whatsapp.models import (
    Channel,
    Conversation,
    Message,
    WebhookEvent,
    WhatsAppAccount,
    WhatsAppTemplate,
)
from apps.whatsapp.providers import (
    EvolutionProvider,
    MetaCloudProvider,
    OutboundMessage,
    ProviderRequestError,
    ProviderUnsupportedError,
    http,
)
from apps.whatsapp.providers.base import AccountSyncResult, ParsedWebhook, SendResult
from apps.whatsapp.providers.http import HttpResponseData
from apps.whatsapp.services import MessageIdempotencyConflict
from tests.factories import add_user_to, make_user, open_session

pytestmark = pytest.mark.django_db

META_WEBHOOK = reverse("webhook_meta_whatsapp")
EVOLUTION_WEBHOOK = reverse("webhook_evolution")
REPROCESS_API = reverse("whatsapp_api:webhook_reprocess")

META_PHONE_ID = "111222333444555"
META_WABA_ID = "WABA-999888"
META_TOKEN = "EAAG-meta-token-super-secreto"
META_APP_SECRET = "meta-app-secret-de-teste"
META_VERIFY_TOKEN = "meta-verify-token-de-teste"

EVOLUTION_BASE_URL = "https://evolution.example.ao"
EVOLUTION_TOKEN = "evo-api-token-super-secreto"
EVOLUTION_WEBHOOK_SECRET = "evo-webhook-secret-super-secreto"
EVOLUTION_INSTANCE = "instancia-principal"


# --- Fixtures e helpers ------------------------------------------------------


def make_meta_channel(workspace, **overrides):
    data = {
        "name": "Atendimento Meta",
        "provider": WhatsAppAccount.Provider.META_CLOUD,
        "phone_number_id": META_PHONE_ID,
        "waba_id": META_WABA_ID,
        "display_phone": "+244923456789",
        "token": META_TOKEN,
    }
    data.update(overrides)
    return services.create_channel(tenant=workspace.tenant, **data)


def make_evolution_channel(workspace, **overrides):
    data = {
        "name": "Atendimento Evolution",
        "provider": WhatsAppAccount.Provider.EVOLUTION_API,
        "base_url": EVOLUTION_BASE_URL,
        "instance_name": EVOLUTION_INSTANCE,
        "token": EVOLUTION_TOKEN,
        "webhook_secret": EVOLUTION_WEBHOOK_SECRET,
    }
    data.update(overrides)
    return services.create_channel(tenant=workspace.tenant, **data)


def meta_signature(body: bytes, secret: str = META_APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post_meta(client, payload, *, secret=META_APP_SECRET, signature=None):
    body = json.dumps(payload).encode()
    sig = signature if signature is not None else meta_signature(body, secret)
    return client.post(
        META_WEBHOOK,
        data=body,
        content_type="application/json",
        HTTP_X_HUB_SIGNATURE_256=sig,
    )


def meta_message_payload(
    *,
    message_id="wamid.in-1",
    phone_number_id=META_PHONE_ID,
    from_number="244923456789",
    name="Ana Silva",
    text="Olá, preciso de ajuda",
    timestamp="1720000000",
    message_type="text",
    extra=None,
):
    message = {
        "from": from_number,
        "id": message_id,
        "timestamp": timestamp,
        "type": message_type,
    }
    if message_type == "text":
        message["text"] = {"body": text}
    if extra:
        message.update(extra)
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": META_WABA_ID,
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "244923456789",
                                "phone_number_id": phone_number_id,
                            },
                            "contacts": [{"profile": {"name": name}, "wa_id": from_number}],
                            "messages": [message],
                        },
                    }
                ],
            }
        ],
    }


def meta_status_payload(
    *,
    message_id="wamid.out-1",
    status="delivered",
    phone_number_id=META_PHONE_ID,
    timestamp="1720000100",
    errors=None,
):
    item = {
        "id": message_id,
        "status": status,
        "timestamp": timestamp,
        "recipient_id": "244923456789",
    }
    if errors is not None:
        item["errors"] = errors
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": META_WABA_ID,
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": phone_number_id},
                            "statuses": [item],
                        },
                    }
                ],
            }
        ],
    }


def meta_template_status_payload(*, status="APPROVED", meta_template_id="tpl-meta-1", reason=""):
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": META_WABA_ID,
                "changes": [
                    {
                        "field": "message_template_status_update",
                        "value": {
                            "event": status,
                            "message_template_id": meta_template_id,
                            "message_template_name": "boas_vindas",
                            "message_template_language": "pt",
                            "reason": reason,
                        },
                    }
                ],
            }
        ],
    }


def meta_account_update_payload(
    *, event="FLAGGED", quality="YELLOW", tier="TIER_1K", phone_number_id=META_PHONE_ID
):
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": META_WABA_ID,
                "changes": [
                    {
                        "field": "phone_number_quality_update",
                        "value": {
                            "phone_number_id": phone_number_id,
                            "display_phone_number": "244923456789",
                            "event": event,
                            "quality_rating": quality,
                            "messaging_limit_tier": tier,
                        },
                    }
                ],
            }
        ],
    }


def evolution_message_payload(
    *,
    message_id="EVO-IN-1",
    instance=EVOLUTION_INSTANCE,
    remote_jid="244923456789@s.whatsapp.net",
    push_name="Carlos",
    text="Olá via Evolution",
    from_me=False,
    message_content=None,
):
    return {
        "event": "messages.upsert",
        "instance": instance,
        "data": {
            "key": {
                "remoteJid": remote_jid,
                "fromMe": from_me,
                "id": message_id,
            },
            "pushName": push_name,
            "message": message_content if message_content is not None else {"conversation": text},
            "messageTimestamp": 1720000000,
        },
    }


def evolution_status_payload(*, message_id="EVO-OUT-1", status="READ", instance=EVOLUTION_INSTANCE):
    return {
        "event": "messages.update",
        "instance": instance,
        "data": {
            "key": {"id": message_id, "fromMe": True, "remoteJid": "244923456789@s.whatsapp.net"},
            "update": {"status": status},
        },
    }


def post_evolution(client, payload, *, token=EVOLUTION_WEBHOOK_SECRET, use_query=False):
    body = json.dumps(payload).encode()
    if use_query:
        url = f"{EVOLUTION_WEBHOOK}?token={token}"
        return client.post(url, data=body, content_type="application/json")
    return client.post(
        EVOLUTION_WEBHOOK,
        data=body,
        content_type="application/json",
        HTTP_APIKEY=token,
    )


def fake_http_response(data, status_code=200):
    return HttpResponseData(status_code, data, json.dumps(data))


def inbound_meta_via_webhook(client, workspace, payload=None):
    response = post_meta(client, payload or meta_message_payload())
    assert response.status_code == 200
    assert response.json()["status"] == "processed"
    return response


@pytest.fixture(autouse=True)
def _meta_settings(settings):
    settings.META_APP_SECRET = META_APP_SECRET
    settings.META_WEBHOOK_VERIFY_TOKEN = META_VERIFY_TOKEN
    settings.META_ACCESS_TOKEN = ""
    settings.EVOLUTION_API_KEY = ""
    settings.EVOLUTION_API_URL = ""
    return settings


# --- Cifra e protecção de credenciais ---------------------------------------


def test_cifra_credenciais_em_bd_e_nunca_expõe_em_claro(workspace):
    channel = make_meta_channel(workspace, webhook_secret="segredo-por-canal")

    account = WhatsAppAccount.objects.unscoped().get(channel=channel)
    assert account.token_encrypted.startswith("fernet:")
    assert META_TOKEN not in account.token_encrypted
    assert account.webhook_secret_encrypted.startswith("fernet:")
    assert "segredo-por-canal" not in account.webhook_secret_encrypted
    assert account.access_token == META_TOKEN
    assert account.webhook_secret == "segredo-por-canal"
    assert account.has_token and account.has_webhook_secret
    assert META_TOKEN not in str(account)


def test_crypto_roundtrip_e_erros_de_chave_ou_token():
    encrypted = encrypt_value("valor-secreto")
    assert encrypted.startswith("fernet:")
    assert decrypt_value(encrypted) == "valor-secreto"
    assert decrypt_value("") == ""

    with pytest.raises(CredentialError):
        decrypt_value("texto-sem-prefixo")
    with pytest.raises(CredentialError):
        decrypt_value("fernet:token-invalido")

    with (
        override_settings(WHATSAPP_ENCRYPTION_KEY="nao-e-uma-chave-fernet"),
        pytest.raises(ImproperlyConfigured),
    ):
        encrypt_value("x")


def test_token_e_segredo_actualizados_apenas_quando_informados(workspace):
    channel = make_meta_channel(workspace)

    services.update_channel(tenant=workspace.tenant, channel=channel, name="Novo nome")
    account = WhatsAppAccount.objects.unscoped().get(channel=channel)
    assert account.access_token == META_TOKEN

    services.update_channel(
        tenant=workspace.tenant,
        channel=channel,
        token="novo-token",
        webhook_secret="novo-segredo",
    )
    account.refresh_from_db()
    assert account.access_token == "novo-token"
    assert account.webhook_secret == "novo-segredo"
    assert "novo-token" not in account.token_encrypted


def test_identificadores_de_conta_sao_unicos_entre_tenants(workspace, other_workspace):
    make_meta_channel(workspace)

    with pytest.raises(ValidationError):
        make_meta_channel(other_workspace, name="Outro canal")

    evo = make_evolution_channel(workspace)
    with pytest.raises(ValidationError):
        make_evolution_channel(other_workspace, name="Outro evo")
    assert evo.whatsapp_account.instance_name == EVOLUTION_INSTANCE


# --- Adaptadores de provedor -------------------------------------------------


def test_meta_send_message_constroi_payload_e_usa_token(monkeypatch, workspace):
    make_meta_channel(workspace)
    account = (
        WhatsAppAccount.objects.unscoped()
        .select_related("channel")
        .get(phone_number_id=META_PHONE_ID)
    )
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return fake_http_response({"messages": [{"id": "wamid.abc"}]})

    monkeypatch.setattr(http, "request_json", fake_request)

    result = MetaCloudProvider().send_message(
        account, OutboundMessage(to="+244923456789", message_type="text", body="Olá")
    )

    assert isinstance(result, SendResult)
    assert result.provider_message_id == "wamid.abc"
    method, url, kwargs = calls[0]
    assert method == "POST"
    assert url.endswith(f"/v21.0/{META_PHONE_ID}/messages")
    assert kwargs["headers"]["Authorization"] == f"Bearer {META_TOKEN}"
    assert kwargs["json_body"]["to"] == "244923456789"
    assert kwargs["json_body"]["type"] == "text"
    assert kwargs["json_body"]["text"]["body"] == "Olá"


def test_meta_send_message_traduz_erro_http_sem_expor_token(monkeypatch, workspace):
    make_meta_channel(workspace)
    account = (
        WhatsAppAccount.objects.unscoped()
        .select_related("channel")
        .get(phone_number_id=META_PHONE_ID)
    )

    def fake_request(method, url, **kwargs):
        raise ProviderRequestError("Token inválido.", http_status=401, code="190", retryable=False)

    monkeypatch.setattr(http, "request_json", fake_request)
    with pytest.raises(ProviderRequestError) as excinfo:
        MetaCloudProvider().send_message(account, OutboundMessage(to="+244923456789", body="Olá"))

    assert excinfo.value.code == "190"
    assert excinfo.value.http_status == 401
    assert META_TOKEN not in excinfo.value.message


def test_http_client_mapeia_erros_sem_tokens(monkeypatch):
    import urllib.error

    error = urllib.error.HTTPError(
        "https://graph.facebook.com/v21.0/x", 429, "Too Many Requests", {}, None
    )

    def fake_read():
        return b'{"error": {"message": "Rate limit", "code": 4}}'

    error.read = fake_read
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(error))
    with pytest.raises(ProviderRequestError) as excinfo:
        http.request_json(
            "GET", "https://graph.facebook.com/v21.0/x", headers={"Authorization": "Bearer secreto"}
        )
    assert excinfo.value.retryable is True
    assert excinfo.value.http_status == 429
    assert "Rate limit" in excinfo.value.message
    assert "secreto" not in excinfo.value.message


def test_evolution_send_message_e_status(monkeypatch, workspace):
    make_evolution_channel(workspace)
    account = (
        WhatsAppAccount.objects.unscoped()
        .select_related("channel")
        .get(instance_name=EVOLUTION_INSTANCE)
    )
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if "sendText" in url:
            return fake_http_response({"key": {"id": "EVO-OUT-1"}, "status": "PENDING"})
        if "connectionState" in url:
            return fake_http_response({"instance": {"state": "open"}})
        return fake_http_response({})

    monkeypatch.setattr(http, "request_json", fake_request)
    provider = EvolutionProvider()

    result = provider.send_message(
        account, OutboundMessage(to="+244923456789", message_type="text", body="Oi")
    )
    assert result.provider_message_id == "EVO-OUT-1"
    method, url, kwargs = calls[0]
    assert method == "POST"
    assert url == f"{EVOLUTION_BASE_URL}/message/sendText/{EVOLUTION_INSTANCE}"
    assert kwargs["headers"]["apikey"] == EVOLUTION_TOKEN
    assert kwargs["json_body"] == {"number": "244923456789", "text": "Oi"}

    sync = provider.sync_status(account)
    assert isinstance(sync, AccountSyncResult)
    assert sync.status == "connected"


def test_evolution_nao_suporta_templates(workspace):
    make_evolution_channel(workspace)
    account = (
        WhatsAppAccount.objects.unscoped()
        .select_related("channel")
        .get(instance_name=EVOLUTION_INSTANCE)
    )
    provider = EvolutionProvider()

    with pytest.raises(ProviderUnsupportedError) as excinfo:
        provider.list_templates(account)
    assert excinfo.value.code == "provider_unsupported"

    with pytest.raises(ProviderUnsupportedError) as excinfo:
        provider.send_message(
            account,
            OutboundMessage(
                to="+244923456789", message_type="template", template_name="boas_vindas"
            ),
        )
    assert excinfo.value.code == "provider_unsupported"

    channel = Channel.objects.unscoped().get(whatsapp_account__instance_name=EVOLUTION_INSTANCE)
    with pytest.raises(ProviderUnsupportedError) as excinfo:
        services.sync_templates(tenant=workspace.tenant, channel=channel)
    assert excinfo.value.code == "provider_unsupported"


def test_webhook_signatures_e_tokens_dos_provedores(workspace):
    make_meta_channel(workspace)
    make_evolution_channel(workspace)
    account_meta = (
        WhatsAppAccount.objects.unscoped()
        .select_related("channel")
        .get(phone_number_id=META_PHONE_ID)
    )
    account_evo = (
        WhatsAppAccount.objects.unscoped()
        .select_related("channel")
        .get(instance_name=EVOLUTION_INSTANCE)
    )
    body = b'{"hello": "world"}'
    meta = MetaCloudProvider()
    assert meta.verify_webhook(
        raw_body=body,
        headers={"X-Hub-Signature-256": meta_signature(body)},
        query={},
    )
    assert not meta.verify_webhook(
        raw_body=body,
        headers={"X-Hub-Signature-256": "sha256=invalida"},
        query={},
    )

    evo = EvolutionProvider()
    assert evo.verify_webhook(
        raw_body=body, headers={"apikey": EVOLUTION_WEBHOOK_SECRET}, query={}, account=account_evo
    )
    assert evo.verify_webhook(
        raw_body=body,
        headers={},
        query={"token": EVOLUTION_WEBHOOK_SECRET},
        account=account_evo,
    )
    assert not evo.verify_webhook(
        raw_body=body, headers={"apikey": "errado"}, query={}, account=account_evo
    )
    assert not meta.verify_webhook(raw_body=body, headers={}, query={})
    assert account_meta.has_token


# --- Webhook Meta: verificação, assinatura, ingestão, duplicados ------------


def test_meta_webhook_get_verificacao(client, settings):
    response = client.get(
        META_WEBHOOK,
        {
            "hub.mode": "subscribe",
            "hub.verify_token": META_VERIFY_TOKEN,
            "hub.challenge": "desafio-123",
        },
    )
    assert response.status_code == 200
    assert response.content == b"desafio-123"
    assert response["Content-Type"].startswith("text/plain")

    wrong = client.get(
        META_WEBHOOK,
        {"hub.mode": "subscribe", "hub.verify_token": "errado", "hub.challenge": "x"},
    )
    assert wrong.status_code == 403

    settings.META_WEBHOOK_VERIFY_TOKEN = ""
    empty = client.get(
        META_WEBHOOK,
        {"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "x"},
    )
    assert empty.status_code == 403


def test_meta_webhook_assinatura_invalida_devolve_401_e_regista_evento(client, workspace):
    make_meta_channel(workspace)
    payload = meta_message_payload()

    response = post_meta(client, payload, signature="sha256=deadbeef")

    assert response.status_code == 401
    assert response.json() == {"error": "invalid_signature"}
    event = WebhookEvent.objects.get()
    assert event.provider == WebhookEvent.Provider.META_WHATSAPP
    assert event.signature_valid is False
    assert event.provider_event_id is None
    assert event.process_status == WebhookEvent.ProcessStatus.SKIPPED
    assert event.tenant_id is None
    assert "inválida" in event.error_message
    assert Contact.objects.unscoped().count() == 0
    assert Message.objects.unscoped().count() == 0


def test_meta_webhook_usa_segredo_do_canal_quando_segredo_global_ausente(
    client, workspace, settings
):
    make_meta_channel(workspace, webhook_secret="segredo-do-canal")
    settings.META_APP_SECRET = ""

    response = post_meta(client, meta_message_payload(), secret="segredo-do-canal")
    assert response.status_code == 200
    assert response.json()["status"] == "processed"

    rejected = post_meta(
        client,
        meta_message_payload(message_id="wamid.in-2"),
        secret="segredo-errado",
    )
    assert rejected.status_code == 401
    assert WebhookEvent.objects.filter(signature_valid=False).count() == 1


def test_meta_webhook_payload_json_invalido(client, workspace):
    body = b"{isto nao e json"
    response = client.post(
        META_WEBHOOK,
        data=body,
        content_type="application/json",
        HTTP_X_HUB_SIGNATURE_256=meta_signature(body),
    )
    assert response.status_code == 400
    assert WebhookEvent.objects.count() == 0


def test_meta_webhook_mensagem_recebida_cria_contacto_conversa_mensagem_e_activity(
    client, workspace
):
    make_meta_channel(workspace)

    inbound_meta_via_webhook(client, workspace)

    event = WebhookEvent.objects.get()
    assert event.provider == WebhookEvent.Provider.META_WHATSAPP
    assert event.signature_valid is True
    assert event.process_status == WebhookEvent.ProcessStatus.PROCESSED
    assert event.provider_event_id == "msg:wamid.in-1"
    assert event.event_type == WebhookEvent.EventType.MESSAGES
    assert event.tenant_id == workspace.tenant_id
    assert event.channel.name == "Atendimento Meta"

    with tenant_context(workspace.tenant):
        contact = Contact.objects.get(phone="+244923456789")
        assert contact.first_name == "Ana"
        assert contact.last_name == "Silva"
        assert contact.source == Contact.Source.WHATSAPP

        conversation = Conversation.objects.get()
        assert conversation.contact_id == contact.pk
        assert conversation.channel_id == event.channel_id
        assert conversation.status == Conversation.Status.OPEN
        assert conversation.is_unread is True
        assert conversation.last_message_preview == "Olá, preciso de ajuda"

        message = Message.objects.get()
        assert message.direction == Message.Direction.INBOUND
        assert message.provider_message_id == "wamid.in-1"
        assert message.body == "Olá, preciso de ajuda"
        assert message.status == Message.Status.DELIVERED
        assert message.webhook_event_id == event.pk
        assert message.sent_at is not None
        assert message.delivered_at == message.sent_at

        assert Activity.objects.filter(contact=contact, type=Activity.Type.MESSAGE).count() == 1


def test_meta_webhook_duplicado_nao_cria_duplicacoes(client, workspace):
    make_meta_channel(workspace)
    payload = meta_message_payload()

    first = post_meta(client, payload)
    second = post_meta(client, payload)

    assert first.status_code == 200
    assert first.json()["status"] == "processed"
    assert second.status_code == 200
    assert second.json() == {"status": "duplicate", "process_status": "duplicate"}
    assert WebhookEvent.objects.count() == 1
    with tenant_context(workspace.tenant):
        assert Contact.objects.count() == 1
        assert Conversation.objects.count() == 1
        assert Message.objects.count() == 1
        assert Activity.objects.filter(type=Activity.Type.MESSAGE).count() == 1


def test_meta_webhook_conta_desconhecida_fica_skipped(client, workspace):
    make_meta_channel(workspace)
    payload = meta_message_payload(phone_number_id="999999999")

    response = post_meta(client, payload)

    assert response.status_code == 200
    assert response.json()["status"] == "skipped"
    event = WebhookEvent.objects.get()
    assert event.process_status == WebhookEvent.ProcessStatus.SKIPPED
    assert event.tenant_id is None
    assert "Conta WhatsApp não identificada" in event.error_message


def test_meta_webhook_contacto_existente_e_reutilizado(client, workspace):
    make_meta_channel(workspace)
    existing = create_contact(
        tenant=workspace.tenant,
        first_name="Ana",
        phone="+244923456789",
        source=Contact.Source.MANUAL,
    )

    inbound_meta_via_webhook(client, workspace)

    with tenant_context(workspace.tenant):
        assert Contact.objects.filter(phone="+244923456789").count() == 1
        assert Conversation.objects.get().contact_id == existing.pk


def test_meta_webhook_segunda_mensagem_reutiliza_conversa_activa(client, workspace):
    make_meta_channel(workspace)

    inbound_meta_via_webhook(client, workspace)
    second = post_meta(
        client, meta_message_payload(message_id="wamid.in-2", text="Segunda mensagem")
    )

    assert second.json()["status"] == "processed"
    with tenant_context(workspace.tenant):
        assert Conversation.objects.count() == 1
        assert Message.objects.filter(conversation__isnull=False).count() == 2
        conversation = Conversation.objects.get()
        assert conversation.last_message_preview == "Segunda mensagem"
        assert conversation.is_unread is True


def test_meta_webhook_tipos_de_mensagem_media_localizacao_e_interactiva(client, workspace):
    make_meta_channel(workspace)
    media = meta_message_payload(
        message_id="wamid.img-1",
        message_type="image",
        extra={
            "image": {
                "id": "media-123",
                "mime_type": "image/jpeg",
                "caption": "Foto do produto",
                "filename": "foto.jpg",
            }
        },
    )
    inbound_meta_via_webhook(client, workspace, media)

    location = meta_message_payload(
        message_id="wamid.loc-1",
        message_type="location",
        extra={
            "location": {
                "latitude": -8.838,
                "longitude": 13.234,
                "name": "Luanda",
                "address": "Rua A",
            }
        },
    )
    inbound_meta_via_webhook(client, workspace, location)

    interactive = meta_message_payload(
        message_id="wamid.int-1",
        message_type="interactive",
        extra={
            "interactive": {
                "type": "button_reply",
                "button_reply": {"id": "sim", "title": "Sim"},
            }
        },
    )
    inbound_meta_via_webhook(client, workspace, interactive)

    with tenant_context(workspace.tenant):
        messages = {m.provider_message_id: m for m in Message.objects.all()}
        assert messages["wamid.img-1"].message_type == Message.MessageType.IMAGE
        assert messages["wamid.img-1"].media_meta["media_id"] == "media-123"
        assert messages["wamid.img-1"].body == "Foto do produto"
        assert messages["wamid.loc-1"].message_type == Message.MessageType.LOCATION
        assert messages["wamid.loc-1"].media_meta["latitude"] == -8.838
        assert messages["wamid.int-1"].message_type == Message.MessageType.INTERACTIVE
        assert messages["wamid.int-1"].body == "Sim"


# --- Webhook Meta: estados, templates e conta -------------------------------


def test_meta_webhook_estados_actualizam_mensagem_de_forma_monotonica(
    client, workspace, monkeypatch
):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()

    monkeypatch.setattr(
        http,
        "request_json",
        lambda *a, **k: fake_http_response({"messages": [{"id": "wamid.out-1"}]}),
    )
    message = services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        body="Resposta",
    )
    assert message.status == Message.Status.SENT

    assert (
        post_meta(client, meta_status_payload(status="delivered")).json()["status"] == "processed"
    )
    assert post_meta(client, meta_status_payload(status="read")).json()["status"] == "processed"
    # Estado anterior (fora de ordem) é ignorado.
    assert post_meta(client, meta_status_payload(status="sent")).json()["status"] == "processed"

    with tenant_context(workspace.tenant):
        message.refresh_from_db()
        assert message.status == Message.Status.READ
        assert message.sent_at is not None
        assert message.delivered_at is not None
        assert message.read_at is not None

    assert WebhookEvent.objects.filter(event_type=WebhookEvent.EventType.STATUSES).count() == 3


def test_meta_webhook_estado_failed_marca_erro_e_degrada_canal(client, workspace, monkeypatch):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()

    monkeypatch.setattr(
        http,
        "request_json",
        lambda *a, **k: fake_http_response({"messages": [{"id": "wamid.out-fail"}]}),
    )
    message = services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        body="Vai falhar",
    )

    response = post_meta(
        client,
        meta_status_payload(
            message_id="wamid.out-fail",
            status="failed",
            errors=[{"code": 131042, "title": "Problema de pagamento"}],
        ),
    )
    assert response.status_code == 200

    with tenant_context(workspace.tenant):
        message.refresh_from_db()
        assert message.status == Message.Status.FAILED
        assert message.error_code == "131042"
        assert "pagamento" in message.error_message
        channel = Channel.objects.get(pk=message.conversation.channel_id)
        assert channel.status == Channel.Status.DEGRADED
        assert Notification.objects.filter(user=workspace.owner, type="whatsapp.channel").exists()


def test_meta_webhook_estado_para_mensagem_desconhecida_e_aceite(client, workspace):
    make_meta_channel(workspace)
    payload = meta_status_payload(message_id="wamid.desconhecida", status="delivered")

    response = post_meta(client, payload)

    assert response.status_code == 200
    assert WebhookEvent.objects.get().process_status == WebhookEvent.ProcessStatus.PROCESSED


def test_templates_sincronizacao_e_evento_de_estado(client, workspace, monkeypatch):
    channel = make_meta_channel(workspace)
    template_payload = {
        "data": [
            {
                "id": "tpl-meta-1",
                "name": "boas_vindas",
                "language": "pt",
                "category": "UTILITY",
                "status": "pending",
                "components": [
                    {"type": "HEADER", "text": "Olá {{1}}"},
                    {"type": "BODY", "text": "Bem-vindo {{1}}"},
                    {"type": "FOOTER", "text": "Equipa"},
                ],
            },
            {
                "id": "tpl-meta-2",
                "name": "promo",
                "language": "pt_BR",
                "category": "MARKETING",
                "status": "approved",
                "components": [{"type": "BODY", "text": "Promoção!"}],
            },
        ]
    }
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return fake_http_response(template_payload)

    monkeypatch.setattr(http, "request_json", fake_request)
    result = services.sync_templates(tenant=workspace.tenant, channel=channel)
    assert result == {"created": 2, "updated": 0, "total": 2}
    assert calls[0][1] == f"https://graph.facebook.com/v21.0/{META_WABA_ID}/message_templates"
    assert calls[0][2]["params"]["fields"].startswith("id,name,language")

    with tenant_context(workspace.tenant):
        template = WhatsAppTemplate.objects.get(meta_template_id="tpl-meta-1")
        assert template.name == "boas_vindas"
        assert template.header == "Olá {{1}}"
        assert template.body == "Bem-vindo {{1}}"
        assert template.footer == "Equipa"
        assert template.variables == [{"index": 1}]
        assert template.status == WhatsAppTemplate.Status.PENDING
        assert template.synced_at is not None

    # Segunda sincronização actualiza o que já existe.
    template_payload["data"][0]["status"] = "approved"
    template_payload["data"] = template_payload["data"][:1]
    result = services.sync_templates(tenant=workspace.tenant, channel=channel)
    assert result == {"created": 0, "updated": 1, "total": 1}
    with tenant_context(workspace.tenant):
        template.refresh_from_db()
        assert template.status == WhatsAppTemplate.Status.APPROVED

    # Evento de webhook da Meta actualiza o estado do template (resolução por waba_id).
    response = post_meta(
        client, meta_template_status_payload(status="REJECTED", reason="Conteúdo proibido")
    )
    assert response.json()["status"] == "processed"
    with tenant_context(workspace.tenant):
        template.refresh_from_db()
        assert template.status == WhatsAppTemplate.Status.REJECTED
        assert "proibido" in template.rejected_reason


def test_webhook_meta_evento_de_conta_actualiza_qualidade_e_notifica(client, workspace):
    make_meta_channel(workspace)

    response = post_meta(client, meta_account_update_payload())

    assert response.status_code == 200
    assert response.json()["status"] == "processed"
    with tenant_context(workspace.tenant):
        account = WhatsAppAccount.objects.get(phone_number_id=META_PHONE_ID)
        assert account.quality_rating == "YELLOW"
        assert account.messaging_limit_tier == 1000
        assert account.channel.status == Channel.Status.DEGRADED
        notification = Notification.objects.get(user=workspace.owner, type="whatsapp.channel")
        assert "Actualização da conta WhatsApp" in notification.title
        assert notification.link == "/whatsapp/channels/"
        assert "qualidade" in notification.body
        assert "limite de envio" in notification.body


# --- Webhook Evolution -------------------------------------------------------


def test_evolution_webhook_mensagem_recebida_e_duplicado(client, workspace):
    make_evolution_channel(workspace)
    payload = evolution_message_payload()

    first = post_evolution(client, payload)
    second = post_evolution(client, payload)

    assert first.status_code == 200
    assert first.json()["status"] == "processed"
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    assert WebhookEvent.objects.count() == 1
    event = WebhookEvent.objects.get()
    assert event.provider == WebhookEvent.Provider.EVOLUTION_API
    assert event.provider_event_id == "msg:EVO-IN-1"
    assert event.tenant_id == workspace.tenant_id

    with tenant_context(workspace.tenant):
        contact = Contact.objects.get(phone="+244923456789")
        assert contact.first_name == "Carlos"
        message = Message.objects.get()
        assert message.provider_message_id == "EVO-IN-1"
        assert message.direction == Message.Direction.INBOUND
        assert message.body == "Olá via Evolution"


def test_evolution_webhook_token_invalido_devolve_401(client, workspace):
    make_evolution_channel(workspace)

    response = post_evolution(client, evolution_message_payload(), token="token-errado")

    assert response.status_code == 401
    assert response.json() == {"error": "invalid_token"}
    event = WebhookEvent.objects.get()
    assert event.provider == WebhookEvent.Provider.EVOLUTION_API
    assert event.signature_valid is False
    assert event.process_status == WebhookEvent.ProcessStatus.SKIPPED
    assert Message.objects.unscoped().count() == 0


def test_evolution_webhook_token_por_query_e_ignora_mensagens_proprias(client, workspace):
    make_evolution_channel(workspace)

    own = post_evolution(
        client,
        evolution_message_payload(message_id="EVO-own", from_me=True),
        use_query=True,
    )
    assert own.status_code == 200
    assert own.json()["status"] == "processed"

    incoming = post_evolution(
        client,
        evolution_message_payload(message_id="EVO-in-2"),
        use_query=True,
    )
    assert incoming.json()["status"] == "processed"
    with tenant_context(workspace.tenant):
        assert Message.objects.count() == 1
        assert Message.objects.get().provider_message_id == "EVO-in-2"


def test_evolution_webhook_estados_e_connection_update(client, workspace, monkeypatch):
    make_evolution_channel(workspace)
    post_evolution(client, evolution_message_payload())
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()

    monkeypatch.setattr(
        http,
        "request_json",
        lambda *a, **k: fake_http_response({"key": {"id": "EVO-OUT-1"}}),
    )
    message = services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        body="Resposta",
    )
    assert message.status == Message.Status.SENT

    assert (
        post_evolution(client, evolution_status_payload(status="DELIVERY_ACK")).json()["status"]
        == "processed"
    )
    assert (
        post_evolution(client, evolution_status_payload(status="READ")).json()["status"]
        == "processed"
    )
    with tenant_context(workspace.tenant):
        message.refresh_from_db()
        assert message.status == Message.Status.READ
        assert message.read_at is not None

    connection = {
        "event": "connection.update",
        "instance": EVOLUTION_INSTANCE,
        "data": {"instance": EVOLUTION_INSTANCE, "state": "close"},
    }
    response = post_evolution(client, connection)
    assert response.json()["status"] == "processed"
    with tenant_context(workspace.tenant):
        channel = Channel.objects.get(whatsapp_account__instance_name=EVOLUTION_INSTANCE)
        assert channel.status == Channel.Status.DISCONNECTED


def test_evolution_webhook_erro_de_envio_marca_failed(client, workspace, monkeypatch):
    make_evolution_channel(workspace)
    post_evolution(client, evolution_message_payload())
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()
    monkeypatch.setattr(
        http,
        "request_json",
        lambda *a, **k: fake_http_response({"key": {"id": "EVO-OUT-ERR"}}),
    )
    message = services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        body="Vai falhar",
    )

    payload = {
        "event": "messages.update",
        "instance": EVOLUTION_INSTANCE,
        "data": {
            "key": {"id": "EVO-OUT-ERR"},
            "update": {
                "status": "ERROR",
                "error": {"code": "500", "message": "Número não existe"},
            },
        },
    }
    response = post_evolution(client, payload)
    assert response.json()["status"] == "processed"
    with tenant_context(workspace.tenant):
        message.refresh_from_db()
        assert message.status == Message.Status.FAILED
        assert message.error_code == "500"
        assert "não existe" in message.error_message


# --- Envio de mensagens (serviço + task Celery) ------------------------------


def test_envio_meta_pela_task_guarda_id_do_provedor(client, workspace, monkeypatch):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()

    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return fake_http_response({"messages": [{"id": "wamid.out-99"}]})

    monkeypatch.setattr(http, "request_json", fake_request)
    sent = services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        body="Resposta ao cliente",
        client_message_id="msg-cliente-1",
    )

    assert sent.status == Message.Status.SENT
    assert sent.provider_message_id == "wamid.out-99"
    assert sent.client_message_id == "msg-cliente-1"
    assert sent.sent_at is not None
    assert len(calls) == 1
    assert calls[0][2]["json_body"]["text"]["body"] == "Resposta ao cliente"

    with tenant_context(workspace.tenant):
        conversation.refresh_from_db()
        assert conversation.last_message_preview == "Resposta ao cliente"
        assert conversation.first_response_at is not None
        contact = conversation.contact
        assert Activity.objects.filter(contact=contact, type=Activity.Type.MESSAGE).count() == 2
        messages = list(Message.objects.order_by("id"))
        assert [m.direction for m in messages] == [
            Message.Direction.INBOUND,
            Message.Direction.OUTBOUND,
        ]
        assert messages[1].sender_type == Message.SenderType.AGENT
        assert messages[1].sender_id == workspace.owner.pk


def test_envio_idempotente_por_client_message_id_e_conflito(client, workspace, monkeypatch):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()

    calls = []
    monkeypatch.setattr(
        http,
        "request_json",
        lambda *a, **k: (
            calls.append(1) or fake_http_response({"messages": [{"id": "wamid.out-idem"}]})
        ),
    )
    first = services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        body="Mesma mensagem",
        client_message_id="idem-1",
    )
    second = services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        body="Mesma mensagem",
        client_message_id="idem-1",
    )

    assert first.pk == second.pk
    assert len(calls) == 1
    with tenant_context(workspace.tenant):
        assert Message.objects.filter(direction=Message.Direction.OUTBOUND).count() == 1

    with pytest.raises(MessageIdempotencyConflict):
        services.send_message(
            tenant=workspace.tenant,
            conversation=conversation,
            sender=workspace.owner,
            body="Conteúdo diferente",
            client_message_id="idem-1",
        )


def test_janela_de_atendimento_bloqueia_mensagem_livre(client, workspace):
    make_meta_channel(workspace)
    with tenant_context(workspace.tenant):
        contact = create_contact(
            tenant=workspace.tenant,
            first_name="Sem janela",
            phone="+244923456780",
        )
        channel = Channel.objects.get()
        conversation = Conversation.objects.create(
            tenant=workspace.tenant, channel=channel, contact=contact
        )

    with pytest.raises(ValidationError) as excinfo:
        services.send_message(
            tenant=workspace.tenant, conversation=conversation, sender=workspace.owner, body="Oi"
        )
    assert "janela de atendimento" in " ".join(excinfo.value.messages).lower()

    # Fora da janela mesmo com mensagem recebida antiga.
    with tenant_context(workspace.tenant):
        message = Message.objects.create(
            tenant=workspace.tenant,
            conversation=conversation,
            contact=contact,
            direction=Message.Direction.INBOUND,
            sender_type=Message.SenderType.CONTACT,
            provider_message_id="wamid.antiga",
            message_type=Message.MessageType.TEXT,
            body="Antiga",
            status=Message.Status.DELIVERED,
        )
        Message.objects.filter(pk=message.pk).update(
            created_at=timezone.now() - timedelta(hours=25)
        )
    with pytest.raises(ValidationError):
        services.send_message(
            tenant=workspace.tenant, conversation=conversation, sender=workspace.owner, body="Oi"
        )


def test_envio_template_meta_renderiza_variaveis_e_ignora_janela(client, workspace, monkeypatch):
    channel = make_meta_channel(workspace)

    templates_payload = {
        "data": [
            {
                "id": "tpl-meta-1",
                "name": "boas_vindas",
                "language": "pt",
                "category": "UTILITY",
                "status": "APPROVED",
                "components": [{"type": "BODY", "text": "Olá {{1}}, confirma a marcação?"}],
            }
        ]
    }
    monkeypatch.setattr(http, "request_json", lambda *a, **k: fake_http_response(templates_payload))
    services.sync_templates(tenant=workspace.tenant, channel=channel)

    with tenant_context(workspace.tenant):
        contact = create_contact(tenant=workspace.tenant, first_name="Ana", phone="+244923456781")
        conversation = Conversation.objects.create(
            tenant=workspace.tenant, channel=channel, contact=contact
        )

    calls = []

    def fake_send(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return fake_http_response({"messages": [{"id": "wamid.tpl-1"}]})

    monkeypatch.setattr(http, "request_json", fake_send)

    with pytest.raises(ValidationError) as excinfo:
        services.send_message(
            tenant=workspace.tenant,
            conversation=conversation,
            sender=workspace.owner,
            message_type=Message.MessageType.TEMPLATE,
            template_name="boas_vindas",
            template_variables={},
        )
    assert "variáveis" in " ".join(excinfo.value.messages)

    sent = services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        message_type=Message.MessageType.TEMPLATE,
        template_name="boas_vindas",
        template_language="pt",
        template_variables={"1": "Ana"},
    )
    assert sent.status == Message.Status.SENT
    assert sent.message_type == Message.MessageType.TEMPLATE
    assert sent.body == "Olá Ana, confirma a marcação?"
    assert sent.template is not None
    assert sent.template_variables == {"1": "Ana"}

    payload = calls[0][2]["json_body"]
    assert payload["type"] == "template"
    assert payload["template"]["name"] == "boas_vindas"
    assert payload["template"]["language"] == {"code": "pt"}
    assert payload["template"]["components"] == [
        {"type": "body", "parameters": [{"type": "text", "text": "Ana"}]}
    ]


def test_envio_template_evolucao_devolve_provider_unsupported(client, workspace, monkeypatch):
    make_evolution_channel(workspace)
    post_evolution(client, evolution_message_payload())
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()

    with pytest.raises(ProviderUnsupportedError) as excinfo:
        services.send_message(
            tenant=workspace.tenant,
            conversation=conversation,
            sender=workspace.owner,
            message_type=Message.MessageType.TEMPLATE,
            template_name="boas_vindas",
        )
    assert excinfo.value.code == "provider_unsupported"


def test_falha_no_envio_marca_failed_e_notifica_sem_expor_token(
    client, workspace, monkeypatch, caplog
):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()

    def fake_request(method, url, **kwargs):
        raise ProviderRequestError(
            "Problema de pagamento na conta Meta.", http_status=400, code="131042"
        )

    monkeypatch.setattr(http, "request_json", fake_request)
    with caplog.at_level(logging.DEBUG):
        sent = services.send_message(
            tenant=workspace.tenant,
            conversation=conversation,
            sender=workspace.owner,
            body="Mensagem que falha",
        )

    assert sent.status == Message.Status.FAILED
    assert sent.error_code == "131042"
    assert "pagamento" in sent.error_message
    assert sent.provider_message_id == ""
    assert META_TOKEN not in caplog.text
    assert META_TOKEN not in sent.error_message

    with tenant_context(workspace.tenant):
        channel = Channel.objects.get()
        assert channel.status == Channel.Status.DEGRADED
        notification = Notification.objects.get(
            user=workspace.owner, type="whatsapp.message_failed"
        )
        assert notification.link == "/whatsapp/"
        assert META_TOKEN not in notification.body
        assert Notification.objects.filter(user=workspace.owner, type="whatsapp.channel").exists()


def test_sincronizar_estado_do_canal_actualiza_conta_e_trata_erros(workspace, monkeypatch):
    channel = make_meta_channel(workspace)

    monkeypatch.setattr(
        http,
        "request_json",
        lambda *a, **k: fake_http_response(
            {
                "display_phone_number": "+244 923 456 789",
                "verified_name": "Empresa A, Lda",
                "quality_rating": "GREEN",
                "messaging_limit_tier": "TIER_1K",
            }
        ),
    )
    result = services.sync_channel_status(tenant=workspace.tenant, channel=channel)
    assert result.status == "connected"
    account = WhatsAppAccount.objects.unscoped().get(channel=channel)
    assert account.quality_rating == "GREEN"
    assert account.messaging_limit_tier == 1000
    assert account.business_name == "Empresa A, Lda"
    assert account.last_sync_at is not None
    assert Channel.objects.unscoped().get(pk=channel.pk).status == Channel.Status.CONNECTED

    def failing(*args, **kwargs):
        raise ProviderRequestError("Timeout", code="network_error", retryable=True)

    monkeypatch.setattr(http, "request_json", failing)
    with pytest.raises(ProviderRequestError):
        services.sync_channel_status(tenant=workspace.tenant, channel=channel)
    assert Channel.objects.unscoped().get(pk=channel.pk).status == Channel.Status.DEGRADED


def test_task_conversations_send_message_tem_nome_e_falha_sem_conta(workspace):
    from apps.whatsapp.tasks import process_meta_event, send_conversation_message

    assert process_meta_event.name == "webhooks.process_meta_event"
    assert send_conversation_message.name == "conversations.send_message"

    channel = make_meta_channel(workspace)
    with tenant_context(workspace.tenant):
        account = WhatsAppAccount.objects.get(channel=channel)
        account.delete()
        channel.refresh_from_db()
        contact = create_contact(
            tenant=workspace.tenant, first_name="Sem conta", phone="+244923456782"
        )
        conversation = Conversation.objects.create(
            tenant=workspace.tenant, channel=channel, contact=contact
        )
        message = Message.objects.create(
            tenant=workspace.tenant,
            conversation=conversation,
            contact=contact,
            direction=Message.Direction.OUTBOUND,
            sender_type=Message.SenderType.SYSTEM,
            message_type=Message.MessageType.TEXT,
            body="Sem conta",
            status=Message.Status.QUEUED,
        )
        ids = (conversation.pk, message.pk)

    result = send_conversation_message.apply(
        kwargs={
            "tenant_id": workspace.tenant_id,
            "conversation_id": ids[0],
            "message_id": ids[1],
        }
    ).get()
    assert result["status"] == Message.Status.FAILED
    assert Message.objects.unscoped().get(pk=ids[1]).error_code == "channel_not_configured"


# --- Reprocessamento (superadmin, auditado) ----------------------------------


def test_reprocessamento_de_webhooks_failed_por_superadmin(client, workspace, monkeypatch):
    make_meta_channel(workspace)
    original = services._process_inbound_message
    monkeypatch.setattr(
        services,
        "_process_inbound_message",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("falha simulada")),
    )
    response = post_meta(client, meta_message_payload())
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    event = WebhookEvent.objects.get()
    assert event.process_status == WebhookEvent.ProcessStatus.FAILED
    assert "falha simulada" in event.error_message

    monkeypatch.setattr(services, "_process_inbound_message", original)
    admin = make_user("superadmin@bomclique.com", is_platform_admin=True)
    token, _ = Token.objects.get_or_create(user=admin)
    auth = {"HTTP_AUTHORIZATION": f"Token {token.key}"}
    api_response = client.post(
        REPROCESS_API,
        data=json.dumps({"provider": "meta_whatsapp", "limit": 10}),
        content_type="application/json",
        **auth,
    )

    assert api_response.status_code == 200
    body = api_response.json()
    assert body["enqueued"] == 1
    assert body["skipped"] == 0
    assert body["event_ids"] == [str(event.public_id)]
    assert body["statuses"] == ["processed"]
    event.refresh_from_db()
    assert event.process_status == WebhookEvent.ProcessStatus.PROCESSED
    with tenant_context(workspace.tenant):
        assert Message.objects.filter(provider_message_id="wamid.in-1").count() == 1


def test_reprocessamento_exige_superadmin(client, workspace):
    token, _ = Token.objects.get_or_create(user=workspace.owner)
    auth = {"HTTP_AUTHORIZATION": f"Token {token.key}"}

    forbidden = client.post(
        REPROCESS_API,
        data=json.dumps({}),
        content_type="application/json",
        **auth,
    )
    assert forbidden.status_code == 403

    anonymous = client.post(REPROCESS_API, data=json.dumps({}), content_type="application/json")
    assert anonymous.status_code == 401


def test_reprocessamento_valida_provider_e_limit(client, workspace):
    admin = make_user("superadmin2@bomclique.com", is_platform_admin=True)
    token, _ = Token.objects.get_or_create(user=admin)
    auth = {"HTTP_AUTHORIZATION": f"Token {token.key}"}

    invalid_provider = client.post(
        REPROCESS_API,
        data=json.dumps({"provider": "outro"}),
        content_type="application/json",
        **auth,
    )
    assert invalid_provider.status_code == 400
    assert invalid_provider.json()["error"]["code"] == "validation_error"

    invalid_limit = client.post(
        REPROCESS_API,
        data=json.dumps({"limit": "muitos"}),
        content_type="application/json",
        **auth,
    )
    assert invalid_limit.status_code == 400


# --- Interface web, navegação e permissões -----------------------------------


def test_index_do_whatsapp_redirecciona_conforme_permissao(client, workspace):
    open_session(client, workspace.owner, workspace)
    response = client.get(reverse("whatsapp:index"))
    assert response.status_code == 302
    assert response["Location"] == reverse("whatsapp:channel_list")

    agente = add_user_to(workspace, "agente-index@example.com", "agent").user
    open_session(client, agente, workspace)
    response = client.get(reverse("whatsapp:index"))
    assert response.status_code == 302
    assert response["Location"] == reverse("whatsapp:template_list")


def test_canais_ui_criar_editar_e_nao_reexibir_token(client, workspace):
    open_session(client, workspace.owner, workspace)
    create_url = reverse("whatsapp:channel_create")

    response = client.get(create_url)
    assert response.status_code == 200
    assert "Novo canal WhatsApp" in response.content.decode()

    payload = {
        "name": "Atendimento Comercial",
        "provider": WhatsAppAccount.Provider.META_CLOUD,
        "phone_number_id": META_PHONE_ID,
        "waba_id": META_WABA_ID,
        "display_phone": "+244923456789",
        "base_url": "",
        "instance_name": "",
        "token": META_TOKEN,
        "webhook_secret": "",
    }
    response = client.post(create_url, payload)
    assert response.status_code == 302
    assert response["Location"] == reverse("whatsapp:channel_list")
    channel = Channel.objects.unscoped().get(name="Atendimento Comercial")
    account = WhatsAppAccount.objects.unscoped().get(channel=channel)
    assert account.access_token == META_TOKEN
    assert account.token_encrypted.startswith("fernet:")

    listing = client.get(reverse("whatsapp:channel_list"))
    assert listing.status_code == 200
    html = listing.content.decode()
    assert "Atendimento Comercial" in html
    assert "Meta WhatsApp Cloud API" in html
    assert "Token configurado" in html
    assert META_TOKEN not in html

    # Editar sem novo token mantém a credencial actual.
    edit_url = reverse("whatsapp:channel_update", args=[channel.public_id])
    payload["name"] = "Atendimento Comercial 2"
    payload["token"] = ""
    response = client.post(edit_url, payload)
    assert response.status_code == 302
    channel = Channel.objects.unscoped().get(pk=channel.pk)
    account = WhatsAppAccount.objects.unscoped().get(channel=channel)
    assert channel.name == "Atendimento Comercial 2"
    assert account.access_token == META_TOKEN
    assert META_TOKEN not in client.get(edit_url).content.decode()

    # Desactivar/activar e testar ligação.
    toggle_url = reverse("whatsapp:channel_toggle", args=[channel.public_id])
    assert client.post(toggle_url).status_code == 302
    assert Channel.objects.unscoped().get(pk=channel.pk).is_active is False
    assert Channel.objects.unscoped().get(pk=channel.pk).status == Channel.Status.DISCONNECTED

    sync_url = reverse("whatsapp:channel_sync", args=[channel.public_id])
    with override_settings(META_GRAPH_API_VERSION="v21.0"):
        from apps.whatsapp.providers import http as provider_http

        original = provider_http.request_json
        try:
            provider_http.request_json = lambda *a, **k: fake_http_response(
                {"display_phone_number": "+244923456789", "quality_rating": "GREEN"}
            )
            response = client.post(sync_url, follow=True)
        finally:
            provider_http.request_json = original
    assert response.status_code == 200
    assert "Estado do canal actualizado" in response.content.decode()


def test_canais_ui_validacao_de_formulario(client, workspace, settings):
    settings.META_ACCESS_TOKEN = ""
    open_session(client, workspace.owner, workspace)
    response = client.post(
        reverse("whatsapp:channel_create"),
        {
            "name": "",
            "provider": WhatsAppAccount.Provider.META_CLOUD,
            "phone_number_id": "",
            "waba_id": "",
            "display_phone": "invalido",
            "base_url": "",
            "instance_name": "",
            "token": "",
            "webhook_secret": "",
        },
    )
    assert response.status_code == 200
    html = response.content.decode()
    assert "Este campo é obrigatório" in html or "Obrigatório" in html or "obrigatório" in html
    assert Channel.objects.unscoped().count() == 0


def test_perfis_sem_permissao_nao_acessem_canais_registos_ou_custos(client, workspace):
    agente = add_user_to(workspace, "agente-whatsapp@example.com", "agent").user
    open_session(client, agente, workspace)

    assert client.get(reverse("whatsapp:channel_list")).status_code == 403
    assert client.get(reverse("whatsapp:channel_create")).status_code == 403
    assert client.get(reverse("whatsapp:event_list")).status_code == 403
    assert client.get(reverse("whatsapp:costs")).status_code == 403
    assert client.get(reverse("whatsapp:template_list")).status_code == 200

    analista = add_user_to(workspace, "analista-whatsapp@example.com", "analyst").user
    open_session(client, analista, workspace)
    assert client.get(reverse("whatsapp:channel_list")).status_code == 200
    assert client.get(reverse("whatsapp:channel_create")).status_code == 403
    assert client.get(reverse("whatsapp:costs")).status_code == 200


def test_supervisor_ve_canais_mas_nao_os_edita_e_marketing_nao_acessa_canais(client, workspace):
    supervisor = add_user_to(workspace, "supervisor-whatsapp@example.com", "supervisor").user
    open_session(client, supervisor, workspace)
    assert client.get(reverse("whatsapp:channel_list")).status_code == 200
    assert client.get(reverse("whatsapp:channel_create")).status_code == 403

    marketing = add_user_to(workspace, "marketing-whatsapp@example.com", "marketing_manager").user
    open_session(client, marketing, workspace)
    # Marketing Manager vê templates e custos, mas não canais.
    assert client.get(reverse("whatsapp:channel_list")).status_code == 403
    assert client.get(reverse("whatsapp:template_list")).status_code == 200
    assert client.get(reverse("whatsapp:costs")).status_code == 200


def test_isolamento_de_tenant_nos_canais_e_registos(client, workspace, other_workspace):
    channel = make_meta_channel(workspace, name="Canal da Empresa A")
    post_meta(client, meta_message_payload())
    # Outro tenant não vê o canal nem os eventos no UI. Evento com número desconhecido
    # fica sem tenant (skipped), visível apenas na plataforma.
    post_meta(
        client,
        meta_message_payload(message_id="wamid.sem-conta", phone_number_id="000000000"),
    )
    other_owner = other_workspace.owner
    open_session(client, other_owner, other_workspace)
    response = client.get(reverse("whatsapp:channel_list"))
    assert response.status_code == 200
    assert "Canal da Empresa A" not in response.content.decode()
    events = client.get(reverse("whatsapp:event_list"))
    assert events.status_code == 200
    assert events.context["events"].count() == 0

    # Não é possível editar canal de outro tenant pelo URL.
    edit_url = reverse("whatsapp:channel_update", args=[channel.public_id])
    assert client.get(edit_url).status_code == 404

    # O evento sem conta (do outro tenant, skipped) fica visível apenas na plataforma.
    assert WebhookEvent.objects.filter(tenant__isnull=True).count() == 1


def test_registos_de_webhook_e_custos_mostram_dados_reais(client, workspace, monkeypatch):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()
        contact = conversation.contact
    monkeypatch.setattr(
        http,
        "request_json",
        lambda *a, **k: fake_http_response({"messages": [{"id": "wamid.out-cost"}]}),
    )
    services.send_message(
        tenant=workspace.tenant,
        conversation=conversation,
        sender=workspace.owner,
        body="Mensagem facturável",
    )

    open_session(client, workspace.owner, workspace)
    events = client.get(reverse("whatsapp:event_list"))
    assert events.status_code == 200
    assert "Processado" in events.content.decode()
    assert events.context["failed_count"] == 0

    costs = client.get(reverse("whatsapp:costs"))
    assert costs.status_code == 200
    assert costs.context["total_messages"] == 1
    row = costs.context["usage_rows"][0]
    assert row["channel"] == "Atendimento Meta"
    assert row["provider"] == "Meta WhatsApp Cloud API"
    assert row["total"] == 1

    with tenant_context(workspace.tenant):
        assert Notification.objects.count() == 0
        assert contact.pk == conversation.contact_id


def test_templates_ui_sincronizar_com_meta_e_erro_evolution(client, workspace, monkeypatch):
    meta_channel = make_meta_channel(workspace)
    evo_channel = make_evolution_channel(workspace)
    payload = {
        "data": [
            {
                "id": "tpl-ui-1",
                "name": "confirmacao",
                "language": "pt",
                "category": "UTILITY",
                "status": "APPROVED",
                "components": [{"type": "BODY", "text": "Confirmado {{1}}"}],
            }
        ]
    }
    monkeypatch.setattr(http, "request_json", lambda *a, **k: fake_http_response(payload))
    open_session(client, workspace.owner, workspace)

    sync_url = reverse("whatsapp:template_sync", args=[meta_channel.public_id])
    response = client.post(sync_url, follow=True)
    assert response.status_code == 200
    assert "Templates sincronizados" in response.content.decode()
    listing = client.get(reverse("whatsapp:template_list"))
    assert listing.status_code == 200
    assert "confirmacao" in listing.content.decode()
    assert listing.context["templates"].count() == 1

    evo_sync_url = reverse("whatsapp:template_sync", args=[evo_channel.public_id])
    response = client.post(evo_sync_url, follow=True)
    assert response.status_code == 200
    assert "provider_unsupported" in response.content.decode()


def test_agente_nao_pode_sincronizar_templates(client, workspace, monkeypatch):
    meta_channel = make_meta_channel(workspace)
    agente = add_user_to(workspace, "agente-tpl@example.com", "agent").user
    open_session(client, agente, workspace)

    response = client.post(reverse("whatsapp:template_sync", args=[meta_channel.public_id]))

    assert response.status_code == 403


def test_marketing_manager_pode_sincronizar_templates(client, workspace, monkeypatch):
    meta_channel = make_meta_channel(workspace)
    marketing = add_user_to(workspace, "marketing-tpl@example.com", "marketing_manager").user
    open_session(client, marketing, workspace)
    payload = {"data": []}
    monkeypatch.setattr(http, "request_json", lambda *a, **k: fake_http_response(payload))

    response = client.post(
        reverse("whatsapp:template_sync", args=[meta_channel.public_id]), follow=True
    )

    assert response.status_code == 200
    assert "Templates sincronizados: 0" in response.content.decode()


def test_navegacao_whatsapp_activa_e_visivel(client, workspace):
    open_session(client, workspace.owner, workspace)

    home = client.get(reverse("core:home"))
    assert home.status_code == 200
    assert f'href="{reverse("whatsapp:index")}"' in home.content.decode()

    channels = client.get(reverse("whatsapp:channel_list"))
    assert channels.status_code == 200
    html = channels.content.decode()
    # O item do menu fica activo em qualquer página do módulo (o separador também tem
    # aria-current, por isso verifica-se a âncora do menu principal).
    assert re.search(r'<a href="/whatsapp/"[^>]*aria-current="page"', html), (
        "item WhatsApp do menu deve estar activo em /whatsapp/channels/"
    )
    assert html.count('aria-current="page"') >= 2


def test_eventos_falhados_aparecem_no_ui_e_permitem_filtro(client, workspace, monkeypatch):
    make_meta_channel(workspace)
    monkeypatch.setattr(
        services,
        "_process_inbound_message",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("erro de processamento")),
    )
    post_meta(client, meta_message_payload())
    open_session(client, workspace.owner, workspace)

    listing = client.get(reverse("whatsapp:event_list"), {"status": "failed"})
    assert listing.status_code == 200
    html = listing.content.decode()
    assert "erro de processamento" in html
    assert listing.context["failed_count"] == 1
    assert listing.context["events"].count() == 1

    only_processed = client.get(reverse("whatsapp:event_list"), {"status": "processed"})
    assert only_processed.context["events"].count() == 0


def test_webhooks_publicos_nao_exigem_login_e_nao_abrem_tenant(client):
    response = client.get(
        META_WEBHOOK,
        {"hub.mode": "subscribe", "hub.verify_token": META_VERIFY_TOKEN, "hub.challenge": "ok"},
    )
    assert response.status_code == 200
    response = post_meta(client, {"object": "whatsapp_business_account", "entry": []})
    assert response.status_code == 200
    assert response.json()["status"] == "skipped"


# --- Desempenho/robustez dos parsers ----------------------------------------


def test_parsers_toleram_payloads_vazios_ou_inesperados():
    meta = MetaCloudProvider()
    parsed = meta.process_webhook({})
    assert isinstance(parsed, ParsedWebhook)
    assert parsed.is_empty
    assert parsed.event_type == "unknown"
    parsed = meta.process_webhook({"entry": [{"changes": [{"value": None}]}]})
    assert parsed.is_empty

    evo = EvolutionProvider()
    parsed = evo.process_webhook({})
    assert isinstance(parsed, ParsedWebhook)
    assert parsed.is_empty
    parsed = evo.process_webhook({"event": "messages.upsert", "data": "invalido"})
    assert parsed.is_empty
    parsed = evo.process_webhook(
        {"event": "messages.upsert", "data": {"key": {"remoteJid": "123@g.us", "id": "x"}}}
    )
    assert parsed.is_empty


def test_event_id_de_lote_e_estavel_para_varias_mensagens():
    payload = meta_message_payload()
    first = payload["entry"][0]["changes"][0]["value"]
    second_message = dict(first["messages"][0], id="wamid.in-2", text={"body": "Outra"})
    first["messages"].append(second_message)
    parsed = MetaCloudProvider().process_webhook(payload)
    assert len(parsed.messages) == 2
    assert parsed.event_id.startswith("batch:")


def test_task_webhooks_process_evolution_event_nome():
    from apps.whatsapp.tasks import process_evolution_event

    assert process_evolution_event.name == "webhooks.process_evolution_event"


def test_notificacoes_de_conta_nao_falham_quando_canal_desactivado(client, workspace):
    channel = make_meta_channel(workspace)
    services.set_channel_active(tenant=workspace.tenant, channel=channel, active=False)
    # Mesmo desactivado, o evento de conta é registado e processado sem notificar degradação.
    response = post_meta(client, meta_account_update_payload())
    assert response.status_code == 200
    assert response.json()["status"] == "processed"
    with tenant_context(workspace.tenant):
        account = WhatsAppAccount.objects.get(phone_number_id=META_PHONE_ID)
        assert account.quality_rating == "YELLOW"
        assert account.channel.status == Channel.Status.DEGRADED
        assert account.channel.is_active is False
        assert Notification.objects.filter(user=workspace.owner, type="whatsapp.channel").exists()


def test_webhook_evolution_instancia_desconhecida_fica_skipped(client, workspace):
    make_evolution_channel(workspace)
    response = post_evolution(
        client,
        evolution_message_payload(instance="instancia-desconhecida"),
        token=EVOLUTION_WEBHOOK_SECRET,
    )
    # Sem conta resolve o token de fallback? Com conta desconhecida usa EVOLUTION_API_KEY (vazio) -> 401.
    assert response.status_code == 401
    assert WebhookEvent.objects.filter(signature_valid=False).count() == 1

    settings_key = "chave-global-evolution"
    with override_settings(EVOLUTION_API_KEY=settings_key):
        response = post_evolution(
            client,
            evolution_message_payload(instance="instancia-desconhecida"),
            token=settings_key,
        )
        assert response.status_code == 200
        assert response.json()["status"] == "skipped"
        event = WebhookEvent.objects.filter(signature_valid=True).get()
        assert event.process_status == WebhookEvent.ProcessStatus.SKIPPED
        assert event.tenant_id is None


def test_webhook_event_reprocessado_nao_reprocessa_duas_vezes(client, workspace, monkeypatch):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    event = WebhookEvent.objects.get()
    calls = []

    def fake_process(webhook_event_id, *, tenant_id=None):
        calls.append(webhook_event_id)
        return event

    from apps.whatsapp import tasks as whatsapp_tasks

    monkeypatch.setattr(whatsapp_tasks, "process_webhook_event", fake_process)
    event.process_status = WebhookEvent.ProcessStatus.PROCESSED
    event.save(update_fields=["process_status"])
    result = whatsapp_tasks.process_meta_event.apply(
        kwargs={"webhook_event_id": event.pk, "tenant_id": workspace.tenant_id}
    ).get()
    assert result["status"] == WebhookEvent.ProcessStatus.PROCESSED
    assert calls == [event.pk]


def test_servico_nao_envia_mensagem_para_conversa_fechada(client, workspace):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()
        conversation.status = Conversation.Status.CLOSED
        conversation.save(update_fields=["status", "updated_at"])

    with pytest.raises(ValidationError) as excinfo:
        services.send_message(
            tenant=workspace.tenant,
            conversation=conversation,
            sender=workspace.owner,
            body="Conversa fechada",
        )
    assert "fechada" in " ".join(excinfo.value.messages).lower()


def test_mensagem_nao_pode_ser_enviada_para_outro_tenant(client, workspace, other_workspace):
    make_meta_channel(workspace)
    inbound_meta_via_webhook(client, workspace)
    with tenant_context(workspace.tenant):
        conversation = Conversation.objects.get()

    from apps.tenants.exceptions import TenantMismatch

    with pytest.raises(TenantMismatch):
        services.send_message(
            tenant=other_workspace.tenant,
            conversation=conversation,
            sender=other_workspace.owner,
            body="Tentativa",
        )


def test_account_sync_result_e_parsed_webhook_utilizaveis():
    result = AccountSyncResult(status="connected")
    parsed = ParsedWebhook()
    assert result.status == "connected"
    assert parsed.is_empty
    assert parsed.event_type == "unknown"
    assert EvolutionProvider().key == "evolution_api"
    assert MetaCloudProvider().key == "meta_cloud"


def test_request_json_envia_user_agent_proprio_e_nao_python_urllib(monkeypatch):
    """Regressao Cloudflare error1010: o UA por omissao do urllib (`Python-urllib`)
    e bloqueado pelo Browser Integrity Check/regras de bots; enviamos um UA proprio."""
    import urllib.request as urllib_request

    captured = {}

    class FakeResponse:
        status = 200

        def read(self):
            return b'{"ok": true}'

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout=None):
        captured["user_agent"] = request.get_header("User-agent")
        captured["apikey"] = request.get_header("Apikey")
        return FakeResponse()

    monkeypatch.setattr(urllib_request, "urlopen", fake_urlopen)

    response = http.request_json(
        "GET",
        "https://evolution.example/instance/fetchInstances",
        headers={"apikey": "segredo-do-canal"},
    )

    assert response.status_code == 200
    assert captured["user_agent"] == http.DEFAULT_USER_AGENT
    assert "Python-urllib" not in captured["user_agent"]
    assert captured["apikey"] == "segredo-do-canal"
