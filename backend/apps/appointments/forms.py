"""Formularios de Appointments & Scheduling (interface web por formularios)."""

from django import forms

from apps.accounts.models import User
from apps.crm.models import Contact
from apps.organizations.models import Membership

from .models import Availability, Professional, Service

DATETIME_INPUT_FORMATS = [
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%d/%m/%Y %H:%M",
]


def member_users(tenant):
    """Utilizadores com membership activa na organizacao (para ligar profissionais)."""
    ids = (
        Membership.objects.unscoped()
        .filter(organization__tenant_id=tenant.pk, status=Membership.Status.ACTIVE)
        .values_list("user_id", flat=True)
    )
    return User.objects.filter(pk__in=list(ids)).order_by("full_name", "email")


def _contacts(tenant):
    return (
        Contact.objects.unscoped()
        .filter(tenant=tenant, is_active=True)
        .exclude(status=Contact.Status.ARCHIVED)
        .order_by("first_name", "last_name", "id")
    )


def _professionals(tenant, *, only_active=False):
    queryset = Professional.objects.unscoped().filter(tenant=tenant)
    if only_active:
        queryset = queryset.filter(is_active=True)
    return queryset.order_by("full_name", "id")


def _services(tenant, *, only_active=False):
    queryset = Service.objects.unscoped().filter(tenant=tenant)
    if only_active:
        queryset = queryset.filter(is_active=True)
    return queryset.order_by("position", "name", "id")


class AppointmentForm(forms.Form):
    contact = forms.ModelChoiceField(label="Contacto", queryset=Contact.objects.none())
    professional = forms.ModelChoiceField(
        label="Profissional", queryset=Professional.objects.none()
    )
    service = forms.ModelChoiceField(label="Servico", queryset=Service.objects.none())
    start_at = forms.DateTimeField(
        label="Data e hora de inicio",
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
        ),
    )
    notes = forms.CharField(
        label="Notas administrativas",
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Notas administrativas. Nunca guardar dados clinicos.",
            }
        ),
        help_text="Notas administrativas (nunca dados clinicos).",
    )

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        if tenant is not None:
            self.fields["contact"].queryset = _contacts(tenant)
            self.fields["professional"].queryset = _professionals(tenant, only_active=True)
            self.fields["service"].queryset = _services(tenant, only_active=True)
        self.fields["contact"].empty_label = "Selecciona um contacto"
        self.fields["professional"].empty_label = "Selecciona um profissional"
        self.fields["service"].empty_label = "Selecciona um servico"

    def clean_notes(self):
        notes = (self.cleaned_data.get("notes") or "").strip()
        if len(notes) > 5000:
            raise forms.ValidationError("As notas sao demasiado longas.")
        return notes


class RescheduleForm(forms.Form):
    start_at = forms.DateTimeField(
        label="Nova data e hora",
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
        ),
    )
    professional = forms.ModelChoiceField(
        label="Profissional", queryset=Professional.objects.none(), required=False
    )
    service = forms.ModelChoiceField(
        label="Servico", queryset=Service.objects.none(), required=False
    )
    notes = forms.CharField(label="Notas administrativas", required=False)
    reason = forms.CharField(label="Motivo", required=False, max_length=255)

    def __init__(self, *args, tenant=None, appointment=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        if tenant is not None:
            self.fields["professional"].queryset = _professionals(tenant).order_by(
                "-is_active", "full_name", "id"
            )
            self.fields["service"].queryset = _services(tenant).order_by(
                "-is_active", "position", "name"
            )
        self.fields["professional"].empty_label = "Manter profissional"
        self.fields["service"].empty_label = "Manter servico"
        if appointment is not None and not self.is_bound:
            from django.utils import timezone

            local_start = timezone.localtime(appointment.start_at)
            self.initial.update(
                start_at=local_start.strftime("%Y-%m-%dT%H:%M"),
                professional=appointment.professional_id,
                service=appointment.service_id,
                notes=appointment.notes,
            )


class CancelAppointmentForm(forms.Form):
    reason = forms.CharField(label="Motivo do cancelamento", required=False, max_length=255)


class ServiceForm(forms.Form):
    name = forms.CharField(label="Nome", max_length=120)
    description = forms.CharField(
        label="Descricao", required=False, widget=forms.Textarea(attrs={"rows": 3})
    )
    duration_minutes = forms.IntegerField(
        label="Duracao (minutos)", min_value=1, max_value=1440, initial=30
    )
    price = forms.DecimalField(
        label="Preco (Kz)", min_value=0, max_digits=10, decimal_places=2, required=False
    )
    is_active = forms.BooleanField(label="Activo", required=False, initial=True)
    position = forms.IntegerField(label="Ordem", min_value=0, initial=0, required=False)

    def __init__(self, *args, service=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.service = service
        if service is not None and not self.is_bound:
            self.initial.update(
                name=service.name,
                description=service.description,
                duration_minutes=service.duration_minutes,
                price=service.price,
                is_active=service.is_active,
                position=service.position,
            )

    def clean_position(self):
        return self.cleaned_data.get("position") or 0


class ProfessionalForm(forms.Form):
    full_name = forms.CharField(label="Nome completo", max_length=120)
    specialty = forms.CharField(label="Especialidade", max_length=120, required=False)
    email = forms.EmailField(label="Email", required=False)
    phone = forms.CharField(label="Telefone", max_length=20, required=False)
    user = forms.ModelChoiceField(
        label="Utilizador da plataforma", queryset=User.objects.none(), required=False
    )
    is_active = forms.BooleanField(label="Activo", required=False, initial=True)

    def __init__(self, *args, tenant=None, professional=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.professional = professional
        if tenant is not None:
            self.fields["user"].queryset = member_users(tenant)
        self.fields["user"].empty_label = "Sem utilizador associado"
        if professional is not None and not self.is_bound:
            self.initial.update(
                full_name=professional.full_name,
                specialty=professional.specialty,
                email=professional.email,
                phone=professional.phone,
                user=professional.user_id,
                is_active=professional.is_active,
            )


class AvailabilityForm(forms.Form):
    professional = forms.ModelChoiceField(
        label="Profissional", queryset=Professional.objects.none()
    )
    weekday = forms.ChoiceField(label="Dia da semana", choices=Availability.Weekday.choices)
    start_time = forms.TimeField(
        label="Hora de inicio",
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        input_formats=["%H:%M", "%H:%M:%S"],
    )
    end_time = forms.TimeField(
        label="Hora de fim",
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        input_formats=["%H:%M", "%H:%M:%S"],
    )
    valid_from = forms.DateField(
        label="Valido de",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    valid_to = forms.DateField(
        label="Valido ate",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    is_active = forms.BooleanField(label="Activa", required=False, initial=True)

    def __init__(self, *args, tenant=None, availability=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.availability = availability
        if tenant is not None:
            self.fields["professional"].queryset = _professionals(tenant).order_by(
                "-is_active", "full_name", "id"
            )
        self.fields["professional"].empty_label = "Selecciona um profissional"
        if availability is not None and not self.is_bound:
            self.initial.update(
                professional=availability.professional_id,
                weekday=availability.weekday,
                start_time=availability.start_time.strftime("%H:%M"),
                end_time=availability.end_time.strftime("%H:%M"),
                valid_from=availability.valid_from,
                valid_to=availability.valid_to,
                is_active=availability.is_active,
            )

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_time")
        end = cleaned.get("end_time")
        if start and end and start >= end:
            self.add_error("end_time", "A hora de fim tem de ser posterior a hora de inicio.")
        valid_from = cleaned.get("valid_from")
        valid_to = cleaned.get("valid_to")
        if valid_from and valid_to and valid_from > valid_to:
            self.add_error("valid_to", "A data de inicio nao pode ser posterior a data de fim.")
        return cleaned
