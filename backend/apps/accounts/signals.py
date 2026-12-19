"""Sinais de autenticação."""
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.utils import timezone


@receiver(user_logged_in, dispatch_uid="accounts.update_last_login_at")
def update_last_login_at(sender, request, user=None, **kwargs) -> None:
    """O Django só regista `last_login` quando o modelo tem esse campo; o umclique usa
    `last_login_at` (DATABASE_DESIGN.md), por isso o registo é feito aqui."""
    if user is not None:
        user.last_login_at = timezone.now()
        user.save(update_fields=["last_login_at"])
