"""Serviços de Superadmin & Platform Management (Sprint 13)."""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Plan, Subscription
from apps.organizations.models import Membership, Organization
from apps.tenants.models import Tenant
from apps.whatsapp.models import Channel

from .models import AuditLog


def require_platform_admin(actor):
    if not getattr(actor, 'is_authenticated', False) or not getattr(actor, 'is_platform_admin', False):
        raise PermissionDenied('Apenas superadministrador pode aceder a esta area.')


def require_customer_success_staff(actor):
    if not getattr(actor, "is_authenticated", False) or not (
        getattr(actor, "is_platform_admin", False)
        or getattr(actor, "is_customer_success_staff", False)
    ):
        raise PermissionDenied("Apenas superadmin ou equipa de Customer Success.")


def log_cs_action(*, actor, action, target_type="", target_id="", tenant=None, organization=None, metadata=None, ip_address=None, notes=""):
    require_customer_success_staff(actor)
    return AuditLog.objects.create(
        actor=actor,
        actor_type=(
            AuditLog.ActorType.PLATFORM
            if actor.is_platform_admin
            else AuditLog.ActorType.CUSTOMER_SUCCESS
        ),
        action=action,
        target_type=str(target_type or ""),
        target_id=str(target_id or ""),
        tenant=tenant,
        organization=organization,
        metadata=metadata or {},
        ip_address=ip_address,
        notes=str(notes or ""),
    )


def log_action(*, actor, action, target_type='', target_id='', tenant=None, organization=None, metadata=None, ip_address=None, notes=''):
    require_platform_admin(actor)
    return AuditLog.objects.create(
        actor=actor,
        actor_type=AuditLog.ActorType.PLATFORM,
        action=action,
        target_type=str(target_type or ''),
        target_id=str(target_id or ''),
        tenant=tenant,
        organization=organization,
        metadata=metadata or {},
        ip_address=ip_address,
        notes=str(notes or ''),
    )


def list_organizations(*, actor, status=''):
    require_platform_admin(actor)
    qs = Organization._base_manager.select_related('tenant').order_by('-created_at')
    if status:
        qs = qs.filter(status=status)
    return qs


@transaction.atomic
def update_organization_status(*, actor, organization: Organization, status, reason='', ip_address=None):
    require_platform_admin(actor)
    allowed = {c for c, _ in Organization.Status.choices}
    if status not in allowed:
        raise ValidationError('Estado de organizacao invalido.')
    old = organization.status
    organization.status = status
    organization.save(update_fields=['status', 'updated_at'])
    tenant = organization.tenant
    # reflect on tenant too
    tenant_status_map = {
        Organization.Status.ACTIVE: Tenant.Status.ACTIVE,
        Organization.Status.SUSPENDED: Tenant.Status.SUSPENDED,
        Organization.Status.CANCELLED: Tenant.Status.CANCELLED,
        Organization.Status.DRAFT: Tenant.Status.PENDING,
    }
    tenant.status = tenant_status_map.get(status, tenant.status)
    if status == Organization.Status.SUSPENDED:
        tenant.suspended_reason = str(reason or '')
    elif status == Organization.Status.ACTIVE:
        tenant.suspended_reason = None
    tenant.save(update_fields=['status', 'suspended_reason', 'updated_at'])
    log_action(actor=actor, action='organization.status_changed', target_type='organization', target_id=str(organization.public_id), tenant=tenant, organization=organization, metadata={'from': old, 'to': status, 'reason': reason}, ip_address=ip_address)
    return organization


def list_users(*, actor, q=''):
    require_platform_admin(actor)
    qs = User.objects.all().order_by('-created_at')
    if q:
        qs = qs.filter(email__icontains=q)
    return qs


@transaction.atomic
def create_user(
    *,
    actor,
    email: str,
    full_name: str,
    password: str,
    organization=None,
    role_key: str = "agent",
    ip_address=None,
) -> User:
    """Cria um utilizador pela plataforma (PRD Módulo 02 — gestão de utilizadores).

    Com `organization`, cria também a membership activa nessa organização com o papel
    indicado (o limite de utilizadores do plano é aplicado por `add_member`).
    """
    from django.contrib.auth.password_validation import validate_password

    from apps.organizations.models import Role
    from apps.organizations.permissions import system_role
    from apps.organizations.services import add_member
    from apps.tenants.context import tenant_context

    require_platform_admin(actor)
    email = User.objects.normalize_email(str(email or "").strip().lower())
    full_name = str(full_name or "").strip()
    if not email:
        raise ValidationError("O email e obrigatorio.")
    if not full_name:
        raise ValidationError("O nome completo e obrigatorio.")
    if User.objects.filter(email__iexact=email).exists():
        raise ValidationError("Ja existe uma conta com este email.")
    validate_password(password, user=User(email=email, full_name=full_name))
    if organization is not None:
        if not isinstance(organization, Organization):
            raise ValidationError("Organizacao invalida.")
        try:
            role = system_role(role_key)
        except Role.DoesNotExist:
            raise ValidationError("Papel invalido.") from None
    user = User.objects.create_user(
        email=email, full_name=full_name, password=password
    )
    if organization is not None:
        with tenant_context(organization.tenant):
            add_member(
                organization=organization,
                user=user,
                role=role,
                invited_by=actor,
                status=Membership.Status.ACTIVE,
            )
    log_action(
        actor=actor,
        action="user.created",
        target_type="user",
        target_id=str(user.public_id),
        metadata={
            "email": user.email,
            "organization": str(organization.public_id) if organization else "",
            "role": role_key if organization else "",
        },
        ip_address=ip_address,
    )
    return user


@transaction.atomic
def update_user_status(*, actor, user: User, is_active=None, is_customer_success_staff=None, ip_address=None):
    require_platform_admin(actor)
    if user.pk == actor.pk and is_active is False:
        raise ValidationError('Nao podes desactivar a tua propria conta.')
    changes = {}
    update_fields = []
    if is_active is not None and user.is_active != bool(is_active):
        changes["is_active"] = {"from": user.is_active, "to": bool(is_active)}
        user.is_active = bool(is_active)
        update_fields.append("is_active")
    if (
        is_customer_success_staff is not None
        and user.is_customer_success_staff != bool(is_customer_success_staff)
    ):
        changes["is_customer_success_staff"] = {
            "from": user.is_customer_success_staff,
            "to": bool(is_customer_success_staff),
        }
        user.is_customer_success_staff = bool(is_customer_success_staff)
        update_fields.append("is_customer_success_staff")
    if update_fields:
        user.save(update_fields=update_fields)
        log_action(
            actor=actor,
            action="user.access_changed",
            target_type="user",
            target_id=str(user.public_id),
            metadata={"changes": changes, "email": user.email},
            ip_address=ip_address,
        )
    return user


def list_plans(*, actor):
    require_platform_admin(actor)
    return Plan.objects.all().order_by('price_monthly', 'name')


@transaction.atomic
def update_plan(*, actor, plan: Plan, **fields):
    require_platform_admin(actor)
    allowed = {'name', 'description', 'price_monthly', 'price_annual', 'currency', 'trial_days', 'is_active', 'is_public', 'limits', 'features'}
    unknown = set(fields) - allowed
    if unknown:
        raise ValidationError(f"Campos de plano nao suportados: {', '.join(sorted(unknown))}.")
    changes = {}
    for k, v in fields.items():
        if k in allowed and v is not None:
            if k in {"price_monthly", "price_annual"}:
                try:
                    v = Decimal(str(v))
                except (InvalidOperation, TypeError, ValueError) as exc:
                    raise ValidationError(f"{k} tem de ser um valor monetario valido.") from exc
                if v < 0:
                    raise ValidationError("Os precos nao podem ser negativos.")
            elif k == "trial_days":
                try:
                    v = int(v)
                except (TypeError, ValueError) as exc:
                    raise ValidationError("trial_days tem de ser inteiro.") from exc
                if v < 0:
                    raise ValidationError("trial_days nao pode ser negativo.")
            elif k == "currency":
                v = str(v).strip().upper()
                if len(v) != 3 or not v.isalpha():
                    raise ValidationError("A moeda deve ser um codigo ISO de tres letras.")
            elif k in {"limits", "features"} and not isinstance(v, dict):
                raise ValidationError(f"{k} tem de ser um objecto JSON.")
            elif k == "name":
                v = str(v).strip()
                if not v:
                    raise ValidationError("O nome do plano e obrigatorio.")
            old = getattr(plan, k)
            if old != v:
                setattr(plan, k, v)
                changes[k] = {'from': old, 'to': v}
    if changes:
        plan.save()
        log_action(
            actor=actor,
            action='plan.updated',
            target_type='plan',
            target_id=str(plan.public_id),
            metadata={
                'changes': {
                    key: {'from': str(value['from']), 'to': str(value['to'])}
                    for key, value in changes.items()
                }
            },
        )
    return plan


def global_metrics(*, actor):
    require_platform_admin(actor)
    return {
        'organizations_total': Organization._base_manager.count(),
        'organizations_active': Organization._base_manager.filter(status=Organization.Status.ACTIVE).count(),
        'users_total': User.objects.count(),
        'users_active': User.objects.filter(is_active=True).count(),
        'subscriptions_active': Subscription.objects.unscoped().filter(status__in=[Subscription.Status.ACTIVE, Subscription.Status.TRIALING]).count(),
        'subscriptions_past_due': Subscription.objects.unscoped().filter(status=Subscription.Status.PAST_DUE).count(),
        'plans_total': Plan.objects.count(),
        'channels_total': Channel.objects.unscoped().count(),
        'generated_at': timezone.now().isoformat(),
    }


def usage_overview(*, actor):
    require_platform_admin(actor)
    # uso por organizacao (contagens simples)
    orgs = Organization._base_manager.select_related('tenant').annotate(
        members_count=Count('memberships', distinct=True),
    ).order_by('-created_at')[:100]
    rows = []
    for org in orgs:
        rows.append({
            'organization_id': str(org.public_id),
            'name': org.trading_name or org.legal_name,
            'status': org.status,
            'members_count': org.members_count,
            'tenant_id': org.tenant_id,
        })
    return rows


def list_channels(*, actor):
    require_platform_admin(actor)
    return Channel.objects.unscoped().select_related('tenant', 'whatsapp_account').order_by('-created_at')


@transaction.atomic
def update_channel_status(*, actor, channel: Channel, status, ip_address=None):
    require_platform_admin(actor)
    allowed = {c for c, _ in Channel.Status.choices}
    if status not in allowed:
        raise ValidationError('Estado de canal invalido.')
    old = channel.status
    channel.status = status
    channel.save(update_fields=['status', 'updated_at'])
    log_action(actor=actor, action='channel.status_changed', target_type='whatsapp_channel', target_id=str(channel.public_id), tenant=channel.tenant, metadata={'from': old, 'to': status}, ip_address=ip_address)
    return channel


def list_audit_logs(*, actor, tenant_id=None, actor_filter="", action='', date_from=None, date_to=None):
    require_platform_admin(actor)
    qs = AuditLog.objects.select_related('actor', 'tenant', 'organization').all()
    if tenant_id:
        if str(tenant_id).isdigit():
            qs = qs.filter(tenant_id=int(tenant_id))
        else:
            qs = qs.filter(tenant__public_id=tenant_id)
    if actor_filter:
        if str(actor_filter).isdigit():
            qs = qs.filter(actor_id=int(actor_filter))
        else:
            qs = qs.filter(actor__email__icontains=str(actor_filter))
    if action:
        qs = qs.filter(action__icontains=action)
    if date_from:
        qs = qs.filter(created_at__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__lte=date_to)
    return qs
