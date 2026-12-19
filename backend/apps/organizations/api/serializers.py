"""Contrato da API para organizações (API_SPECIFICATION.md §4.1)."""
import re

from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from apps.organizations.models import Organization
from apps.organizations.services import get_active_memberships

PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")


class OrganizationSerializer(serializers.ModelSerializer):
    # `nif` é único em toda a plataforma: a validação não pode ficar limitada ao tenant.
    nif = serializers.CharField(
        max_length=20,
        required=False,
        allow_null=True,
        allow_blank=True,
        validators=[UniqueValidator(queryset=Organization.objects.unscoped())],
    )
    trading_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    address = serializers.CharField(max_length=255, required=False, allow_blank=True)
    website = serializers.URLField(required=False, allow_null=True, allow_blank=True)

    class Meta:
        model = Organization
        fields = [
            "public_id",
            "legal_name",
            "trading_name",
            "nif",
            "email",
            "phone",
            "address",
            "country",
            "segment",
            "website",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["public_id", "status", "created_at", "updated_at"]

    def validate_trading_name(self, value):
        if value:
            return value
        if self.instance is not None:
            return self.instance.legal_name
        return self.initial_data.get("legal_name", "")

    def validate_nif(self, value):
        return value.strip() or None

    def validate_phone(self, value):
        value = value.replace(" ", "")
        if value and not PHONE_RE.match(value):
            raise serializers.ValidationError("Use o formato internacional, ex.: +244923456789.")
        return value

    def validate_country(self, value):
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", value):
            raise serializers.ValidationError("Use o código ISO de duas letras, ex.: AO.")
        return value


def user_organizations(user):
    """Organizações com membership activa do utilizador (consulta global)."""
    return (
        Organization.objects.unscoped()
        .filter(memberships__in=get_active_memberships(user))
        .distinct()
        .order_by("legal_name")
    )
