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


def test_new_organization_starts_starter_trial_when_catalog_seeded():
    platform = make_user("platform-auto-trial@x.ao", is_platform_admin=True)
    make_plan(platform, slug="starter", name="Starter", trial_days=14)
    from apps.organizations.services import create_organization

    owner = make_user("auto-trial-owner@x.ao")
    organization = create_organization(
        user=owner,
        legal_name="Organizacao Trial",
        email="trial@example.com",
    )
    subscription = services.get_current_subscription(tenant=organization.tenant)

    assert subscription is not None
    assert subscription.status == Subscription.Status.TRIALING
    assert subscription.plan.slug == "starter"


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
    payment = services.record_payment(
        tenant=workspace.tenant,
        actor=workspace.owner,
        membership=workspace.membership,
        subscription=sub,
        amount=Decimal("10000.00"),
        invoice=invoice,
        status=Payment.Status.PENDING,
    )
    payment = services.confirm_payment(tenant=workspace.tenant, actor=platform, payment=payment)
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


def test_contact_creation_enforces_plan_limit(workspace):
    from apps.crm import services as crm_services

    platform = make_user("platform-limit@x.ao", is_platform_admin=True)
    plan = make_plan(
        platform,
        slug="contact-limit",
        name="Contact Limit",
        limits={"contacts": 1},
        features={"ai": False},
    )
    services.activate_subscription_manual(
        tenant=workspace.tenant,
        actor=platform,
        plan=plan,
        organization=workspace.organization,
    )
    crm_services.create_contact(
        tenant=workspace.tenant,
        actor=workspace.owner,
        first_name="Um",
        phone="+244900710",
        source="manual",
    )
    with pytest.raises(ValidationError, match="Limite do plano"):
        crm_services.create_contact(
            tenant=workspace.tenant,
            actor=workspace.owner,
            first_name="Dois",
            phone="+244900711",
            source="manual",
        )


def test_subscription_lifecycle_past_due_suspend_cancel(workspace):
    platform = make_user("platform-lifecycle@x.ao", is_platform_admin=True)
    plan = make_plan(platform, slug="lifecycle", name="Lifecycle")
    now = timezone.now()
    sub = services.activate_subscription_manual(
        tenant=workspace.tenant,
        actor=platform,
        plan=plan,
        organization=workspace.organization,
        start_at=now - timedelta(days=40),
        end_at=now - timedelta(days=10),
    )

    first = services.process_subscription_lifecycle(tenant=workspace.tenant, now=now)
    sub.refresh_from_db()
    assert first["past_due"] == 1
    assert sub.status == Subscription.Status.PAST_DUE

    services.process_subscription_lifecycle(tenant=workspace.tenant, now=now + timedelta(days=8))
    sub.refresh_from_db()
    assert sub.status == Subscription.Status.SUSPENDED

    services.process_subscription_lifecycle(tenant=workspace.tenant, now=now + timedelta(days=31))
    sub.refresh_from_db()
    assert sub.status == Subscription.Status.CANCELLED


def test_trial_cancel_renew(workspace):
    platform = make_user("platform5@x.ao", is_platform_admin=True)
    plan = make_plan(platform, slug="trial", name="Trial", trial_days=7)
    # owner (billing.manage) inicia trial
    sub = services.start_trial(tenant=workspace.tenant, actor=workspace.owner, membership=workspace.membership, plan=plan, organization=workspace.organization)
    assert sub.status == Subscription.Status.TRIALING
    assert sub.trial_ends_at is not None

    # cancela
    sub = services.cancel_subscription(tenant=workspace.tenant, actor=workspace.owner, membership=workspace.membership, subscription=sub, reason="nao quer", immediate=False)
    assert sub.status == Subscription.Status.TRIALING
    assert sub.cancel_at is not None
    sub = services.cancel_subscription(tenant=workspace.tenant, actor=platform, membership=None, subscription=sub, reason="cancelamento administrativo", immediate=True)
    assert sub.status == Subscription.Status.CANCELLED

    # renovacao de cancelada falha
    with pytest.raises(ValidationError):
        services.renew_subscription(tenant=workspace.tenant, actor=platform, membership=None, subscription=sub)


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
    invoice = services.create_invoice(
        tenant=workspace.tenant,
        actor=platform,
        membership=None,
        subscription=sub,
    )

    current = client.get('/api/v1/billing/subscription/', **headers_owner)
    assert current.status_code == 200
    assert current.json()['status'] == 'active'

    pay = client.post(
        '/api/v1/billing/payments/',
        data={
            'subscription': str(sub.public_id),
            'invoice': str(invoice.public_id),
            'amount': str(invoice.amount),
            'currency': invoice.currency,
            'method': 'manual',
            'reference': 'TRF-TESTE',
        },
        content_type='application/json',
        **headers_owner,
    )
    assert pay.status_code == 201
    assert pay.json()['status'] == 'pending'

    token_platform, _ = Token.objects.get_or_create(user=platform)
    confirm = client.post(
        f"/api/v1/platform/billing/payments/{pay.json()['public_id']}/confirm/",
        data={},
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Token {token_platform.key}",
    )
    assert confirm.status_code == 200
    assert confirm.json()["status"] == "confirmed"
