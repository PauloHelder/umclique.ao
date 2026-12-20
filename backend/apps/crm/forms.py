"""Formulários do CRM (interface web)."""

import re

from django import forms
from django.core.exceptions import ValidationError

from apps.accounts.models import User
from apps.organizations.models import Membership

from .custom_fields import active_fields, clean_values
from .models import Contact, ContactField, ContactTag, Lead, Task
from .services import normalize_phone

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
FIELD_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


def member_users(organization):
    """Utilizadores com membership activa na organização (para responsáveis)."""
    ids = Membership.objects.filter(
        organization=organization, status=Membership.Status.ACTIVE
    ).values_list("user_id", flat=True)
    return User.objects.filter(pk__in=list(ids)).order_by("full_name", "email")


def _custom_field_form_field(definition: ContactField):
    label = definition.label + (" *" if definition.is_required else "")
    required = definition.is_required
    field_type = definition.field_type
    if field_type == ContactField.FieldType.NUMBER:
        return forms.FloatField(label=label, required=required)
    if field_type == ContactField.FieldType.DATE:
        return forms.DateField(
            label=label,
            required=required,
            widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            input_formats=["%Y-%m-%d"],
        )
    if field_type == ContactField.FieldType.SELECT:
        choices = [("", "—")] + [(option, option) for option in definition.options]
        return forms.ChoiceField(label=label, required=required, choices=choices)
    if field_type == ContactField.FieldType.MULTISELECT:
        choices = [(option, option) for option in definition.options]
        return forms.MultipleChoiceField(
            label=label,
            required=required,
            choices=choices,
            widget=forms.SelectMultiple,
        )
    if field_type == ContactField.FieldType.BOOLEAN:
        return forms.BooleanField(
            label=label,
            required=required,
            error_messages={"required": "Este campo é obrigatório."},
        )
    if field_type == ContactField.FieldType.URL:
        return forms.URLField(label=label, required=required, assume_scheme="https")
    return forms.CharField(label=label, required=required, max_length=500)


class ContactForm(forms.ModelForm):
    owner = forms.ModelChoiceField(
        queryset=User.objects.none(), required=False, label="Responsável"
    )
    tags = forms.ModelMultipleChoiceField(
        queryset=ContactTag.objects.all(),
        required=False,
        label="Etiquetas",
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Contact
        fields = [
            "first_name",
            "last_name",
            "phone",
            "email",
            "company",
            "source",
            "category",
            "status",
            "owner",
            "tags",
        ]
        labels = {
            "first_name": "Nome",
            "last_name": "Apelido",
            "phone": "Telefone",
            "email": "Email",
            "company": "Empresa",
            "source": "Origem",
            "category": "Categoria",
            "status": "Estado",
            "tags": "Etiquetas",
        }
        widgets = {
            "first_name": forms.TextInput(attrs={"autofocus": True}),
            "phone": forms.TextInput(attrs={"placeholder": "+244923456789"}),
        }

    def __init__(
        self, *args, organization=None, user=None, membership=None, members=None, **kwargs
    ):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.user = user
        self.membership = membership
        self.fields["owner"].queryset = (
            members if members is not None else member_users(organization)
        )
        self.fields["tags"].queryset = ContactTag.objects.all()

        self.custom_field_definitions = active_fields()
        stored = self.instance.custom_fields if self.instance and self.instance.pk else {}
        for definition in self.custom_field_definitions:
            name = f"cf_{definition.key}"
            self.fields[name] = _custom_field_form_field(definition)
            if definition.key in stored:
                value = stored[definition.key]
                if definition.field_type == ContactField.FieldType.MULTISELECT:
                    value = list(value or [])
                self.fields[name].initial = value
        self.cleaned_custom_fields = dict(stored) if self.instance and self.instance.pk else {}

    def clean_phone(self):
        raw = self.cleaned_data.get("phone", "")
        country = getattr(self.organization, "country", "AO")
        try:
            phone = normalize_phone(raw, country=country)
        except ValidationError as exc:
            raise forms.ValidationError(" ".join(exc.messages)) from None
        if phone:
            qs = Contact.objects.filter(phone=phone)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError(
                    "Já existe um contacto com este telefone na organização."
                )
        return phone

    def clean(self):
        cleaned = super().clean()
        raw_values = {
            definition.key: cleaned.get(f"cf_{definition.key}")
            for definition in self.custom_field_definitions
        }
        base = self.instance.custom_fields if self.instance and self.instance.pk else None
        values, errors = clean_values(self.custom_field_definitions, raw_values, base=base)
        for key, message in errors.items():
            self.add_error(f"cf_{key}", message)
        self.cleaned_custom_fields = values
        return cleaned

    def model_fields(self) -> dict:
        return {
            name: self.cleaned_data[name]
            for name in (
                "first_name",
                "last_name",
                "phone",
                "email",
                "company",
                "source",
                "category",
                "status",
                "owner",
            )
        }


class LeadForm(forms.ModelForm):
    owner = forms.ModelChoiceField(
        queryset=User.objects.none(), required=False, label="Responsável"
    )
    contact = forms.ModelChoiceField(
        queryset=Contact.objects.none(), required=False, label="Contacto"
    )

    class Meta:
        model = Lead
        fields = [
            "title",
            "contact",
            "origin",
            "interest_level",
            "priority",
            "status",
            "owner",
            "estimated_value",
            "lost_reason",
        ]
        labels = {
            "title": "Título",
            "contact": "Contacto",
            "origin": "Origem",
            "interest_level": "Nível de interesse",
            "priority": "Prioridade",
            "status": "Estado",
            "owner": "Responsável",
            "estimated_value": "Valor estimado",
            "lost_reason": "Motivo de perda",
        }
        widgets = {"title": forms.TextInput(attrs={"autofocus": True})}

    def __init__(self, *args, organization=None, contacts=None, members=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["owner"].queryset = (
            members if members is not None else member_users(organization)
        )
        if contacts is not None:
            self.fields["contact"].queryset = contacts

    def clean(self):
        cleaned = super().clean()
        if (
            cleaned.get("status") == Lead.Status.LOST
            and not (cleaned.get("lost_reason") or "").strip()
        ):
            self.add_error("lost_reason", "Indica o motivo de perda.")
        value = cleaned.get("estimated_value")
        if value is not None and value < 0:
            self.add_error("estimated_value", "O valor estimado não pode ser negativo.")
        return cleaned


class TaskForm(forms.ModelForm):
    assignee = forms.ModelChoiceField(
        queryset=User.objects.none(), required=False, label="Responsável"
    )
    contact = forms.ModelChoiceField(
        queryset=Contact.objects.none(), required=False, label="Contacto"
    )

    class Meta:
        model = Task
        fields = ["title", "description", "priority", "status", "assignee", "contact", "due_at"]
        labels = {
            "title": "Título",
            "description": "Descrição",
            "priority": "Prioridade",
            "status": "Estado",
            "assignee": "Responsável",
            "contact": "Contacto",
            "due_at": "Prazo",
        }
        widgets = {
            "title": forms.TextInput(attrs={"autofocus": True}),
            "description": forms.Textarea(attrs={"rows": 4}),
            "due_at": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
        }

    def __init__(self, *args, organization=None, contacts=None, members=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignee"].queryset = (
            members if members is not None else member_users(organization)
        )
        if contacts is not None:
            self.fields["contact"].queryset = contacts
        self.fields["due_at"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"]


class ContactTagForm(forms.ModelForm):
    color = forms.CharField(
        label="Cor",
        max_length=7,
        initial="#174d43",
        widget=forms.TextInput(attrs={"type": "color"}),
    )

    class Meta:
        model = ContactTag
        fields = ["name", "color"]
        labels = {"name": "Nome"}

    def clean_color(self):
        color = self.cleaned_data.get("color", "").strip()
        if not HEX_COLOR_RE.match(color):
            raise forms.ValidationError("Indica uma cor hexadecimal, ex.: #174d43.")
        return color


class ContactFieldForm(forms.ModelForm):
    options_text = forms.CharField(
        label="Opções",
        required=False,
        help_text="Para listas: opções separadas por vírgula.",
    )

    class Meta:
        model = ContactField
        fields = ["key", "label", "field_type", "is_required", "position", "is_active"]
        labels = {
            "key": "Chave (slug)",
            "label": "Rótulo",
            "field_type": "Tipo",
            "is_required": "Obrigatório",
            "position": "Ordem",
            "is_active": "Activo",
        }
        widgets = {"key": forms.TextInput(attrs={"placeholder": "ex.: numero_processo"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["options_text"].initial = ", ".join(self.instance.options or [])
        self.cleaned_options = list(self.instance.options or []) if self.instance.pk else []

    def clean_key(self):
        key = (self.cleaned_data.get("key") or "").strip().lower()
        if not FIELD_KEY_RE.match(key):
            raise forms.ValidationError(
                "Usa apenas minúsculas, números e underscore (começa por letra)."
            )
        qs = ContactField.objects.filter(key=key)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Já existe um campo personalizado com esta chave.")
        return key

    def clean(self):
        cleaned = super().clean()
        field_type = cleaned.get("field_type")
        raw_options = cleaned.get("options_text", "")
        options = []
        for part in raw_options.split(","):
            option = part.strip()
            if option and option not in options:
                options.append(option)
        if field_type in (
            ContactField.FieldType.SELECT,
            ContactField.FieldType.MULTISELECT,
        ):
            if not options:
                self.add_error("options_text", "Indica pelo menos uma opção.")
        else:
            options = []
        self.cleaned_options = options
        return cleaned


class ContactImportForm(forms.Form):
    file = forms.FileField(
        label="Ficheiro CSV",
        help_text=(
            "UTF-8, até 2 MB. Colunas: first_name (obrigatória), last_name, phone, email, "
            "company, source, category, status, tags (separadas por ;). "
            "Contactos com telefone já existente são ignorados."
        ),
    )

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > 2 * 1024 * 1024:
            raise forms.ValidationError("O ficheiro não pode exceder 2 MB.")
        if not upload.name.lower().endswith(".csv"):
            raise forms.ValidationError("Envia um ficheiro .csv.")
        return upload


class NoteForm(forms.Form):
    text = forms.CharField(
        label="Nota interna",
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Escreve uma nota…"}),
    )
