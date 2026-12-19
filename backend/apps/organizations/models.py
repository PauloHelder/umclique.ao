"""Organizações, memberships e papéis/permissões (DATABASE_DESIGN.md §3).

- `Organization` e `Membership` são entidades organizacionais (herdam de `TenantModel`).
- `Permission` é global. `Role` é do sistema (sem tenant) ou personalizado por organização —
  por isso não herda de `TenantModel`, que exige tenant obrigatório.
"""
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimestampedModel
from apps.tenants.exceptions import TenantMismatch
from apps.tenants.models import Tenant, TenantModel


class Permission(TimestampedModel):
    """Permissão global — seed estático a partir de `PERMISSIONS_MATRIX.md`."""

    class Action(models.TextChoices):
        VIEW = "view", "Consultar"
        CREATE = "create", "Criar"
        UPDATE = "update", "Editar"
        DELETE = "delete", "Eliminar"
        MANAGE = "manage", "Administrar"
        EXPORT = "export", "Exportar"

    key = models.CharField(max_length=80, unique=True)  # `modulo.accao`
    module = models.CharField(max_length=40)  # módulo PRD (01–13)
    action = models.CharField(max_length=20, choices=Action.choices)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["module", "key"]

    def __str__(self) -> str:
        return self.key


class Role(TimestampedModel):
    """Papel do sistema (global) ou personalizado por organização."""

    class Meta:
        ordering = ["is_system", "key"]
        constraints = [
            models.UniqueConstraint(
                fields=["key"], condition=Q(is_system=True), name="organizations_role_system_key"
            ),
            models.UniqueConstraint(
                fields=["organization", "key"],
                condition=Q(is_system=False),
                name="organizations_role_org_key",
            ),
            models.CheckConstraint(
                condition=(
                    Q(is_system=True, tenant__isnull=True, organization__isnull=True)
                    | Q(is_system=False, tenant__isnull=False, organization__isnull=False)
                ),
                name="organizations_role_scope_valid",
            ),
        ]

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, blank=True, null=True, related_name="roles"
    )
    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.CASCADE,
        blank=True,
        null=True,
        related_name="roles",
    )
    key = models.CharField(max_length=40)
    name = models.CharField(max_length=60)
    is_system = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    permissions = models.ManyToManyField(
        Permission, through="organizations.RolePermission", related_name="roles"
    )

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not self.is_system:
            if self.tenant_id is None or self.organization_id is None:
                raise TenantMismatch("Um papel personalizado precisa de tenant e organização.")
            if self.tenant_id != self._organization_tenant_id():
                raise TenantMismatch("O tenant do papel tem de coincidir com o da organização.")
        super().save(*args, **kwargs)

    def _organization_tenant_id(self):
        if self.organization_id is None:
            return None
        return (
            Organization._base_manager.filter(pk=self.organization_id)
            .values_list("tenant_id", flat=True)
            .first()
        )


class RolePermission(TimestampedModel):
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="role_permission_uniq"),
        ]

    def __str__(self) -> str:
        return f"{self.role.key}:{self.permission.key}"


class Organization(TenantModel):
    """Organização cliente — 1:1 com o tenant na v1 (PRD regra 1)."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        ACTIVE = "active", "Activa"
        SUSPENDED = "suspended", "Suspensa"
        CANCELLED = "cancelled", "Cancelada"

    class Segment(models.TextChoices):
        HEALTH = "health", "Saúde"
        EDUCATION = "education", "Educação"
        REAL_ESTATE = "real_estate", "Imobiliário"
        INSURANCE = "insurance", "Seguros"
        FINANCE = "finance", "Finanças"
        HOSPITALITY = "hospitality", "Hotelaria"
        OTHER = "other", "Outro"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, editable=False, related_name="organization"
    )
    legal_name = models.CharField(max_length=150)
    trading_name = models.CharField(max_length=150)
    nif = models.CharField(max_length=20, unique=True, blank=True, null=True)  # único quando presente
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)  # E.164
    address = models.CharField(max_length=255, blank=True)
    country = models.CharField(max_length=2, default="AO")  # ISO 3166
    segment = models.CharField(max_length=30, choices=Segment.choices, default=Segment.OTHER)
    website = models.URLField(blank=True, null=True)
    logo = models.FileField(upload_to="organizations/logos/", blank=True)  # storage S3 (TD-08)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    onboarded_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["legal_name"]
        indexes = [models.Index(fields=["status"]), models.Index(fields=["segment"])]

    def __str__(self) -> str:
        return self.trading_name or self.legal_name

    @property
    def status_variant(self) -> str:
        """Variante visual do estado (componente `status_badge`)."""
        return {
            self.Status.ACTIVE: "success",
            self.Status.SUSPENDED: "warning",
            self.Status.CANCELLED: "danger",
        }.get(self.status, "neutral")


class Membership(TenantModel):
    """Relação N:N entre utilizador e organização, com papel."""

    class Status(models.TextChoices):
        INVITED = "invited", "Convidado"
        ACTIVE = "active", "Activo"
        SUSPENDED = "suspended", "Suspenso"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="memberships")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INVITED)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="sent_invitations",
    )
    joined_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "user"], name="membership_org_user_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "organization"]),
            models.Index(fields=["user"]),
        ]

    def __str__(self) -> str:
        return f"{self.user} @ {self.organization}"
