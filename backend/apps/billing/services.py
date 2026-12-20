"""Serviços de Subscriptions & Billing (Sprint 12)."""

from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch

from .models import Invoice, Payment, Plan, Subscription


def _assert_tenant(tenant, obj, label="O registo"):
    if obj is None or getattr(obj, "tenant_id", None) != tenant.pk:
        raise TenantMismatch(f"{label} nao pertence a esta organizacao.")


def _resolve_membership(tenant, actor, membership=None):
    if membership is not None:
        if membership.tenant_id != tenant.pk or (actor and membership.user_id != actor.pk):
            raise PermissionDenied("Permissao invalida.")
        return membership
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None
    return Membership.objects.unscoped().filter(organization__tenant_id=tenant.pk, user=actor, status=Membership.Status.ACTIVE).select_related("role", "organization", "tenant").first()


def _require(tenant, actor, membership, key):
    resolved = _resolve_membership(tenant, actor, membership)
    if not has_permission(actor, key, resolved):
        raise PermissionDenied("Nao tens permissao para esta accao.")
    return resolved


def _require_platform_admin(actor):
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_platform_admin", False):
        raise PermissionDenied("Apenas um superadministrador pode executar esta accao.")


def create_plan(*, actor, name, slug="", description="", price_monthly=Decimal("0.00"), price_annual=Decimal("0.00"), currency="AOA", trial_days=0, limits=None, features=None, is_active=True, is_public=True):
    _require_platform_admin(actor)
    name = str(name or "").strip()
    if not name:
        raise ValidationError("O nome do plano e obrigatorio.")
    slug = (slug or slugify(name)).strip()
    if not slug:
        raise ValidationError("O slug do plano e obrigatorio.")
    if Plan.objects.filter(slug=slug).exists():
        raise ValidationError("Ja existe um plano com este slug.")
    return Plan.objects.create(
        name=name, slug=slug, description=str(description or ""), price_monthly=Decimal(str(price_monthly)),
        price_annual=Decimal(str(price_annual)), currency=currency, trial_days=int(trial_days or 0),
        limits=limits or {}, features=features or {}, is_active=bool(is_active), is_public=bool(is_public),
    )


def get_current_subscription(*, tenant):
    with tenant_context(tenant):
        return (
            Subscription.objects.filter(tenant=tenant, status__in=[Subscription.Status.TRIALING, Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE])
            .select_related("plan", "organization")
            .order_by("-created_at")
            .first()
        )


def _period_end(start, cycle):
    if cycle == Subscription.BillingCycle.ANNUAL:
        return start + timedelta(days=365)
    return start + timedelta(days=30)


@transaction.atomic
def activate_subscription_manual(*, tenant, actor, plan: Plan, organization, billing_cycle=Subscription.BillingCycle.MONTHLY, start_at=None, end_at=None, notes=""):
    """Activacao manual sem gateway (superadmin). Define periodo inicio/fim."""
    _require_platform_admin(actor)
    if plan is None or not plan.is_active:
        raise ValidationError("Plano invalido ou inactivo.")
    if organization is None or organization.tenant_id != tenant.pk:
        raise TenantMismatch("A organizacao nao pertence a esta organizacao.")
    start = start_at or timezone.now()
    end = end_at or _period_end(start, billing_cycle)
    if end <= start:
        raise ValidationError("O fim do periodo deve ser posterior ao inicio.")
    with tenant_context(tenant):
        # encerra subscricao corrente
        Subscription.objects.filter(tenant=tenant, status__in=[Subscription.Status.TRIALING, Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE]).update(status=Subscription.Status.CANCELLED, cancelled_at=timezone.now(), cancelled_reason="Substituida por activacao manual.")
        sub = Subscription.objects.create(
            tenant=tenant,
            organization=organization,
            plan=plan,
            status=Subscription.Status.ACTIVE,
            activation_mode=Subscription.ActivationMode.MANUAL,
            billing_cycle=billing_cycle,
            current_period_start=start,
            current_period_end=end,
            activated_by=actor,
            notes=str(notes or ""),
        )
        return sub


@transaction.atomic
def start_trial(*, tenant, actor, plan: Plan, organization, membership=None):
    """Inicia teste gratuito para a organizacao."""
    if actor is not None and getattr(actor, "is_platform_admin", False):
        pass
    else:
        _require(tenant, actor, membership, "billing.manage")
    if plan is None or not plan.is_active:
        raise ValidationError("Plano invalido ou inactivo.")
    if plan.trial_days <= 0:
        raise ValidationError("Este plano nao tem periodo de teste.")
    if organization is None or organization.tenant_id != tenant.pk:
        raise TenantMismatch("A organizacao nao pertence a esta organizacao.")
    start = timezone.now()
    end = start + timedelta(days=plan.trial_days)
    with tenant_context(tenant):
        if Subscription.objects.filter(tenant=tenant, status__in=[Subscription.Status.TRIALING, Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE]).exists():
            raise ValidationError("Ja existe uma subscricao actual para esta organizacao.")
        return Subscription.objects.create(
            tenant=tenant, organization=organization, plan=plan, status=Subscription.Status.TRIALING,
            activation_mode=Subscription.ActivationMode.MANUAL, billing_cycle=Subscription.BillingCycle.MONTHLY,
            trial_ends_at=end, current_period_start=start, current_period_end=end,
            activated_by=actor if getattr(actor, "is_authenticated", False) else None,
            notes="Periodo de teste gratuito.",
        )


@transaction.atomic
def record_payment(*, tenant, actor, membership, subscription: Subscription, amount, currency="AOA", method=Payment.Method.MANUAL, reference="", notes="", status=Payment.Status.CONFIRMED, paid_at=None, invoice: Invoice = None):
    resolved = _require(tenant, actor, membership, "billing.manage")
    _assert_tenant(tenant, subscription, "A subscricao")
    if invoice is not None:
        _assert_tenant(tenant, invoice, "A factura")
        if invoice.subscription_id != subscription.pk:
            raise ValidationError("A factura nao pertence a subscricao.")
    amount = Decimal(str(amount))
    if amount <= 0:
        raise ValidationError("O valor do pagamento deve ser positivo.")
    with tenant_context(tenant, resolved):
        payment = Payment.objects.create(
            tenant=tenant, subscription=subscription, invoice=invoice, amount=amount, currency=currency,
            status=status, method=method, reference=str(reference or ""), notes=str(notes or ""),
            paid_at=paid_at or timezone.now(), recorded_by=actor,
        )
        if status == Payment.Status.CONFIRMED:
            # pagamento confirmado reativa/normaliza estado se estava em incumprimento
            if subscription.status == Subscription.Status.PAST_DUE:
                subscription.status = Subscription.Status.ACTIVE
                subscription.save(update_fields=["status", "updated_at"])
            if invoice and invoice.status != Invoice.Status.PAID:
                invoice.status = Invoice.Status.PAID
                invoice.paid_at = payment.paid_at
                invoice.save(update_fields=["status", "paid_at", "updated_at"])
        return payment


@transaction.atomic
def create_invoice(*, tenant, actor, membership, subscription: Subscription, amount=None, currency=None, period_start=None, period_end=None, due_at=None, notes="", status=Invoice.Status.ISSUED):
    resolved = _require(tenant, actor, membership, "billing.manage")
    _assert_tenant(tenant, subscription, "A subscricao")
    amount = Decimal(str(amount if amount is not None else subscription.plan.price_for_cycle(subscription.billing_cycle)))
    currency = currency or subscription.plan.currency
    period_start = period_start or subscription.current_period_start
    period_end = period_end or subscription.current_period_end
    with tenant_context(tenant, resolved):
        number = f"INV-{tenant.pk}-{timezone.now().strftime('%Y%m%d%H%M%S')}-{Invoice.objects.filter(tenant=tenant).count() + 1}"
        return Invoice.objects.create(
            tenant=tenant, subscription=subscription, number=number, period_start=period_start, period_end=period_end,
            amount=amount, currency=currency, status=status, due_at=due_at, notes=str(notes or ""),
        )


@transaction.atomic
def cancel_subscription(*, tenant, actor, membership, subscription: Subscription, reason="", immediate=True):
    if actor is not None and getattr(actor, "is_platform_admin", False):
        pass
    else:
        _require(tenant, actor, membership, "billing.manage")
    _assert_tenant(tenant, subscription, "A subscricao")
    with tenant_context(tenant):
        subscription = Subscription.objects.select_for_update().get(pk=subscription.pk)
        if subscription.status == Subscription.Status.CANCELLED:
            return subscription
        now = timezone.now()
        subscription.cancelled_reason = str(reason or "")
        subscription.cancelled_at = now
        if immediate:
            subscription.status = Subscription.Status.CANCELLED
            subscription.cancel_at = now
            subscription.current_period_end = min(subscription.current_period_end, now)
        else:
            subscription.cancel_at = subscription.current_period_end
        subscription.save(update_fields=["status", "cancelled_reason", "cancelled_at", "cancel_at", "current_period_end", "updated_at"])
        return subscription


@transaction.atomic
def mark_past_due(*, tenant, subscription: Subscription, actor=None):
    if actor is not None:
        _require_platform_admin(actor)
    _assert_tenant(tenant, subscription, "A subscricao")
    with tenant_context(tenant):
        subscription = Subscription.objects.select_for_update().get(pk=subscription.pk)
        if subscription.status in {Subscription.Status.ACTIVE, Subscription.Status.TRIALING}:
            subscription.status = Subscription.Status.PAST_DUE
            subscription.save(update_fields=["status", "updated_at"])
        return subscription


@transaction.atomic
def renew_subscription(*, tenant, actor, membership, subscription: Subscription):
    """Renova por mais um ciclo (manual)."""
    if actor is not None and getattr(actor, "is_platform_admin", False):
        pass
    else:
        _require(tenant, actor, membership, "billing.manage")
    _assert_tenant(tenant, subscription, "A subscricao")
    with tenant_context(tenant):
        subscription = Subscription.objects.select_for_update().get(pk=subscription.pk)
        if subscription.status == Subscription.Status.CANCELLED:
            raise ValidationError("Nao e possivel renovar uma subscricao cancelada.")
        start = subscription.current_period_end
        end = _period_end(start, subscription.billing_cycle)
        subscription.current_period_start = start
        subscription.current_period_end = end
        subscription.status = Subscription.Status.ACTIVE
        subscription.save(update_fields=["current_period_start", "current_period_end", "status", "updated_at"])
        create_invoice(tenant=tenant, actor=actor, membership=membership, subscription=subscription, period_start=start, period_end=end)
        return subscription


def subscription_allows_feature(*, tenant, feature: str) -> bool:
    """Controlo de funcionalidades: feature habilitada pelo plano da subscricao activa."""
    sub = get_current_subscription(tenant=tenant)
    if not sub:
        return False
    if sub.status not in {Subscription.Status.ACTIVE, Subscription.Status.TRIALING}:
        return False
    if sub.status == Subscription.Status.TRIALING and sub.trial_ends_at and sub.trial_ends_at < timezone.now():
        return False
    return bool((sub.plan.features or {}).get(feature, False))


def enforce_limit(*, tenant, limit_key: str, current_count: int):
    """Aplica limites do plano. Levanta ValidationError quando excedido."""
    sub = get_current_subscription(tenant=tenant)
    if not sub:
        raise ValidationError("Nao existe subscricao activa para esta organizacao.")
    if sub.status == Subscription.Status.SUSPENDED:
        raise ValidationError("A subscricao esta suspensa.")
    if sub.status == Subscription.Status.CANCELLED:
        raise ValidationError("A subscricao esta cancelada.")
    if sub.status == Subscription.Status.PAST_DUE:
        # bloqueia uso em incumprimento (controlar estado)
        raise ValidationError("A subscricao esta em incumprimento.")
    if sub.is_expired() and sub.status != Subscription.Status.TRIALING:
        raise ValidationError("A subscricao expirou.")
    limit = (sub.plan.limits or {}).get(limit_key)
    if limit is None:
        return True
    try:
        limit_int = int(limit)
    except (TypeError, ValueError):
        return True
    if limit_int >= 0 and current_count >= limit_int:
        raise ValidationError(f"Limite do plano atingido para {limit_key} ({limit_int}).")
    return True


def check_subscription_access(*, tenant) -> dict:
    """Resumo para controlar estado/funcionalidades."""
    sub = get_current_subscription(tenant=tenant)
    if not sub:
        return {"has_subscription": False, "active": False, "status": None, "plan": None, "features": {}, "limits": {}}
    now = timezone.now()
    active = sub.status in {Subscription.Status.ACTIVE, Subscription.Status.TRIALING} and not (sub.status == Subscription.Status.TRIALING and sub.trial_ends_at and sub.trial_ends_at < now)
    # expirada mas ainda marcada activa -> reporta como expirada
    if sub.status == Subscription.Status.ACTIVE and sub.is_expired(now):
        active = False
    return {
        "has_subscription": True,
        "active": active,
        "status": sub.status,
        "plan": {"id": sub.plan_id, "name": sub.plan.name, "slug": sub.plan.slug},
        "billing_cycle": sub.billing_cycle,
        "current_period_start": sub.current_period_start,
        "current_period_end": sub.current_period_end,
        "features": sub.plan.features or {},
        "limits": sub.plan.limits or {},
    }
