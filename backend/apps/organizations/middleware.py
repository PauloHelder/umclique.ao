"""Middleware de contexto de tenant (camada 2 — DATABASE_DESIGN.md §1.1).

Resolve a organização activa a partir da sessão, valida-a contra as memberships do
utilizador autenticado e deixa o tenant no contexto do pedido. No fim de cada pedido o
contexto é sempre limpo.
"""
from apps.organizations.services import ACTIVE_ORGANIZATION_SESSION_KEY, resolve_membership
from apps.tenants.context import clear_tenant_context, set_tenant_context


class TenantContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        membership = None
        try:
            if hasattr(request, "user") and request.user.is_authenticated:
                membership = self._resolve_session_membership(request)
            set_tenant_context(membership.tenant if membership else None, membership)
            request.membership = membership
            request.organization = membership.organization if membership else None
            request.tenant = membership.tenant if membership else None
            return self.get_response(request)
        finally:
            clear_tenant_context()

    @staticmethod
    def _resolve_session_membership(request):
        organization_id = request.session.get(ACTIVE_ORGANIZATION_SESSION_KEY)
        membership = resolve_membership(request.user, organization_id)
        if membership is None:
            # A membership/organização deixou de ser válida: esquecer a escolha da sessão.
            request.session.pop(ACTIVE_ORGANIZATION_SESSION_KEY, None)
        return membership
