"""Formulários de autenticação."""
from django import forms
from django.contrib.auth.forms import AuthenticationForm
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
