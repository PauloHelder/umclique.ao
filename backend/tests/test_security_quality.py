"""Sprint 15 - Security, Performance & Quality (auditorias basicas automatizadas)."""

import pytest
from rest_framework.authtoken.models import Token

from apps.billing import services as billing_services
from apps.marketing import services as marketing_services
from apps.tenants.context import tenant_context
from tests.factories import add_user_to, make_user

pytestmark = pytest.mark.django_db


def auth(user, workspace):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_AUTHORIZATION": f"Token {token.key}", "HTTP_X_ORGANIZATION_ID": str(workspace.public_id)}


def test_cross_tenant_billing_api_is_isolated(workspace, other_workspace, client):
    platform = make_user('sec-platform@x.ao', is_platform_admin=True)
    plan = billing_services.create_plan(actor=platform, name='Iso', slug='iso')
    billing_services.activate_subscription_manual(tenant=workspace.tenant, actor=platform, plan=plan, organization=workspace.organization)

    # owner do outro tenant nao deve ver subscricao do tenant A
    headers_b = auth(other_workspace.owner, other_workspace)
    resp = client.get('/api/v1/billing/subscription/', **headers_b)
    assert resp.status_code == 200
    data = resp.json()
    assert data['has_subscription'] is False


def test_cross_tenant_analytics_is_isolated(workspace, other_workspace, client):
    from apps.crm import services as crm_services
    with tenant_context(workspace.tenant):
        crm_services.create_contact(tenant=workspace.tenant, first_name='A', phone='+244900991')
    with tenant_context(other_workspace.tenant):
        crm_services.create_contact(tenant=other_workspace.tenant, first_name='B', phone='+244900992')

    headers_a = auth(workspace.owner, workspace)
    headers_b = auth(other_workspace.owner, other_workspace)
    a = client.get('/api/v1/analytics/overview/', **headers_a).json()
    b = client.get('/api/v1/analytics/overview/', **headers_b).json()
    assert a['contacts_total'] == 1
    assert b['contacts_total'] == 1


def test_platform_endpoints_require_superadmin(workspace, client):
    headers = auth(workspace.owner, workspace)
    for url in ['/api/v1/platform/metrics/', '/api/v1/platform/organizations/', '/api/v1/platform/audit-logs/', '/api/v1/platform/usage/']:
        resp = client.get(url, **headers)
        assert resp.status_code == 403


def test_role_without_billing_manage_cannot_record_payment(workspace, client):
    analyst = add_user_to(workspace, 'sec-analyst@x.ao', 'analyst')
    platform = make_user('sec-platform2@x.ao', is_platform_admin=True)
    plan = billing_services.create_plan(actor=platform, name='Iso2', slug='iso2')
    sub = billing_services.activate_subscription_manual(tenant=workspace.tenant, actor=platform, plan=plan, organization=workspace.organization)

    headers = auth(analyst.user, workspace)
    resp = client.post('/api/v1/billing/payments/', data={'subscription': str(sub.public_id), 'amount': '1000.00'}, content_type='application/json', **headers)
    assert resp.status_code == 403


def test_campaign_metrics_isolated_by_tenant(workspace, other_workspace, client):
    from apps.crm import services as crm_services
    with tenant_context(workspace.tenant):
        c = crm_services.create_contact(tenant=workspace.tenant, first_name='A', phone='+244910001')
    mlist = marketing_services.create_list(tenant=workspace.tenant, actor=workspace.owner, name='L')
    marketing_services.add_list_member(tenant=workspace.tenant, actor=workspace.owner, marketing_list=mlist, contact=c)
    campaign = marketing_services.create_campaign(tenant=workspace.tenant, actor=workspace.owner, name='C', content='x', marketing_list=mlist)
    marketing_services.send_campaign(tenant=workspace.tenant, campaign=campaign, actor=workspace.owner)

    headers_b = auth(other_workspace.owner, other_workspace)
    resp = client.get(f'/api/v1/campaigns/{campaign.public_id}/metrics/', **headers_b)
    # outro tenant nao deve aceder (404 por filtro de tenant)
    assert resp.status_code == 404
