"""Sprint 10 - Marketing & Campaigns."""

import pytest
from rest_framework.authtoken.models import Token

from apps.crm import services as crm_services
from apps.marketing import services
from apps.marketing.models import CampaignEvent, CampaignRecipient, ContactConsent
from apps.tenants.context import tenant_context

pytestmark = pytest.mark.django_db


def api_auth(user, workspace):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_AUTHORIZATION": f"Token {token.key}", "HTTP_X_ORGANIZATION_ID": str(workspace.public_id)}


def make_contact(workspace, name, phone):
    with tenant_context(workspace.tenant):
        return crm_services.create_contact(tenant=workspace.tenant, first_name=name, phone=phone, source="manual")


def test_campaign_respects_opt_out_and_registers_results(workspace):
    c1 = make_contact(workspace, "Ana", "+244900001")
    c2 = make_contact(workspace, "Bruno", "+244900002")
    mlist = services.create_list(tenant=workspace.tenant, actor=workspace.owner, name="Clientes")
    services.add_list_member(tenant=workspace.tenant, actor=workspace.owner, marketing_list=mlist, contact=c1)
    services.add_list_member(tenant=workspace.tenant, actor=workspace.owner, marketing_list=mlist, contact=c2)
    services.set_consent(tenant=workspace.tenant, actor=workspace.owner, contact=c1, channel="whatsapp", status=ContactConsent.Status.OPTED_IN, source="manual")
    services.set_consent(tenant=workspace.tenant, actor=workspace.owner, contact=c2, channel="whatsapp", status=ContactConsent.Status.OPTED_OUT, source="manual")

    campaign = services.create_campaign(tenant=workspace.tenant, actor=workspace.owner, name="Promo", content="Ola", channel="whatsapp", marketing_list=mlist)
    result = services.send_campaign(tenant=workspace.tenant, campaign=campaign, actor=workspace.owner)

    assert result["sent"] == 1
    assert result["skipped_opted_out"] == 1
    metrics = services.campaign_metrics(tenant=workspace.tenant, campaign=campaign)
    assert metrics["total"] == 2
    assert metrics["sent"] == 1
    assert metrics["skipped_opted_out"] == 1
    with tenant_context(workspace.tenant):
        assert CampaignEvent.objects.filter(campaign=campaign).count() >= 3
        assert CampaignRecipient.objects.get(campaign=campaign, contact=c2).status == CampaignRecipient.Status.SKIPPED_OPTED_OUT


def test_contact_can_cancel_communications_via_api(workspace, client):
    contact = make_contact(workspace, "Ana", "+244900010")
    headers = api_auth(workspace.owner, workspace)
    resp = client.post("/api/v1/marketing/consents/", data={"contact": str(contact.public_id), "channel": "whatsapp", "status": "opted_out", "source": "api"}, content_type="application/json", **headers)
    assert resp.status_code == 201
    assert services.is_opted_out(tenant=workspace.tenant, contact=contact, channel="whatsapp") is True


def test_campaign_api_create_send_metrics(workspace, client):
    c1 = make_contact(workspace, "Ana", "+244900020")
    mlist = services.create_list(tenant=workspace.tenant, actor=workspace.owner, name="Lista")
    services.add_list_member(tenant=workspace.tenant, actor=workspace.owner, marketing_list=mlist, contact=c1)
    services.set_consent(tenant=workspace.tenant, actor=workspace.owner, contact=c1, channel="whatsapp", status=ContactConsent.Status.OPTED_IN, source="manual")
    headers = api_auth(workspace.owner, workspace)

    create = client.post("/api/v1/campaigns/", data={"name": "Campanha API", "content": "Oi", "channel": "whatsapp", "marketing_list": mlist.id}, content_type="application/json", **headers)
    assert create.status_code == 201
    public_id = create.json()["public_id"]

    send = client.post(f"/api/v1/campaigns/{public_id}/send/", data={}, content_type="application/json", **headers)
    assert send.status_code == 200
    assert send.json()["results"]["sent"] == 1

    metrics = client.get(f"/api/v1/campaigns/{public_id}/metrics/", **headers)
    assert metrics.status_code == 200
    assert metrics.json()["metrics"]["sent"] == 1


def test_campaign_without_explicit_opt_in_is_skipped(workspace):
    contact = make_contact(workspace, "Sem consentimento", "+244900030")
    marketing_list = services.create_list(tenant=workspace.tenant, actor=workspace.owner, name="Sem opt-in")
    services.add_list_member(tenant=workspace.tenant, actor=workspace.owner, marketing_list=marketing_list, contact=contact)
    campaign = services.create_campaign(tenant=workspace.tenant, actor=workspace.owner, name="Nao enviar", marketing_list=marketing_list)

    result = services.send_campaign(tenant=workspace.tenant, campaign=campaign, actor=workspace.owner)

    assert result["sent"] == 0
    assert result["skipped_no_consent"] == 1


def test_dynamic_segment_and_unsubscribe_link(workspace, client):
    contact = make_contact(workspace, "Ana", "+244900040")
    segment = services.create_segment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        name="Leads com telefone",
        filters={"status": "lead", "has_phone": True},
    )
    assert services.segment_contacts(tenant=workspace.tenant, segment=segment).filter(pk=contact.pk).exists()

    services.set_consent(
        tenant=workspace.tenant,
        actor=workspace.owner,
        contact=contact,
        status=ContactConsent.Status.OPTED_IN,
    )
    token = services.unsubscribe_token(tenant=workspace.tenant, contact=contact)
    response = client.post(f"/marketing/unsubscribe/{token}/", data={})

    assert response.status_code == 200
    assert b"Cancelamento registado" in response.content
    assert services.is_opted_out(tenant=workspace.tenant, contact=contact) is True


def test_whatsapp_stop_start_keywords_update_consent(workspace):
    contact = make_contact(workspace, "Ana", "+244900041")
    stopped = services.update_whatsapp_consent_from_keyword(
        tenant=workspace.tenant, contact=contact, body="  PÁRAR  "
    )
    assert stopped.status == ContactConsent.Status.OPTED_OUT
    started = services.update_whatsapp_consent_from_keyword(
        tenant=workspace.tenant, contact=contact, body="START"
    )
    assert started.status == ContactConsent.Status.OPTED_IN


def test_campaign_schedule_cancel_api(workspace, client):
    marketing_list = services.create_list(tenant=workspace.tenant, actor=workspace.owner, name="Agendamento")
    headers = api_auth(workspace.owner, workspace)
    create = client.post(
        "/api/v1/campaigns/",
        data={"name": "Agendada", "marketing_list": marketing_list.pk},
        content_type="application/json",
        **headers,
    )
    assert create.status_code == 201
    public_id = create.json()["public_id"]

    from datetime import timedelta

    from django.utils import timezone

    scheduled = client.post(
        f"/api/v1/campaigns/{public_id}/schedule/",
        data={"scheduled_at": (timezone.now() + timedelta(hours=2)).isoformat()},
        content_type="application/json",
        **headers,
    )
    assert scheduled.status_code == 200
    assert scheduled.json()["status"] == "scheduled"

    cancelled = client.post(
        f"/api/v1/campaigns/{public_id}/cancel/",
        data={"reason": "Teste"},
        content_type="application/json",
        **headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
