"""Mixins de acesso para views Django (PERMISSIONS_MATRIX.md §4)."""
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
    PermissionRequiredMixin,
    UserPassesTestMixin,
)
from django.shortcuts import redirect, reverse


class MembershipRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Exige utilizador autenticado com uma organização activa no contexto do pedido."""

    def test_func(self):
        return getattr(self.request, "membership", None) is not None

    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            return redirect(self.get_no_membership_url())
        return super().handle_no_permission()

    def get_no_membership_url(self):
        from apps.organizations.services import get_active_memberships

        if get_active_memberships(self.request.user).exists():
            return reverse("accounts:select_organization")
        return reverse("organizations:create")


class TenantPermissionRequiredMixin(MembershipRequiredMixin, PermissionRequiredMixin):
    """View de organização com permissão explícita — negar por defeito.

    A verificação usa `User.has_perm`, que resolve a matriz no tenant activo.
    """

    permission_key = None

    def get_permission_required(self):
        if self.permission_key is None:
            raise TypeError(f"{self.__class__.__name__} tem de definir `permission_key`.")
        return (self.permission_key,)
