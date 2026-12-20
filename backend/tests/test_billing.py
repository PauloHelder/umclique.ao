"""Sprint 12 - Subscriptions & Billing."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.billing import services
from apps.billing.models import Payment, Subscription
from tests.factories import make_user

pytestmark = pytest.mark.django_db


def api_auth(user, workspace):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_AUTHORIZATION": f"Token {token.key}", "HTTP_X_ORGANIZATION_ID": str(workspace.public_id)}


def make_plan(actor, **kwargs):
    defaults = {"name": "Pro", "slug": "pro", "price_monthly": Decimal("10000.00"), "price_annual": Decimal("100000.00"), "currency": "AOA", "trial_days": 14, "limits": {"max_users": 2}, "features": {"whatsapp": True, "ai": False}}
    defaults.update(kwargs)
    return services.create_plan(actor=actor, **defaults)


def test_create_plan_and_manual_activation_with_period(workspace):
    platform = make_user("platform-admin@x.ao", is_platform_admin=True)
    plan = make_plan(platform)
    start = timezone.now()
    end = start + timedelta(days=30)

    sub = services.activate_subscription_manual(
        tenant=workspace.tenant, actor=platform, plan=plan, organization=workspace.organization,
        billing_cycle=Subscription.BillingCycle.MONTHLY, start_at=start, end_at=end, notes="activacao manual"
    )

    assert sub.status == Subscription.Status.ACTIVE
    assert sub.activation_mode == Subscription.ActivationMode.MANUAL
    assert sub.current_period_start == start
    assert sub.current_period_end == end
    assert sub.plan_id == plan.id
    assert sub.organization_id == workspace.organization.id


def test_manual_activation_requires_platform_admin(workspace):
    plan = make_plan(make_user("platform2@x.ao", is_platform_admin=True))
    with pytest.raises(PermissionDenied):
        services.activate_subscription_manual(tenant=workspace.tenant, actor=workspace.owner, plan=plan, organization=workspace.organization)


def test_register_payment_and_control_subscription_state(workspace):
    platform = make_user("platform3@x.ao", is_platform_admin=True)
    plan = make_plan(platform, slug="pro2", name="Pro2")
    sub = services.activate_subscription_manual(tenant=workspace.tenant, actor=platform, plan=plan, organization=workspace.organization)
    # marca incumprimento
    sub = services.mark_past_due(tenant=workspace.tenant, subscription=sub, actor=platform)
    assert sub.status == Subscription.Status.PAST_DUE

    invoice = services.create_invoice(tenant=workspace.tenant, actor=platform, membership=None, subscription=sub)
    payment = services.record_payment(tenant=workspace.tenant, actor=workspace.owner, membership=workspace.membership, subscription=sub, amount=Decimal("10000.00"), invoice=invoice)
    sub.refresh_from_db()
    invoice.refresh_from_db()

    assert payment.status == Payment.Status.CONFIRMED
    assert sub.status == Subscription.Status.ACTIVE
    assert invoice.status == "paid"


def test_apply_limits_and_feature_control(workspace):
    platform = make_user("platform4@x.ao", is_platform_admin=True)
    plan = make_plan(platform, slug="limit", name="Limit", limits={"max_users": 2}, features={"whatsapp": True, "ai": False})
    services.activate_subscription_manual(tenant=workspace.tenant, actor=platform, plan=plan, organization=workspace.organization)

    assert services.subscription_allows_feature(tenant=workspace.tenant, feature="whatsapp") is True
    assert services.subscription_allows_feature(tenant=workspace.tenant, feature="ai") is False
    assert services.enforce_limit(tenant=workspace.tenant, limit_key="max_users", current_count=1) is True
    with pytest.raises(ValidationError):
        services.enforce_limit(tenant=workspace.tenant, limit_key="max_users", current_count=2)

    # incumprimento bloqueia
    sub = services.get_current_subscription(tenant=workspace.tenant)
    services.mark_past_due(tenant=workspace.tenant, subscription=sub, actor=platform)
    with pytest.raises(ValidationError):
        services.enforce_limit(tenant=workspace.tenant, limit_key="max_users", current_count=0)


def test_trial_cancel_renew(workspace):
    platform = make_user("platform5@x.ao", is_platform_admin=True)
    plan = make_plan(platform, slug="trial", name="Trial", trial_days=7)
    # owner (billing.manage) inicia trial
    sub = services.start_trial(tenant=workspace.tenant, actor=workspace.owner, membership=workspace.membership, plan=plan, organization=workspace.organization)
    assert sub.status == Subscription.Status.TRIALING
    assert sub.trial_ends_at is not None

    # cancela
    sub = services.cancel_subscription(tenant=workspace.tenant, actor=workspace.owner, membership=workspace.membership, subscription=sub, reason="nao quer", immediate=True)
    assert sub.status == Subscription.Status.CANCELLED

    # renovacao de cancelada falha
    with pytest.raises(ValidationError):
        services.renew_subscription(tenant=workspace.tenant, actor=workspace.owner, membership=workspace.membership, subscription=sub)


def test_billing_api_plan_activate_payment(workspace, client):
    platform = make_user("platform6@x.ao", is_platform_admin=True)
    plan = make_plan(platform, slug="api-plan", name="API Plan")

    # plano visivel na API
    headers_owner = api_auth(workspace.owner, workspace)
    resp = client.get('/api/v1/billing/plans/', **headers_owner)
    assert resp.status_code == 200
    assert resp.json()['count'] >= 1

    # activacao manual e feita por servico (superadmin); API tenant-scoped testada com owner.
    sub = services.activate_subscription_manual(tenant=workspace.tenant, actor=platform, plan=plan, organization=workspace.organization)

    current = client.get('/api/v1/billing/subscription/', **headers_owner)
    assert current.status_code == 200
    assert current.json()['status'] == 'active'

    pay = client.post('/api/v1/billing/payments/', data={'subscription': str(sub.public_id), 'amount': '10000.00', 'currency': 'AOA', 'method': 'manual'}, content_type='application/json', **headers_owner)
    assert pay.status_code == 201
    assert pay.json()['status'] == 'confirmed'
