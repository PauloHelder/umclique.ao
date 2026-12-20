"""Sprint 10 - Marketing & Campaigns."""

import pytest
from rest_framework.authtoken.models import Token

from apps.crm import services as crm_services
from apps.marketing import services
from apps.marketing.models import Campaign, CampaignEvent, CampaignRecipient, ContactConsent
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
    headers = api_auth(workspace.owner, workspace)

    create = client.post("/api/v1/campaigns/", data={"name": "Campanha API", "content": "Oi", "channel": "whatsapp", "marketing_list": mlist.id}, content_type="application/json", **headers)
    assert create.status_code == 201
    public_id = create.json()["public_id"]

    send = client.post(f"/api/v1/campaigns/{public_id}/send/", data={}, content_type="application/json", **headers)
    assert send.status_code == 200
    assert send.json()["sent"] == 1

    metrics = client.get(f"/api/v1/campaigns/{public_id}/metrics/", **headers)
    assert metrics.status_code == 200
    assert metrics.json()["sent"] == 1
