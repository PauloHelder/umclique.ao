"""Registo de conta e verificação de email (PRD Módulo 02 — «Registo»/«Verificação de email»).

O registo cria apenas a conta global do utilizador — sem organização. A ligação à
organização acontece depois (autocadastro em `organizations:create` ou convite de um
membro da equipa).
"""
import logging

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from .models import User

logger = logging.getLogger(__name__)


@transaction.atomic
def create_account(*, email: str, full_name: str, password: str) -> User:
    """Cria uma conta global (sem organização). Lança `ValidationError` se o email existir."""
    email = User.objects.normalize_email((email or "").strip().lower())
    full_name = (full_name or "").strip()
    if not email:
        raise ValidationError("O email é obrigatório.")
    if not full_name:
        raise ValidationError("O nome completo é obrigatório.")
    if User.objects.filter(email__iexact=email).exists():
        raise ValidationError("Já existe uma conta com este email.")
    return User.objects.create_user(
        email=email, full_name=full_name, password=password
    )


def send_verification_email(*, user: User, request) -> bool:
    """Envia o link de confirmação de email. Best-effort: falha de email não quebra o registo."""
    uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    link = request.build_absolute_uri(
        reverse("accounts:verify_email", kwargs={"uidb64": uidb64, "token": token})
    )
    body = render_to_string(
        "authentication/emails/email_verification_email.txt",
        {"user": user, "link": link},
    )
    try:
        send_mail(
            subject="Confirma o teu email — umclique",
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
        )
        return True
    except Exception:
        # Um SMTP em baixo não pode impedir o registo — fica registado para investigação.
        logger.warning(
            "Não foi possível enviar o email de verificação a %s", user.email, exc_info=True
        )
        return False


def verify_email(*, uidb64: str, token: str) -> User | None:
    """Confirma o email com o token enviado. Devolve o utilizador ou `None` (link inválido)."""
    try:
        pk = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=pk, is_active=True)
    except (ValueError, TypeError, OverflowError, User.DoesNotExist):
        return None
    if not default_token_generator.check_token(user, token):
        return None
    if user.email_verified_at is None:
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at", "updated_at"])
    return user
