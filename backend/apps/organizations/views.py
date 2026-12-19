"""Organizações — interface web: autocadastro e dados da organização activa."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic.edit import CreateView, UpdateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission
from apps.organizations.services import (
    activate_organization,
    create_organization,
    update_organization,
)

from .forms import OrganizationForm


class OrganizationCreateView(LoginRequiredMixin, CreateView):
    """Autocadastro empresarial (PRD Módulo 01): cria tenant, organização e torna o
    utilizador em Owner."""

    template_name = "organizations/form.html"
    form_class = OrganizationForm
    success_url = reverse_lazy("core:home")

    def form_valid(self, form):
        self.object = create_organization(user=self.request.user, **form.cleaned_data)
        activate_organization(self.request, self.object.pk)
        return HttpResponseRedirect(str(self.get_success_url()))


class OrganizationSettingsView(TenantPermissionRequiredMixin, UpdateView):
    """Dados da organização activa. Ver exige `tenant.view`; gravar exige `tenant.update`."""

    template_name = "organizations/settings.html"
    form_class = OrganizationForm
    permission_key = "tenant.view"
    success_url = reverse_lazy("organizations:settings")

    def get_object(self, queryset=None):
        return self.request.organization

    def post(self, request, *args, **kwargs):
        if not has_permission(request.user, "tenant.update", request.membership):
            raise PermissionDenied
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        update_organization(
            tenant=self.request.tenant, organization=self.object, **form.cleaned_data
        )
        messages.success(self.request, "Dados da organização guardados.")
        return redirect(self.success_url)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_update"] = has_permission(
            self.request.user, "tenant.update", self.request.membership
        )
        return context
