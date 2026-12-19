"""Organizações — interface web: autocadastro."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.views.generic.edit import CreateView

from apps.organizations.services import activate_organization, create_organization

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
