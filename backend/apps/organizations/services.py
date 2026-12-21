"""Serviços de organização e membership (camada 3 do isolamento — DATABASE_DESIGN.md §1.1).

Toda a operação recebe o tenant/organização como parâmetro explícito e verifica-o aqui,
não na view (PRD 5.3).
"""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.notifications.services import notify
from apps.organizations.models import Membership, Organization, Role
from apps.organizations.permissions import system_role
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch
from apps.tenants.models import Tenant

ACTIVE_ORGANIZATION_SESSION_KEY = "active_organization_id"

# Uma membership só dá acesso se ela, a organização e o tenant estiverem activos.
_ACTIVE_MEMBERSHIP = Q(
    status=Membership.Status.ACTIVE,
    organization__status=Organization.Status.ACTIVE,
    tenant__status=Tenant.Status.ACTIVE,
)


def get_active_memberships(user):
    """Memberships activas do utilizador, em qualquer tenant (consulta global)."""
    return (
        Membership.objects.unscoped()
        .filter(_ACTIVE_MEMBERSHIP, user=user)
        .select_related("organization", "tenant", "role")
        .order_by("organization__legal_name")
    )


def resolve_membership(user, organization_id):
    """Membership activa do utilizador numa organização, ou `None`."""
    if organization_id is None:
        return None
    return get_active_memberships(user).filter(organization_id=organization_id).first()


def activate_organization(request, organization_id) -> Membership | None:
    """Define a organização activa na sessão. Devolve a membership ou `None` se inválida."""
    membership = resolve_membership(request.user, organization_id)
    if membership is None:
        request.session.pop(ACTIVE_ORGANIZATION_SESSION_KEY, None)
        return None
    request.session[ACTIVE_ORGANIZATION_SESSION_KEY] = membership.organization_id
    return membership


def deactivate_organization(request) -> None:
    request.session.pop(ACTIVE_ORGANIZATION_SESSION_KEY, None)


@transaction.atomic
def create_organization(*, user, legal_name: str, trading_name: str = "", **fields) -> Organization:
    """Autocadastro (PRD Módulo 01): tenant + organização + membership de Owner.

    Corre sem tenant activo — nasce um tenant novo, independentemente da organização
    em que o utilizador esteja nesse momento.
    """
    with tenant_context(None):
        tenant = Tenant.objects.create(name=legal_name)
        organization = Organization.objects.unscoped().create(
            tenant=tenant,
            legal_name=legal_name,
            trading_name=trading_name or legal_name,
            status=Organization.Status.ACTIVE,
            **fields,
        )
        membership = Membership.objects.unscoped().create(
            tenant=tenant,
            organization=organization,
            user=user,
            role=system_role("owner"),
            status=Membership.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        # Se o catálogo Starter foi inicializado, novas organizações começam no trial
        # configurado; instalações antigas/pre-billing continuam a funcionar sem plano.
        from apps.billing.models import Plan

        starter_plan = Plan.objects.filter(slug="starter", is_active=True).first()
        if starter_plan and starter_plan.trial_days > 0:
            from apps.billing.services import start_trial

            start_trial(
                tenant=tenant,
                actor=user,
                membership=membership,
                plan=starter_plan,
                organization=organization,
            )
    return organization


def update_organization(*, tenant, organization: Organization, **fields) -> Organization:
    """Actualiza dados da organização, verificando que pertence ao tenant indicado."""
    if organization.tenant_id != tenant.pk:
        raise TenantMismatch("A organização não pertence ao tenant indicado.")
    for name, value in fields.items():
        setattr(organization, name, value)
    organization.save(update_fields=[*fields, "updated_at"])
    return organization


def add_member(
    *,
    organization: Organization,
    user,
    role: Role,
    invited_by=None,
    status: str = Membership.Status.ACTIVE,
) -> Membership:
    """Liga um utilizador a uma organização com um papel. O papel tem de ser do sistema
    ou pertencer à própria organização."""
    if not role.is_system and role.organization_id != organization.pk:
        raise TenantMismatch("O papel pertence a outra organização.")
    from apps.billing.services import enforce_limit_if_subscribed

    active_members = Membership.objects.unscoped().filter(
        tenant=organization.tenant,
        organization=organization,
        status__in=[Membership.Status.ACTIVE, Membership.Status.INVITED],
    ).count()
    enforce_limit_if_subscribed(
        tenant=organization.tenant,
        limit_key="users",
        current_count=active_members,
    )
    membership = Membership.objects.unscoped().create(
        tenant=organization.tenant,
        organization=organization,
        user=user,
        role=role,
        status=status,
        invited_by=invited_by,
        joined_at=timezone.now() if status == Membership.Status.ACTIVE else None,
    )
    if membership.status == Membership.Status.ACTIVE:
        notify(
            tenant=organization.tenant,
            user=user,
            type="membership.added",
            title=f"Foi adicionado a {organization.trading_name}",
            body=f"Papel: {role.name}.",
            link="/",
        )
    return membership
