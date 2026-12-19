"""Mixins de acesso para views Django (PERMISSIONS_MATRIX.md §4)."""
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
    PermissionRequiredMixin,
    UserPassesTestMixin,
)
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, reverse

from apps.organizations.permissions import has_permission as user_has_permission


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

    O `PermissionRequiredMixin` do Django chama `user.has_perms`, que o modelo de utilizador
    não tem; a verificação é feita aqui contra a matriz no tenant activo.
    """

    permission_key = None

    def get_permission_required(self):
        if self.permission_key is None:
            raise TypeError(f"{self.__class__.__name__} tem de definir `permission_key`.")
        return (self.permission_key,)

    def has_permission(self):
        return all(
            user_has_permission(self.request.user, key, self.request.membership)
            for key in self.get_permission_required()
        )

    def handle_no_permission(self):
        # Com organização activa e sem permissão → 403 (não é altura de escolher outra organização).
        if self.request.user.is_authenticated and self.request.membership is not None:
            raise PermissionDenied
        return super().handle_no_permission()
