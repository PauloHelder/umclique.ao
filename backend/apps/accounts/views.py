"""Autenticação — interface web (API_SPECIFICATION.md §3): login, logout, selecção de
organização e recuperação de password."""
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from apps.organizations.services import (
    activate_organization,
    get_active_memberships,
)

from .forms import EmailAuthenticationForm
from .throttling import is_login_blocked, record_login_failure, reset_login_failures


class LoginView(auth_views.LoginView):
    template_name = "authentication/login.html"
    form_class = EmailAuthenticationForm

    def dispatch(self, request, *args, **kwargs):
        if request.method == "POST" and is_login_blocked(request, request.POST.get("username", "")):
            form = self.get_form_class()()  # formulário vazio, sem validar credenciais
            return render(
                request,
                self.template_name,
                {"form": form, "throttled": True},
                status=429,
            )
        return super().dispatch(request, *args, **kwargs)

    def form_invalid(self, form):
        # Credenciais erradas: conta para o limite de tentativas. (Conta desactivada não conta:
        # a password estava certa.)
        if getattr(form, "user_cache", None) is None:
            record_login_failure(self.request, form.data.get("username", ""))
        return super().form_invalid(form)

    def form_valid(self, form):
        reset_login_failures(self.request, form.cleaned_data["username"])
        return super().form_valid(form)

    def get_success_url(self):
        request = self.request
        next_url = request.POST.get(
            self.redirect_field_name, request.GET.get(self.redirect_field_name)
        )
        if next_url and url_has_allowed_host_and_scheme(
            url=next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            return next_url
        return self._default_redirect()

    def _default_redirect(self) -> str:
        """Depois do login: organização única → entra; várias → escolher; nenhuma → criar."""
        memberships = list(get_active_memberships(self.request.user))
        if len(memberships) == 1:
            activate_organization(self.request, memberships[0].organization_id)
            return reverse("core:home")
        if memberships:
            return reverse("accounts:select_organization")
        return reverse("organizations:create")


class LogoutView(auth_views.LogoutView):
    """Só por POST (com CSRF) — um GET não pode alterar estado da sessão."""


class SelectOrganizationView(LoginRequiredMixin, View):
    """Utilizador com várias organizações escolhe qual usar nesta sessão."""

    template_name = "authentication/select_organization.html"

    def get(self, request, *args, **kwargs):
        memberships = list(get_active_memberships(request.user))
        if not memberships:
            return redirect("organizations:create")
        return render(request, self.template_name, {"memberships": memberships})

    def post(self, request, *args, **kwargs):
        organization_id = request.POST.get("organization")
        membership = activate_organization(request, organization_id)
        if membership is None:
            memberships = list(get_active_memberships(request.user))
            return render(
                request,
                self.template_name,
                {"memberships": memberships, "invalid": True},
                status=403,
            )
        return HttpResponseRedirect(reverse("core:home"))


# --- Recuperação de password (views padrão do Django, com templates do projecto) ---

class PasswordResetView(auth_views.PasswordResetView):
    template_name = "authentication/password_reset_form.html"
    email_template_name = "authentication/emails/password_reset_email.txt"
    html_email_template_name = "authentication/emails/password_reset_email.html"
    subject_template_name = "authentication/emails/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "authentication/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "authentication/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "authentication/password_reset_complete.html"
