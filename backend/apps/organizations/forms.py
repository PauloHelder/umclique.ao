"""Formulários de organização e equipa (interface web)."""
import re

from django import forms

from apps.organizations.models import Organization
from apps.organizations.permissions import SYSTEM_ROLES

# Telefone normalizado E.164 (PRD 3.1)
PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")


class OrganizationForm(forms.ModelForm):
    """Autocadastro / dados da organização."""

    trading_name = forms.CharField(max_length=150, required=False, label="Nome comercial")
    # Sem esquema no input, assumir https (Django 5.2 deprecia a setting global).
    website = forms.URLField(required=False, assume_scheme="https", label="Website")

    class Meta:
        model = Organization
        fields = [
            "legal_name",
            "trading_name",
            "nif",
            "email",
            "phone",
            "address",
            "country",
            "segment",
            "website",
        ]
        labels = {
            "legal_name": "Razão social",
            "nif": "NIF",
            "email": "Email",
            "phone": "Telefone",
            "address": "Morada",
            "country": "País (código ISO)",
            "segment": "Sector",
            "website": "Website",
        }
        widgets = {
            "legal_name": forms.TextInput(attrs={"autofocus": True}),
            "country": forms.TextInput(attrs={"placeholder": "AO"}),
        }

    def clean_trading_name(self):
        return self.cleaned_data.get("trading_name") or self.cleaned_data.get("legal_name")

    def clean_nif(self):
        nif = (self.cleaned_data.get("nif") or "").strip()
        return nif or None

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").replace(" ", "")
        if phone and not PHONE_RE.match(phone):
            raise forms.ValidationError("Indica o telefone no formato internacional, ex.: +244923456789.")
        return phone

    def clean_country(self):
        country = self.cleaned_data.get("country", "").strip().upper()
        if not (len(country) == 2 and country.isalpha()):
            raise forms.ValidationError("Indica o país pelo código ISO de duas letras, ex.: AO.")
        return country


class MemberInviteForm(forms.Form):
    """Convite de um novo membro para a organização (PRD Módulo 02)."""

    email = forms.EmailField(
        label="Email",
        max_length=254,
        widget=forms.EmailInput(
            attrs={"autofocus": True, "placeholder": "colaborador@empresa.ao"}
        ),
    )
    full_name = forms.CharField(
        max_length=120,
        required=False,
        label="Nome completo",
        help_text="Obrigatório apenas se o email ainda não tiver conta.",
        widget=forms.TextInput(attrs={"placeholder": "Ana Silva"}),
    )
    role = forms.ChoiceField(label="Papel", choices=[])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [("", "Escolhe um papel"), *SYSTEM_ROLES.items()]
        self.fields["role"].initial = "agent"

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip().lower()

    def clean_full_name(self):
        return (self.cleaned_data.get("full_name") or "").strip()
