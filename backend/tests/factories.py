"""Fábricas de apoio aos testes."""

from dataclasses import dataclass

from apps.accounts.models import User
from apps.organizations.models import Membership
from apps.organizations.services import (
    ACTIVE_ORGANIZATION_SESSION_KEY,
    add_member,
    create_organization,
)

DEFAULT_PASSWORD = "Senha-forte-123"


def make_user(email: str, password: str = DEFAULT_PASSWORD, **kwargs) -> User:
    kwargs.setdefault("full_name", email.split("@")[0].title())
    return User.objects.create_user(email=email, password=password, **kwargs)


@dataclass
class Workspace:
    """Uma organização completa: tenant, organização, proprietário e membership."""

    tenant: object
    organization: object
    owner: User
    membership: Membership

    @property
    def tenant_id(self) -> int:
        return self.tenant.pk

    @property
    def organization_id(self) -> int:
        return self.organization.pk

    @property
    def public_id(self):
        return self.organization.public_id


def make_workspace(name: str, email: str | None = None, **fields) -> Workspace:
    owner = make_user(email or f"owner-{name.lower().replace(' ', '-')}@example.com")
    organization = create_organization(
        user=owner, legal_name=name, email=f"{name.lower().replace(' ', '.')}@example.com", **fields
    )
    return Workspace(
        tenant=organization.tenant,
        organization=organization,
        owner=owner,
        membership=Membership.objects.unscoped().get(organization=organization, user=owner),
    )


def open_session(client, user, workspace: Workspace):
    """Sessão iniciada com a organização activa, como faria o login."""
    client.force_login(user)
    session = client.session
    session[ACTIVE_ORGANIZATION_SESSION_KEY] = workspace.organization_id
    session.save()
    return client


def add_user_to(workspace: Workspace, email: str, role_key: str, **kwargs) -> Membership:
    """Adiciona (ou reutiliza) o utilizador com este email na organização do workspace."""
    from apps.organizations.permissions import system_role

    user = User.objects.filter(email__iexact=email).first() or make_user(email)
    return add_member(
        organization=workspace.organization,
        user=user,
        role=system_role(role_key),
        **kwargs,
    )
