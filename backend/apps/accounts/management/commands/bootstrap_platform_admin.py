"""Cria/promove o superadmin inicial sem repor uma password já definida."""

import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User


class Command(BaseCommand):
    help = "Cria ou promove o utilizador indicado nas variáveis DJANGO_SUPERUSER_*."

    @transaction.atomic
    def handle(self, *args, **options):
        email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "").strip().lower()
        if not email:
            raise CommandError("Define DJANGO_SUPERUSER_EMAIL para criar o superadmin.")

        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        full_name = (
            os.environ.get("DJANGO_SUPERUSER_FULL_NAME", "Superadmin").strip()
            or "Superadmin"
        )
        user = User.objects.filter(email__iexact=email).first()
        created = user is None

        if created:
            if not password:
                raise CommandError(
                    "DJANGO_SUPERUSER_PASSWORD é obrigatório ao criar uma conta nova."
                )
            user = User.objects.create_user(
                email=email,
                full_name=full_name,
                password=password,
                is_platform_admin=True,
                is_active=True,
            )
        else:
            changed_fields = []
            if not user.is_platform_admin:
                user.is_platform_admin = True
                changed_fields.append("is_platform_admin")

            # A password de bootstrap só preenche contas sem password utilizável.
            # Nunca substitui uma password que o superadmin possa ter alterado.
            if not user.has_usable_password() and not password:
                raise CommandError(
                    "DJANGO_SUPERUSER_PASSWORD é obrigatório para esta conta "
                    "porque ainda não tem uma password utilizável."
                )
            if password and not user.has_usable_password():
                user.set_password(password)
                changed_fields.append("password")

            if changed_fields:
                user.save(update_fields=[*changed_fields, "updated_at"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Superadmin {user.email} verificado (novo={created}, "
                f"activo={user.is_active})."
            )
        )
