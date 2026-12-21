"""Formulários de autenticação e registo (PRD Módulo 02)."""
from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import User


class EmailAuthenticationForm(AuthenticationForm):
    """Login por email + palavra-passe. A mensagem é igual para email desconhecido e
    password errada, para não revelar contas existentes."""

    username = forms.EmailField(
        label="Email", max_length=254, widget=forms.EmailInput(attrs={"autofocus": True})
    )
    error_messages = {
        "invalid_login": "Email ou palavra-passe inválidos.",
        "inactive": "Esta conta está desactivada.",
    }

    def clean(self):
        try:
            return super().clean()
        except ValidationError as error:
            if error.code != "invalid_login":
                raise
            # O backend não devolve utilizadores inactivos, por isso a mensagem
            # "inactive" só é recuperada aqui: se a password estiver certa,
            # dizemos que a conta está desactivada. Como a password era certa,
            # a falha não conta para o limite de tentativas (a view vê
            # `user_cache` preenchido e não a regista).
            email = self.cleaned_data.get("username") or ""
            password = self.cleaned_data.get("password") or ""
            user = User.objects.filter(email__iexact=email.strip()).first()
            if user is not None and not user.is_active and user.check_password(password):
                self.user_cache = user
                raise ValidationError(self.error_messages["inactive"], code="inactive") from error
            raise


class SignUpForm(forms.Form):
    """Registo público de conta (PRD Módulo 02 — «Registo»).

    Só cria a conta global; a organização é criada (ou escolhida) no passo seguinte.
    """

    full_name = forms.CharField(
        max_length=120,
        label="Nome completo",
        widget=forms.TextInput(attrs={"autofocus": True, "placeholder": "Ana Silva"}),
    )
    email = forms.EmailField(
        label="Email",
        max_length=254,
        widget=forms.EmailInput(attrs={"placeholder": "ana@empresa.ao"}),
    )
    password1 = forms.CharField(
        label="Palavra-passe",
        strip=False,
        widget=forms.PasswordInput(attrs={"placeholder": "Mínimo 10 caracteres"}),
    )
    password2 = forms.CharField(
        label="Repetir palavra-passe",
        strip=False,
        widget=forms.PasswordInput(),
    )

    def clean_full_name(self):
        value = (self.cleaned_data.get("full_name") or "").strip()
        if not value:
            raise ValidationError("Indica o teu nome completo.")
        return value

    def clean_email(self):
        email = User.objects.normalize_email(
            (self.cleaned_data.get("email") or "").strip().lower()
        )
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("Já existe uma conta com este email.")
        return email

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise ValidationError("As palavras-passe não coincidem.")
        # Validadores do Django (tamanho, semelhança com o email, comuns).
        validate_password(password2, user=User(email=self.cleaned_data.get("email", "")))
        return password2
