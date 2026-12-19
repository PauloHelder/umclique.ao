"""Tenant — a unidade de isolamento — e a base de todas as entidades organizacionais.

DATABASE_DESIGN.md §1: toda a tabela organizacional tem `tenant_id` obrigatório.
"""
from uuid import uuid4

from django.core.exceptions import NON_FIELD_ERRORS
from django.db import models

from apps.core.models import TimestampedModel

from .context import get_current_tenant
from .exceptions import TenantMismatch, TenantMissing
from .managers import TenantManager


class Tenant(TimestampedModel):
    """Entidade raiz do isolamento. Só é acedida fora do âmbito de tenant (plataforma)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Activo"
        SUSPENDED = "suspended", "Suspenso"
        PENDING = "pending", "Pendente"
        CANCELLED = "cancelled", "Cancelado"

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    name = models.CharField(max_length=120)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    suspended_reason = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self) -> str:
        return self.name


class TenantModel(TimestampedModel):
    """Base de toda a entidade pertencente a um tenant.

    - `objects` filtra por tenant activo e levanta erro se não houver tenant no contexto.
    - `save()`/`bulk_create()` recusam escritas sem tenant, noutro tenant ou que liguem
      entidades de tenants diferentes.
    """

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, editable=False, related_name="%(class)ss"
    )

    objects = TenantManager()

    class Meta:
        abstract = True

    def _assert_tenant_write(self, *, check_relations: bool = True) -> None:
        """Valida a escrita antes de chegar à base de dados."""
        model = self.__class__.__name__
        if self.tenant_id is None:
            raise TenantMissing(f"{model}: não é possível guardar sem tenant.")
        current = get_current_tenant()
        if current is not None and self.tenant_id != current.pk:
            raise TenantMismatch(
                f"{model}: tentativa de escrever no tenant {self.tenant_id} "
                f"com o tenant {current.pk} activo."
            )
        if check_relations:
            self._assert_related_tenants()

    def _assert_related_tenants(self) -> None:
        """Nenhuma FK para outra entidade organizacional pode apontar para outro tenant."""
        for field in self._meta.get_fields():
            is_tenant_fk = (
                isinstance(field, models.ForeignKey)
                and field.concrete
                and field.name != "tenant"
                and isinstance(field.related_model, type)
                and issubclass(field.related_model, TenantModel)
            )
            if not is_tenant_fk:
                continue
            related_id = getattr(self, field.attname)
            if related_id is None:
                continue
            related_tenant_id = (
                field.related_model._base_manager.filter(pk=related_id)
                .values_list("tenant_id", flat=True)
                .first()
            )
            if related_tenant_id is not None and related_tenant_id != self.tenant_id:
                raise TenantMismatch(
                    f"{self.__class__.__name__}.{field.name} pertence ao tenant "
                    f"{related_tenant_id}; o registo é do tenant {self.tenant_id}."
                )

    def save(self, *args, **kwargs):
        self._assert_tenant_write()
        super().save(*args, **kwargs)

    def _perform_unique_checks(self, unique_checks):
        """Campos `unique` de uma entidade organizacional (`public_id`, `nif`) são únicos em
        toda a plataforma — validar sem âmbito de tenant. As restrições compostas
        (`UniqueConstraint`) continuam a ser validadas dentro do tenant por `validate_constraints`."""
        errors = {}
        for model_class, unique_check in unique_checks:
            lookup_kwargs = {}
            for field_name in unique_check:
                field = self._meta.get_field(field_name)
                lookup_value = getattr(self, field.attname)
                if lookup_value is None or lookup_value == "":
                    lookup_kwargs = None
                    break
                if field.primary_key and not self._state.adding:
                    continue
                lookup_kwargs[field.name] = field.get_prep_value(lookup_value)
            if not lookup_kwargs:
                continue
            queryset = self._unscoped_for(model_class).filter(**lookup_kwargs)
            if not self._state.adding and self._get_pk_val(model_class._meta) is not None:
                queryset = queryset.exclude(pk=self._get_pk_val(model_class._meta))
            if queryset.exists():
                key = unique_check[0] if len(unique_check) == 1 else NON_FIELD_ERRORS
                errors.setdefault(key, []).append(
                    self.unique_error_message(model_class, unique_check)
                )
        return errors

    @staticmethod
    def _unscoped_for(model_class):
        manager = model_class._default_manager
        return manager.unscoped() if isinstance(manager, TenantManager) else manager.all()
