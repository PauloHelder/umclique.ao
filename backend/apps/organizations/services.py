"""Serviços de organização e membership (camada 3 do isolamento — DATABASE_DESIGN.md §1.1).

Toda a operação recebe o tenant/organização como parâmetro explícito e verifica-o aqui,
não na view (PRD 5.3).
"""
import logging

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts.models import User
from apps.notifications.services import notify
from apps.organizations.models import Membership, Organization, Role
from apps.organizations.permissions import system_role
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch
from apps.tenants.models import Tenant

logger = logging.getLogger(__name__)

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


# --- Equipa: convites e gestão de membros (PRD Módulo 02 — «Convites de utilizadores») ---


def _require_membership_tenant(tenant, membership: Membership) -> None:
    if membership.tenant_id != tenant.pk:
        raise TenantMismatch("O membro pertence a outro tenant.")


def _resolve_role(role_key) -> Role:
    try:
        return system_role(str(role_key or ""))
    except Role.DoesNotExist:
        raise ValidationError("Papel inválido.") from None


def _is_last_owner(membership: Membership) -> bool:
    """True se for o único Owner activo da organização."""
    return not (
        Membership.objects.unscoped()
        .filter(
            organization_id=membership.organization_id,
            role__key="owner",
            status=Membership.Status.ACTIVE,
        )
        .exclude(pk=membership.pk)
        .exists()
    )


def _invite_link(*, user: User, request) -> str:
    """Ligação do convite: definir password (conta nova) ou entrar (conta existente)."""
    if user.has_usable_password():
        return request.build_absolute_uri(reverse("accounts:login"))
    uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return request.build_absolute_uri(
        reverse(
            "accounts:password_reset_confirm",
            kwargs={"uidb64": uidb64, "token": token},
        )
    )


def _send_invite_email(
    *, user: User, actor, organization: Organization, link: str, must_set_password: bool
) -> bool:
    """Email do convite. Best-effort: um SMTP em baixo não impede o convite."""
    body = render_to_string(
        "organizations/emails/member_invite_email.txt",
        {
            "user": user,
            "actor": actor,
            "organization": organization,
            "link": link,
            "must_set_password": must_set_password,
        },
    )
    try:
        send_mail(
            subject=f"{actor.get_short_name()} convidou-te para {organization}",
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
        )
        return True
    except Exception:
        logger.warning(
            "Não foi possível enviar o convite a %s (organização %s)",
            user.email,
            organization.pk,
            exc_info=True,
        )
        return False


@transaction.atomic
def invite_member(
    *,
    tenant,
    organization: Organization,
    actor,
    email: str,
    full_name: str = "",
    role_key: str = "agent",
    request=None,
) -> dict:
    """Convida um utilizador para a organização (PRD Módulo 02).

    Cria a conta se o email ainda não existir (password por definir) e regista a
    membership pendente — o convite é aceite quando o utilizador inicia sessão.
    O limite de utilizadores do plano é aplicado por `add_member`.
    """
    if organization.tenant_id != tenant.pk:
        raise TenantMismatch("A organização não pertence ao tenant indicado.")
    email = User.objects.normalize_email(str(email or "").strip().lower())
    if not email:
        raise ValidationError("O email é obrigatório.")
    role = _resolve_role(role_key)
    user = User.objects.filter(email__iexact=email).first()
    created = False
    if user is None:
        full_name = str(full_name or "").strip()
        if not full_name:
            raise ValidationError(
                "Indica o nome do utilizador, que ainda não tem conta."
            )
        user = User.objects.create_user(
            email=email, full_name=full_name, password=None
        )
        created = True
    if not user.is_active:
        raise ValidationError("Esta conta está desactivada; activa-a primeiro.")
    if Membership.objects.unscoped().filter(
        organization=organization, user=user
    ).exists():
        raise ValidationError("Este utilizador já pertence a esta organização.")
    membership = add_member(
        organization=organization,
        user=user,
        role=role,
        invited_by=actor,
        status=Membership.Status.INVITED,
    )
    must_set_password = not user.has_usable_password()
    link = _invite_link(user=user, request=request) if request is not None else ""
    email_sent = False
    if request is not None:
        email_sent = _send_invite_email(
            user=user,
            actor=actor,
            organization=organization,
            link=link,
            must_set_password=must_set_password,
        )
    return {
        "user": user,
        "membership": membership,
        "created": created,
        "link": link,
        "email_sent": email_sent,
    }


def resend_invite(*, tenant, membership: Membership, actor, request=None) -> dict:
    """Reenvia o convite de uma membership pendente."""
    _require_membership_tenant(tenant, membership)
    if membership.status != Membership.Status.INVITED:
        raise ValidationError("Este membro já está activo; não há convite para reenviar.")
    link = _invite_link(user=membership.user, request=request) if request is not None else ""
    email_sent = False
    if request is not None:
        email_sent = _send_invite_email(
            user=membership.user,
            actor=actor,
            organization=membership.organization,
            link=link,
            must_set_password=not membership.user.has_usable_password(),
        )
    return {"link": link, "email_sent": email_sent}


def accept_invitations(user) -> int:
    """Aceita os convites pendentes do utilizador ao iniciar sessão (PRD Módulo 02).

    Devolve o número de memberships activadas.
    """
    invited = (
        Membership.objects.unscoped()
        .filter(user=user, status=Membership.Status.INVITED)
        .select_related("tenant", "organization")
    )
    accepted = 0
    for membership in invited:
        if (
            membership.organization.status != Organization.Status.ACTIVE
            or membership.tenant.status != Tenant.Status.ACTIVE
        ):
            continue
        with tenant_context(membership.tenant):
            membership.status = Membership.Status.ACTIVE
            membership.joined_at = timezone.now()
            membership.save(update_fields=["status", "joined_at", "updated_at"])
        accepted += 1
    return accepted


@transaction.atomic
def change_member_role(*, tenant, membership: Membership, role_key, actor) -> Membership:
    """Altera o papel de um membro («Gestão de papéis» — Módulo 02)."""
    _require_membership_tenant(tenant, membership)
    if membership.user_id == actor.pk:
        raise ValidationError("Não podes alterar o teu próprio papel.")
    role = _resolve_role(role_key)
    if membership.role_id == role.pk:
        return membership
    if membership.role.key == "owner" and role.key != "owner" and _is_last_owner(membership):
        raise ValidationError("A organização tem de manter pelo menos um Owner activo.")
    with tenant_context(tenant):
        membership.role = role
        membership.save(update_fields=["role", "updated_at"])
    return membership


@transaction.atomic
def remove_member(*, tenant, membership: Membership, actor) -> None:
    """Remove um membro da organização («Gestão de utilizadores» — Módulo 02)."""
    _require_membership_tenant(tenant, membership)
    if membership.user_id == actor.pk:
        raise ValidationError("Não podes remover-te a ti próprio.")
    if membership.role.key == "owner" and _is_last_owner(membership):
        raise ValidationError("Não podes remover o último Owner da organização.")
    with tenant_context(tenant):
        membership.delete()
