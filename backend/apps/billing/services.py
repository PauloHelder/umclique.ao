"""Serviços de Subscriptions & Billing (Sprint 12)."""

import logging
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch

from .models import BillingEvent, Invoice, Payment, Plan, Subscription

logger = logging.getLogger(__name__)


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


def _billing_event(*, tenant, action, actor=None, subscription=None, invoice=None, payment=None, metadata=None):
    return BillingEvent.objects.create(
        tenant=tenant,
        action=action,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        subscription=subscription,
        invoice=invoice,
        payment=payment,
        metadata=metadata or {},
    )


def _platform_audit(*, actor, action, target_type, target_id, tenant=None, organization=None, metadata=None):
    from apps.platform_admin.services import log_action

    return log_action(
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=target_id,
        tenant=tenant,
        organization=organization,
        metadata=metadata or {},
    )


@transaction.atomic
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
    try:
        monthly = Decimal(str(price_monthly))
        annual = Decimal(str(price_annual))
        trial = int(trial_days or 0)
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise ValidationError("Preco ou duracao de trial invalido.") from exc
    if monthly < 0 or annual < 0 or trial < 0:
        raise ValidationError("Precos e duracao de trial nao podem ser negativos.")
    if not isinstance(limits or {}, dict) or not isinstance(features or {}, dict):
        raise ValidationError("Limites e funcionalidades devem ser objectos JSON.")
    currency = str(currency or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValidationError("A moeda deve ser um codigo ISO de tres letras.")
    plan = Plan.objects.create(
        name=name,
        slug=slug,
        description=str(description or ""),
        price_monthly=monthly,
        price_annual=annual,
        currency=currency,
        trial_days=trial,
        limits=limits or {},
        features=features or {},
        is_active=bool(is_active),
        is_public=bool(is_public),
    )
    _platform_audit(
        actor=actor,
        action="plan.created",
        target_type="plan",
        target_id=str(plan.public_id),
        metadata={"name": plan.name, "slug": plan.slug},
    )
    return plan


def get_current_subscription(*, tenant):
    with tenant_context(tenant):
        return (
            Subscription.objects.filter(
                tenant=tenant,
                status__in=[
                    Subscription.Status.TRIALING,
                    Subscription.Status.ACTIVE,
                    Subscription.Status.PAST_DUE,
                    Subscription.Status.SUSPENDED,
                ],
            )
            .select_related("plan", "organization")
            .order_by("-created_at")
            .first()
        )


def get_latest_subscription(*, tenant):
    with tenant_context(tenant):
        return (
            Subscription.objects.filter(tenant=tenant)
            .select_related("plan", "organization")
            .order_by("-created_at", "-id")
            .first()
        )


def _period_end(start, cycle):
    if cycle == Subscription.BillingCycle.ANNUAL:
        return start + timedelta(days=365)
    return start + timedelta(days=30)


def _issue_invoice(*, tenant, subscription, amount=None, currency=None, period_start=None, period_end=None, due_at=None, notes="", status=Invoice.Status.ISSUED, actor=None):
    amount = Decimal(str(amount if amount is not None else subscription.plan.price_for_cycle(subscription.billing_cycle)))
    currency = currency or subscription.plan.currency
    period_start = period_start or subscription.current_period_start
    period_end = period_end or subscription.current_period_end
    if amount <= 0:
        raise ValidationError("O valor da factura deve ser positivo.")
    if period_end <= period_start:
        raise ValidationError("O fim do periodo da factura deve ser posterior ao inicio.")
    if status not in Invoice.Status.values:
        raise ValidationError("Estado de factura invalido.")
    with tenant_context(tenant):
        number = f"INV-{subscription.organization_id}-{timezone.now().strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"
        invoice = Invoice.objects.create(
            tenant=tenant,
            subscription=subscription,
            number=number,
            period_start=period_start,
            period_end=period_end,
            amount=amount,
            currency=currency,
            status=status,
            due_at=due_at,
            notes=str(notes or ""),
        )
        _billing_event(
            tenant=tenant,
            action="invoice.created",
            actor=actor,
            subscription=subscription,
            invoice=invoice,
            metadata={"amount": str(amount), "currency": currency, "number": number},
        )
        return invoice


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
        # Encerra subscricoes activas anteriores antes de criar a nova.
        current = Subscription.objects.select_for_update().filter(
            tenant=tenant,
            status__in=[
                Subscription.Status.TRIALING,
                Subscription.Status.ACTIVE,
                Subscription.Status.PAST_DUE,
                Subscription.Status.SUSPENDED,
            ],
        )
        for previous in current:
            previous.status = Subscription.Status.CANCELLED
            previous.cancelled_at = timezone.now()
            previous.cancelled_reason = "Substituida por activacao manual."
            previous.save(update_fields=["status", "cancelled_at", "cancelled_reason", "updated_at"])
            _billing_event(
                tenant=tenant,
                action="subscription.replaced",
                actor=actor,
                subscription=previous,
                metadata={"new_plan_id": plan.pk},
            )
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
        _billing_event(
            tenant=tenant,
            action="subscription.manual_activated",
            actor=actor,
            subscription=sub,
            metadata={"plan_id": plan.pk, "billing_cycle": billing_cycle},
        )
        _platform_audit(
            actor=actor,
            action="billing.subscription.manual_activate",
            target_type="subscription",
            target_id=str(sub.public_id),
            tenant=tenant,
            organization=organization,
            metadata={
                "plan_id": plan.pk,
                "current_period_start": start.isoformat(),
                "current_period_end": end.isoformat(),
                "billing_cycle": billing_cycle,
            },
        )
        return sub


@transaction.atomic
def start_trial(*, tenant, actor, plan: Plan, organization, membership=None):
    """Inicia teste gratuito para a organizacao."""
    resolved = _require(tenant, actor, membership, "billing.manage")
    if plan is None or not plan.is_active:
        raise ValidationError("Plano invalido ou inactivo.")
    if plan.trial_days <= 0:
        raise ValidationError("Este plano nao tem periodo de teste.")
    if organization is None or organization.tenant_id != tenant.pk:
        raise TenantMismatch("A organizacao nao pertence a esta organizacao.")
    start = timezone.now()
    end = start + timedelta(days=plan.trial_days)
    with tenant_context(tenant, resolved):
        if Subscription.objects.filter(tenant=tenant, organization=organization).exists():
            raise ValidationError("O periodo de teste gratuito ja foi utilizado.")
        if Subscription.objects.filter(
            tenant=tenant,
            status__in=[
                Subscription.Status.TRIALING,
                Subscription.Status.ACTIVE,
                Subscription.Status.PAST_DUE,
                Subscription.Status.SUSPENDED,
            ],
        ).exists():
            raise ValidationError("Ja existe uma subscricao actual para esta organizacao.")
        subscription = Subscription.objects.create(
            tenant=tenant, organization=organization, plan=plan, status=Subscription.Status.TRIALING,
            activation_mode=Subscription.ActivationMode.MANUAL, billing_cycle=Subscription.BillingCycle.MONTHLY,
            trial_ends_at=end, current_period_start=start, current_period_end=end,
            activated_by=actor if getattr(actor, "is_authenticated", False) else None,
            notes="Periodo de teste gratuito.",
        )
        _billing_event(
            tenant=tenant,
            action="subscription.trial_started",
            actor=actor,
            subscription=subscription,
            metadata={"trial_ends_at": end.isoformat()},
        )
        return subscription


@transaction.atomic
def record_payment(*, tenant, actor, membership, subscription: Subscription, amount, currency="AOA", method=Payment.Method.MANUAL, reference="", notes="", status=Payment.Status.PENDING, paid_at=None, invoice: Invoice = None):
    if status not in Payment.Status.values:
        raise ValidationError("Estado de pagamento invalido.")
    if status in {Payment.Status.CONFIRMED, Payment.Status.REFUNDED}:
        _require_platform_admin(actor)
        resolved = None
    else:
        resolved = _require(tenant, actor, membership, "billing.manage")
    _assert_tenant(tenant, subscription, "A subscricao")
    if invoice is not None:
        _assert_tenant(tenant, invoice, "A factura")
        if invoice.subscription_id != subscription.pk:
            raise ValidationError("A factura nao pertence a subscricao.")
    amount = Decimal(str(amount))
    if amount <= 0:
        raise ValidationError("O valor do pagamento deve ser positivo.")
    if status == Payment.Status.CONFIRMED:
        if invoice is None:
            raise ValidationError("A confirmacao manual exige uma factura associada.")
        if amount != invoice.amount or currency != invoice.currency:
            raise ValidationError("O montante/moeda do pagamento nao coincide com a factura.")
        if invoice.status == Invoice.Status.PAID:
            raise ValidationError("A factura ja esta paga.")
    with tenant_context(tenant, resolved):
        payment = Payment.objects.create(
            tenant=tenant, subscription=subscription, invoice=invoice, amount=amount, currency=currency,
            status=status, method=method, reference=str(reference or ""), notes=str(notes or ""),
            paid_at=paid_at or (timezone.now() if status == Payment.Status.CONFIRMED else None),
            recorded_by=actor,
            confirmed_by=actor if status == Payment.Status.CONFIRMED else None,
        )
        _billing_event(
            tenant=tenant,
            action="payment.recorded" if status != Payment.Status.CONFIRMED else "payment.confirmed",
            actor=actor,
            subscription=subscription,
            invoice=invoice,
            payment=payment,
            metadata={"amount": str(amount), "currency": currency, "status": status},
        )
        if status == Payment.Status.CONFIRMED:
            # Pagamento de factura renova o periodo e reativa uma subscricao em atraso.
            if invoice:
                subscription.current_period_start = invoice.period_start
                subscription.current_period_end = invoice.period_end
                subscription.status = Subscription.Status.ACTIVE
                subscription.past_due_at = None
                subscription.suspended_at = None
                subscription.cancel_at = None
                subscription.save(
                    update_fields=[
                        "current_period_start",
                        "current_period_end",
                        "status",
                        "past_due_at",
                        "suspended_at",
                        "cancel_at",
                        "updated_at",
                    ]
                )
            elif subscription.status == Subscription.Status.PAST_DUE:
                subscription.status = Subscription.Status.ACTIVE
                subscription.past_due_at = None
                subscription.suspended_at = None
                subscription.save(update_fields=["status", "updated_at"])
            if invoice and invoice.status != Invoice.Status.PAID:
                invoice.status = Invoice.Status.PAID
                invoice.paid_at = payment.paid_at
                invoice.save(update_fields=["status", "paid_at", "updated_at"])
        if status == Payment.Status.CONFIRMED:
            _platform_audit(
                actor=actor,
                action="billing.payment.confirm",
                target_type="payment",
                target_id=str(payment.public_id),
                tenant=tenant,
                organization=subscription.organization,
                metadata={"amount": str(payment.amount), "currency": payment.currency, "invoice_id": invoice.pk if invoice else None},
            )
        return payment


@transaction.atomic
def confirm_payment(*, tenant, actor, payment: Payment):
    _require_platform_admin(actor)
    _assert_tenant(tenant, payment, "O pagamento")
    with tenant_context(tenant):
        payment = (
            Payment.objects.select_for_update()
            .select_related("subscription")
            .get(pk=payment.pk)
        )
        if payment.status == Payment.Status.CONFIRMED:
            return payment
        if payment.status != Payment.Status.PENDING:
            raise ValidationError("Apenas pagamentos pendentes podem ser confirmados.")
        if payment.invoice is None:
            raise ValidationError("O pagamento nao tem factura associada.")
        if payment.amount != payment.invoice.amount or payment.currency != payment.invoice.currency:
            raise ValidationError("O montante/moeda nao coincide com a factura.")
        if payment.invoice.status == Invoice.Status.PAID:
            raise ValidationError("A factura ja esta paga.")

        now = timezone.now()
        payment.status = Payment.Status.CONFIRMED
        payment.paid_at = now
        payment.confirmed_by = actor
        payment.save(update_fields=["status", "paid_at", "confirmed_by", "updated_at"])
        invoice = payment.invoice
        invoice.status = Invoice.Status.PAID
        invoice.paid_at = now
        invoice.save(update_fields=["status", "paid_at", "updated_at"])
        subscription = payment.subscription
        subscription.status = Subscription.Status.ACTIVE
        subscription.current_period_start = invoice.period_start
        subscription.current_period_end = invoice.period_end
        subscription.past_due_at = None
        subscription.suspended_at = None
        subscription.cancel_at = None
        subscription.save(
            update_fields=[
                "status",
                "current_period_start",
                "current_period_end",
                "past_due_at",
                "suspended_at",
                "cancel_at",
                "updated_at",
            ]
        )
        _billing_event(
            tenant=tenant,
            action="payment.confirmed",
            actor=actor,
            subscription=subscription,
            invoice=invoice,
            payment=payment,
            metadata={"amount": str(payment.amount), "currency": payment.currency},
        )
        _platform_audit(
            actor=actor,
            action="billing.payment.confirm",
            target_type="payment",
            target_id=str(payment.public_id),
            tenant=tenant,
            organization=subscription.organization,
            metadata={"invoice": invoice.number, "amount": str(payment.amount)},
        )
        return payment


@transaction.atomic
def create_invoice(*, tenant, actor, membership, subscription: Subscription, amount=None, currency=None, period_start=None, period_end=None, due_at=None, notes="", status=Invoice.Status.ISSUED):
    if actor is None:
        raise PermissionDenied("A factura tem de ser criada por um utilizador autorizado.")
    resolved = _require(tenant, actor, membership, "billing.manage")
    _assert_tenant(tenant, subscription, "A subscricao")
    with tenant_context(tenant, resolved):
        return _issue_invoice(
            tenant=tenant,
            subscription=subscription,
            amount=amount,
            currency=currency,
            period_start=period_start,
            period_end=period_end,
            due_at=due_at,
            notes=notes,
            status=status,
            actor=actor,
        )


@transaction.atomic
def cancel_subscription(*, tenant, actor, membership, subscription: Subscription, reason="", immediate=False):
    if immediate:
        _require_platform_admin(actor)
    else:
        _require(tenant, actor, membership, "billing.manage")
    _assert_tenant(tenant, subscription, "A subscricao")
    with tenant_context(tenant):
        subscription = Subscription.objects.select_for_update().get(pk=subscription.pk)
        if subscription.status == Subscription.Status.CANCELLED:
            return subscription
        now = timezone.now()
        subscription.cancelled_reason = str(reason or "")
        if immediate:
            subscription.status = Subscription.Status.CANCELLED
            subscription.cancelled_at = now
            subscription.cancel_at = now
            subscription.current_period_end = min(subscription.current_period_end, now)
        else:
            subscription.cancelled_at = None
            subscription.cancel_at = subscription.current_period_end
        subscription.save(update_fields=["status", "cancelled_reason", "cancelled_at", "cancel_at", "current_period_end", "updated_at"])
        _billing_event(
            tenant=tenant,
            action="subscription.cancelled" if immediate else "subscription.cancellation_scheduled",
            actor=actor,
            subscription=subscription,
            metadata={"reason": subscription.cancelled_reason, "immediate": immediate},
        )
        return subscription


@transaction.atomic
def reactivate_subscription(*, tenant, actor, membership, subscription: Subscription):
    _require(tenant, actor, membership, "billing.manage")
    _assert_tenant(tenant, subscription, "A subscricao")
    with tenant_context(tenant):
        subscription = Subscription.objects.select_for_update().get(pk=subscription.pk)
        if subscription.status == Subscription.Status.CANCELLED:
            raise ValidationError("Uma subscricao cancelada nao pode ser reactivada.")
        if not subscription.cancel_at:
            return subscription
        subscription.cancel_at = None
        subscription.cancelled_at = None
        subscription.cancelled_reason = ""
        subscription.save(
            update_fields=["cancel_at", "cancelled_at", "cancelled_reason", "updated_at"]
        )
        _billing_event(
            tenant=tenant,
            action="subscription.reactivated",
            actor=actor,
            subscription=subscription,
        )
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
            subscription.past_due_at = timezone.now()
            subscription.save(update_fields=["status", "past_due_at", "updated_at"])
            _billing_event(tenant=tenant, action="subscription.past_due", actor=actor, subscription=subscription)
        return subscription


@transaction.atomic
def renew_subscription(*, tenant, actor, membership, subscription: Subscription):
    """Renova por mais um ciclo (manual)."""
    _require_platform_admin(actor)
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
        subscription.past_due_at = None
        subscription.suspended_at = None
        subscription.cancel_at = None
        subscription.save(update_fields=["current_period_start", "current_period_end", "status", "past_due_at", "suspended_at", "cancel_at", "updated_at"])
        _billing_event(
            tenant=tenant,
            action="subscription.renewed",
            actor=actor,
            subscription=subscription,
            metadata={"period_start": start.isoformat(), "period_end": end.isoformat()},
        )
        create_invoice(tenant=tenant, actor=actor, membership=None, subscription=subscription, period_start=start, period_end=end)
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
    if sub.current_period_end <= timezone.now():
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
    if sub.status == Subscription.Status.TRIALING and sub.trial_ends_at and sub.trial_ends_at <= timezone.now():
        raise ValidationError("O periodo de teste expirou.")
    if sub.is_expired():
        raise ValidationError("A subscricao expirou.")
    limits = sub.plan.limits or {}
    aliases = {
        "users": ("max_users",),
        "contacts": ("max_contacts",),
        "channels": ("max_channels",),
        "automations": ("max_automations",),
        "ai_agents": ("max_ai_agents",),
    }
    limit = limits.get(limit_key)
    if limit is None:
        for alias in aliases.get(limit_key, ()):
            if alias in limits:
                limit = limits[alias]
                break
    if limit is None:
        return True
    try:
        limit_int = int(limit)
    except (TypeError, ValueError):
        return True
    if limit_int >= 0 and current_count >= limit_int:
        raise ValidationError(f"Limite do plano atingido para {limit_key} ({limit_int}).")
    return True


def enforce_limit_if_subscribed(*, tenant, limit_key: str, current_count: int):
    """Aplica quotas a clientes com plano, mantendo tenants pre-billing existentes."""
    subscription = get_current_subscription(tenant=tenant)
    if subscription is None:
        latest = get_latest_subscription(tenant=tenant)
        if latest and latest.status == Subscription.Status.CANCELLED:
            raise ValidationError("A subscricao esta cancelada.")
        return True
    return enforce_limit(tenant=tenant, limit_key=limit_key, current_count=current_count)


def require_feature_if_subscribed(*, tenant, feature: str):
    """Bloqueia uma feature apenas quando a organizacao ja tem estado de subscricao."""
    subscription = get_current_subscription(tenant=tenant)
    if subscription is None:
        latest = get_latest_subscription(tenant=tenant)
        if latest and latest.status == Subscription.Status.CANCELLED:
            raise ValidationError("A subscricao esta cancelada.")
        return True
    if not subscription_allows_feature(tenant=tenant, feature=feature):
        raise ValidationError(f"A funcionalidade '{feature}' nao esta activa no plano actual.")
    return True


def check_subscription_access(*, tenant) -> dict:
    """Resumo para controlar estado/funcionalidades."""
    sub = get_current_subscription(tenant=tenant)
    if not sub:
        sub = get_latest_subscription(tenant=tenant)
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
        "cancel_at": sub.cancel_at,
        "features": sub.plan.features or {},
        "limits": sub.plan.limits or {},
    }


def _notify_billing_owner(*, tenant, subscription, action):
    from apps.notifications.services import notify

    memberships = Membership.objects.unscoped().filter(
        tenant=tenant,
        organization=subscription.organization,
        status=Membership.Status.ACTIVE,
        role__key="owner",
    ).select_related("user")
    for membership in memberships:
        try:
            notify(
                tenant=tenant,
                user=membership.user,
                type="billing.subscription",
                title="Actualizacao da subscricao",
                body=action,
                link="/billing/",
            )
        except Exception:
            logger.exception("Falha ao notificar Owner sobre actualizacao de billing.")


@transaction.atomic
def process_subscription_lifecycle(*, tenant, now=None):
    """Executa alertas, expiracao, suspensao e cancelamento automatico no tenant."""
    now = now or timezone.now()
    processed = {"alerts": 0, "past_due": 0, "suspended": 0, "cancelled": 0, "invoices": 0}
    with tenant_context(tenant):
        subscriptions = list(
            Subscription.objects.select_for_update()
            .filter(
                tenant=tenant,
                status__in=[
                    Subscription.Status.TRIALING,
                    Subscription.Status.ACTIVE,
                    Subscription.Status.PAST_DUE,
                    Subscription.Status.SUSPENDED,
                ],
            )
            .select_related("plan", "organization")
        )
        for subscription in subscriptions:
            if subscription.cancel_at and subscription.cancel_at <= now:
                previous = subscription.status
                subscription.status = Subscription.Status.CANCELLED
                subscription.cancelled_at = now
                subscription.cancelled_reason = subscription.cancelled_reason or "Cancelada no fim do periodo."
                subscription.save(update_fields=["status", "cancelled_at", "cancelled_reason", "updated_at"])
                _billing_event(
                    tenant=tenant,
                    action="subscription.cancelled",
                    actor=None,
                    subscription=subscription,
                    metadata={"from": previous, "reason": subscription.cancelled_reason},
                )
                _notify_billing_owner(tenant=tenant, subscription=subscription, action="A subscricao foi cancelada.")
                processed["cancelled"] += 1
                continue

            expiry = subscription.trial_ends_at if subscription.status == Subscription.Status.TRIALING else subscription.current_period_end
            days_remaining = (expiry.date() - now.date()).days if expiry else None
            if days_remaining in {7, 3, 1}:
                action = f"subscription.expiry_alert.{days_remaining}"
                if not BillingEvent.objects.filter(subscription=subscription, action=action).exists():
                    _billing_event(
                        tenant=tenant,
                        action=action,
                        actor=None,
                        subscription=subscription,
                        metadata={"days_remaining": days_remaining},
                    )
                    _notify_billing_owner(
                        tenant=tenant,
                        subscription=subscription,
                        action=f"A subscricao termina dentro de {days_remaining} dia(s).",
                    )
                    processed["alerts"] += 1

            if subscription.status in {Subscription.Status.TRIALING, Subscription.Status.ACTIVE} and expiry and expiry <= now:
                subscription.status = Subscription.Status.PAST_DUE
                subscription.past_due_at = expiry
                subscription.save(update_fields=["status", "past_due_at", "updated_at"])
                _billing_event(tenant=tenant, action="subscription.past_due", actor=None, subscription=subscription)
                _notify_billing_owner(tenant=tenant, subscription=subscription, action="O periodo terminou. Regulariza a factura para manter o acesso.")
                next_start = subscription.current_period_end
                next_end = _period_end(next_start, subscription.billing_cycle)
                if not Invoice.objects.filter(
                    subscription=subscription,
                    period_start=next_start,
                    period_end=next_end,
                ).exists():
                    _issue_invoice(
                        tenant=tenant,
                        subscription=subscription,
                        period_start=next_start,
                        period_end=next_end,
                        due_at=now + timedelta(days=7),
                        notes="Factura de renovacao automatica.",
                    )
                    processed["invoices"] += 1
                processed["past_due"] += 1
                continue

            if subscription.status == Subscription.Status.PAST_DUE and subscription.past_due_at:
                age = now - subscription.past_due_at
                if age >= timedelta(days=30):
                    subscription.status = Subscription.Status.CANCELLED
                    subscription.cancelled_at = now
                    subscription.cancelled_reason = "Cancelada apos 30 dias em incumprimento."
                    subscription.save(update_fields=["status", "cancelled_at", "cancelled_reason", "updated_at"])
                    _billing_event(tenant=tenant, action="subscription.cancelled", actor=None, subscription=subscription)
                    _notify_billing_owner(tenant=tenant, subscription=subscription, action="A subscricao foi cancelada por incumprimento.")
                    processed["cancelled"] += 1
                elif age >= timedelta(days=7):
                    subscription.status = Subscription.Status.SUSPENDED
                    subscription.suspended_at = now
                    subscription.save(update_fields=["status", "suspended_at", "updated_at"])
                    _billing_event(tenant=tenant, action="subscription.suspended", actor=None, subscription=subscription)
                    _notify_billing_owner(tenant=tenant, subscription=subscription, action="A subscricao foi suspensa por falta de pagamento.")
                    processed["suspended"] += 1

            elif (
                subscription.status == Subscription.Status.SUSPENDED
                and subscription.past_due_at
                and now - subscription.past_due_at >= timedelta(days=30)
            ):
                subscription.status = Subscription.Status.CANCELLED
                subscription.cancelled_at = now
                subscription.cancelled_reason = "Cancelada apos 30 dias em incumprimento."
                subscription.save(update_fields=["status", "cancelled_at", "cancelled_reason", "updated_at"])
                _billing_event(tenant=tenant, action="subscription.cancelled", actor=None, subscription=subscription)
                _notify_billing_owner(tenant=tenant, subscription=subscription, action="A subscricao foi cancelada por incumprimento.")
                processed["cancelled"] += 1
    return processed
