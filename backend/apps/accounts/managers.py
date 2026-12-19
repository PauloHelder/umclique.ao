"""Gestor do utilizador: criação por email com password com hash."""
from django.contrib.auth.base_user import BaseUserManager


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra_fields):
        if not email:
            raise ValueError("O email é obrigatório.")
        user = self.model(email=self.normalize_email(email.strip().lower()), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_platform_admin", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str | None = None, **extra_fields):
        """Superadministrador da plataforma (PRD 3.1) — `manage.py createsuperuser`."""
        extra_fields.setdefault("is_platform_admin", True)
        if extra_fields.get("is_platform_admin") is not True:
            raise ValueError("O superutilizador tem de ter is_platform_admin=True.")
        return self._create_user(email, password, **extra_fields)

    def get_by_natural_key(self, username: str):
        # Os emails são guardados em minúsculas; o login não distingue maiúsculas.
        return self.get(email__iexact=self.normalize_email(username.strip()))
