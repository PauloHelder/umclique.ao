"""Permissões da API (PERMISSIONS_MATRIX.md §4 e API_SPECIFICATION.md §1.2)."""
import uuid

from rest_framework.permissions import BasePermission

from apps.organizations.permissions import has_permission
from apps.organizations.services import get_active_memberships
from apps.tenants.context import set_tenant_context

ORGANIZATION_HEADER = "HTTP_X_ORGANIZATION_ID"


class ActiveOrganizationPermission(BasePermission):
    """Resolve o tenant a partir de `X-Organization-ID`, validado contra as memberships
    activas do utilizador autenticado. Deve vir depois de `IsAuthenticated`."""

    message = "Organização inválida ou sem acesso."

    def has_permission(self, request, view):
        membership = self.resolve(request)
        if membership is None:
            self.fail(request)
        set_tenant_context(membership.tenant, membership)
        # Disponibilizados no pedido Django subjacente (`request.tenant`, etc.).
        request._request.membership = membership
        request._request.organization = membership.organization
        request._request.tenant = membership.tenant
        return True

    @staticmethod
    def resolve(request):
        raw = request.META.get(ORGANIZATION_HEADER, "").strip()
        if not raw:
            return None
        try:
            public_id = uuid.UUID(raw)
        except ValueError:
            return None
        # Sempre revalidado com o utilizador do token — nunca se aproveita a sessão.
        return get_active_memberships(request.user).filter(organization__public_id=public_id).first()

    @staticmethod
    def fail(request):
        from rest_framework.exceptions import PermissionDenied

        raise PermissionDenied(detail=ActiveOrganizationPermission.message, code="tenant_mismatch")


class HasPermissionKey(BasePermission):
    """Exige a permissão declarada em `view.permission_key` (negar por defeito)."""

    def has_permission(self, request, view):
        key = getattr(view, "permission_key", None)
        if not key:
            raise TypeError(f"{view.__class__.__name__} usa HasPermissionKey sem `permission_key`.")
        return has_permission(request.user, key)
