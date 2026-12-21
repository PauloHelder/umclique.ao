"""Utilizador global (DATABASE_DESIGN.md §3).

É global — não pertence a um tenant. A relação com as organizações é feita por
`Membership` (um utilizador pode pertencer a várias organizações — PRD Módulo 02).
"""
from uuid import uuid4

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TimestampedModel

from .managers import UserManager


class User(TimestampedModel, AbstractBaseUser):
    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    # Único. A restrição `accounts_user_email_uniq` (Lower("email")) garante que não
    # existem contas que diferem só em maiúsculas/minúsculas.
    email = models.EmailField(max_length=254, unique=True)  # login principal
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, blank=True, null=True)  # E.164
    is_platform_admin = models.BooleanField(default=False)  # superadministrador (PRD 3.1)
    is_customer_success_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    email_verified_at = models.DateTimeField(blank=True, null=True)
    last_login_at = models.DateTimeField(blank=True, null=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["email"]
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_uniq"),
        ]

    def __str__(self) -> str:
        return self.email

    def get_full_name(self) -> str:
        return self.full_name

    def get_short_name(self) -> str:
        return self.full_name.split(" ")[0] if self.full_name else self.email

    # Permissões no formato da matriz (`modulo.accao` — PERMISSIONS_MATRIX.md §4).
    # Resolvidas sempre no tenant activo do contexto; superadministrador passa sempre.
    def has_perm(self, perm: str, obj=None) -> bool:
        from apps.organizations.permissions import has_permission

        return has_permission(self, perm)

    def get_all_permissions(self, obj=None) -> set[str]:
        from apps.organizations.permissions import permission_keys_for_user

        return permission_keys_for_user(self)

    def has_module_perms(self, app_label: str) -> bool:
        return any(key.split(".", 1)[0] == app_label for key in self.get_all_permissions())
