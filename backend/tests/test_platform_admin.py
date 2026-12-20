"""Sprint 13 - Superadmin & Platform Management."""

import pytest
from django.core.exceptions import PermissionDenied
from rest_framework.authtoken.models import Token

from apps.billing import services as billing_services
from apps.platform_admin import services
from apps.platform_admin.models import AuditLog
from tests.factories import make_user

pytestmark = pytest.mark.django_db


def platform_headers(user):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_AUTHORIZATION": f"Token {token.key}"}


def test_platform_admin_controls_organizations_and_audits(workspace):
    admin = make_user("superadmin@x.ao", is_platform_admin=True)
    org = workspace.organization

    updated = services.update_organization_status(actor=admin, organization=org, status="suspended", reason="teste")
    assert updated.status == "suspended"
    updated.tenant.refresh_from_db()
    assert updated.tenant.status == "suspended"

    logs = AuditLog.objects.filter(action="organization.status_changed", target_id=str(org.public_id))
    assert logs.count() == 1
    assert logs.first().actor_id == admin.id
    assert logs.first().metadata["to"] == "suspended"


def test_non_platform_admin_blocked(workspace):
    with pytest.raises(PermissionDenied):
        services.global_metrics(actor=workspace.owner)


def test_plan_limits_and_states_updatable_and_audited():
    admin = make_user("superadmin2@x.ao", is_platform_admin=True)
    plan = billing_services.create_plan(actor=admin, name="Base", slug="base", limits={"max_users": 1}, features={"whatsapp": False})

    updated = services.update_plan(actor=admin, plan=plan, is_active=False, limits={"max_users": 10}, features={"whatsapp": True})
    assert updated.is_active is False
    assert updated.limits["max_users"] == 10
    assert updated.features["whatsapp"] is True
    assert AuditLog.objects.filter(action="plan.updated", target_id=str(plan.public_id)).exists()


def test_platform_api_metrics_and_audit_logs(workspace, client):
    admin = make_user("superadmin3@x.ao", is_platform_admin=True)
    # gera um log
    services.update_organization_status(actor=admin, organization=workspace.organization, status="active")

    headers = platform_headers(admin)
    metrics = client.get('/api/v1/platform/metrics/', **headers)
    assert metrics.status_code == 200
    assert metrics.json()['organizations_total'] >= 1

    logs = client.get('/api/v1/platform/audit-logs/', **headers)
    assert logs.status_code == 200
    assert logs.json()['count'] >= 1

    # utilizador normal nao acede
    token, _ = Token.objects.get_or_create(user=workspace.owner)
    forbidden = client.get('/api/v1/platform/metrics/', HTTP_AUTHORIZATION=f'Token {token.key}')
    assert forbidden.status_code == 403
