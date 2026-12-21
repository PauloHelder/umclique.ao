"""Autenticação — interface web (API_SPECIFICATION.md §3): registo, login, logout,
selecção de organização, verificação de email e recuperação de password."""
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from apps.organizations.services import (
    activate_organization,
    get_active_memberships,
)

from . import services as account_services
from .forms import EmailAuthenticationForm, SignUpForm
from .throttling import (
    is_login_blocked,
    is_signup_blocked,
    record_login_failure,
    record_signup,
    reset_login_failures,
)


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
        # Quem entra com uma membership pendente está a aceitar o convite (Módulo 02).
        from apps.organizations.services import accept_invitations

        accept_invitations(form.get_user())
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


class SignUpView(View):
    """Registo público (PRD Módulo 02): cria a conta, envia o email de confirmação,
    inicia sessão e encaminha para a criação da organização."""

    template_name = "authentication/signup.html"
    form_class = SignUpForm

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(self._after_login_url(request))
        return render(request, self.template_name, {"form": self.form_class()})

    def post(self, request, *args, **kwargs):
        if is_signup_blocked(request):
            return render(
                request,
                self.template_name,
                {
                    "form": self.form_class(),
                    "throttled": True,
                },
                status=429,
            )
        form = self.form_class(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=200)
        try:
            user = account_services.create_account(
                email=form.cleaned_data["email"],
                full_name=form.cleaned_data["full_name"],
                password=form.cleaned_data["password2"],
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return render(request, self.template_name, {"form": form}, status=200)
        record_signup(request)
        auth_login(request, user)
        # Depois do login: o `last_login` muda aqui e invalidaria um token gerado antes.
        sent = account_services.send_verification_email(user=user, request=request)
        if sent:
            messages.success(
                request,
                "Conta criada! Enviámos um email de confirmação — abre o link para "
                "verificares o endereço.",
            )
        else:
            messages.warning(
                request,
                "Conta criada. Não foi possível enviar o email de confirmação agora "
                "(tenta mais tarde na tua área).",
            )
        return redirect("organizations:create")

    @staticmethod
    def _after_login_url(request) -> str:
        memberships = list(get_active_memberships(request.user))
        if not memberships:
            return reverse("organizations:create")
        if len(memberships) == 1:
            activate_organization(request, memberships[0].organization_id)
            return reverse("core:home")
        return reverse("accounts:select_organization")


class EmailVerificationView(View):
    """Confirmação de email pelo link enviado no registo (PRD Módulo 02)."""

    def get(self, request, uidb64, token):
        user = account_services.verify_email(uidb64=uidb64, token=token)
        if user is None:
            messages.error(request, "O link de confirmação é inválido ou expirou.")
            target = "core:home" if request.user.is_authenticated else "accounts:login"
            return redirect(target)
        messages.success(request, "Email confirmado com sucesso.")
        if request.user.is_authenticated:
            return redirect("core:home")
        return redirect("accounts:login")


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
