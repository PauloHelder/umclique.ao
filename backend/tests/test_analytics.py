"""Sprint 11 - Analytics & Reporting."""


import pytest
from rest_framework.authtoken.models import Token

from apps.crm import services as crm_services
from apps.tenants.context import tenant_context

pytestmark = pytest.mark.django_db


def api_auth(user, workspace):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_AUTHORIZATION": f"Token {token.key}", "HTTP_X_ORGANIZATION_ID": str(workspace.public_id)}


def test_overview_returns_real_tenant_data(workspace, other_workspace, client):
    with tenant_context(workspace.tenant):
        crm_services.create_contact(tenant=workspace.tenant, first_name="Ana", phone="+244900100")
        crm_services.create_contact(tenant=workspace.tenant, first_name="Bia", phone="+244900101")
    with tenant_context(other_workspace.tenant):
        crm_services.create_contact(tenant=other_workspace.tenant, first_name="Outro", phone="+244900200")

    headers = api_auth(workspace.owner, workspace)
    resp = client.get('/api/v1/analytics/overview/', **headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data['contacts_total'] == 2


def test_commercial_report_filters_and_conversion(workspace, client):
    from apps.crm.models import Lead
    with tenant_context(workspace.tenant):
        c = crm_services.create_contact(tenant=workspace.tenant, first_name="Ana", phone="+244900300")
        Lead.objects.create(tenant=workspace.tenant, contact=c, title="L1", status=Lead.Status.CONVERTED)
        Lead.objects.create(tenant=workspace.tenant, contact=c, title="L2", status=Lead.Status.LOST)
        Lead.objects.create(tenant=workspace.tenant, contact=c, title="L3", status=Lead.Status.NEW)

    headers = api_auth(workspace.owner, workspace)
    resp = client.get('/api/v1/analytics/commercial/', **headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data['leads_created'] == 3
    assert data['leads_converted'] == 1
    assert data['leads_lost'] == 1
    assert data['conversion_rate'] == round((1/3)*100, 2)


def test_analytics_requires_permission(workspace, client):
    # sem membership na organizacao => sem acesso
    from tests.factories import make_user
    outsider = make_user('outsider-analytics@x.ao')
    headers = api_auth(outsider, workspace)
    resp = client.get('/api/v1/analytics/overview/', **headers)
    assert resp.status_code in (403, 404)


def test_analytics_validates_period_and_exports_csv(workspace, client):
    headers = api_auth(workspace.owner, workspace)
    invalid = client.get('/api/v1/analytics/overview/?from=not-a-date', **headers)
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "validation_error"

    exported = client.get("/api/v1/analytics/export/?report=overview", **headers)
    assert exported.status_code == 200
    assert exported["Content-Type"].startswith("text/csv")
    assert "indicador" in exported.content.decode("utf-8-sig")


def test_agent_dashboard_is_limited_to_assigned_contacts(workspace, client):
    from tests.factories import add_user_to

    with tenant_context(workspace.tenant):
        crm_services.create_contact(
            tenant=workspace.tenant,
            first_name="Owner contact",
            phone="+244900301",
            owner=workspace.owner,
        )
    agent = add_user_to(workspace, "analytics-agent@example.com", "agent")
    headers = api_auth(agent.user, workspace)

    response = client.get("/api/v1/analytics/overview/", **headers)

    assert response.status_code == 200
    assert response.json()["contacts_total"] == 0
