"""Validação e limpeza dos valores dos campos personalizados (DATABASE_DESIGN.md §4)."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils.dateparse import parse_date

from .models import ContactField


def active_fields() -> list[ContactField]:
    """Definições activas no tenant activo, pela ordem do formulário."""
    return list(ContactField.objects.filter(is_active=True).order_by("position", "id"))


def _is_empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value == []


def clean_value(field: ContactField, value):
    """Valida e converte um valor conforme o tipo do campo. Levanta `ValidationError`."""
    if field.field_type == ContactField.FieldType.BOOLEAN:
        if value in (None, ""):
            value = False
        elif isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in ("1", "true", "on", "sim"):
                value = True
            elif lowered in ("0", "false", "off", "nao", "não"):
                value = False
            else:
                raise ValidationError("Indica Sim ou Não.")
        else:
            value = bool(value)
        if field.is_required and not value:
            raise ValidationError("Este campo é obrigatório.")
        return value

    if _is_empty(value):
        if field.is_required:
            raise ValidationError("Este campo é obrigatório.")
        return None

    field_type = field.field_type

    if field_type == ContactField.FieldType.TEXT:
        return str(value).strip()

    if field_type == ContactField.FieldType.NUMBER:
        try:
            number = Decimal(str(value).replace(",", ".").strip())
        except (InvalidOperation, ValueError):
            raise ValidationError("Indica um número válido.") from None
        if not number.is_finite():
            raise ValidationError("Indica um número válido.")
        return float(number)

    if field_type == ContactField.FieldType.DATE:
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        parsed = parse_date(str(value).strip())
        if parsed is None:
            raise ValidationError("Indica uma data válida (AAAA-MM-DD).")
        return parsed.isoformat()

    if field_type == ContactField.FieldType.SELECT:
        chosen = str(value).strip()
        if chosen not in field.options:
            raise ValidationError("Escolhe uma das opções disponíveis.")
        return chosen

    if field_type == ContactField.FieldType.MULTISELECT:
        values = value if isinstance(value, (list, tuple)) else [value]
        chosen = [str(item).strip() for item in values if str(item).strip()]
        invalid = [item for item in chosen if item not in field.options]
        if invalid:
            raise ValidationError("Escolhe apenas opções disponíveis.")
        if field.is_required and not chosen:
            raise ValidationError("Este campo é obrigatório.")
        return chosen

    if field_type == ContactField.FieldType.URL:
        url = str(value).strip()
        URLValidator()(url)
        return url

    return str(value).strip()


def clean_values(
    fields: list[ContactField], raw: dict, *, base: dict | None = None
) -> tuple[dict, dict[str, str]]:
    """Valida os valores dos campos activos.

    Devolve `(valores_finais, erros_por_key)`. Valores de campos inactivos que já
    estivessem em `base` são preservados (não se apaga histórico).
    """
    values = dict(base or {})
    errors: dict[str, str] = {}
    for field in fields:
        try:
            cleaned = clean_value(field, raw.get(field.key))
        except ValidationError as exc:
            errors[field.key] = " ".join(exc.messages)
            continue
        if cleaned is None:
            values.pop(field.key, None)
        else:
            values[field.key] = cleaned
    return values, errors
