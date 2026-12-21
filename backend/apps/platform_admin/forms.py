from django import forms

from apps.billing.models import Plan, Subscription
from apps.organizations.models import Organization
from apps.organizations.permissions import SYSTEM_ROLES


class PlatformUserCreateForm(forms.Form):
    """Criação de utilizadores pela plataforma (PRD Módulo 02 — gestão de utilizadores)."""

    email = forms.EmailField(
        label="Email",
        max_length=254,
        widget=forms.EmailInput(attrs={"autofocus": True, "placeholder": "ana@empresa.ao"}),
    )
    full_name = forms.CharField(
        max_length=120,
        label="Nome completo",
        widget=forms.TextInput(attrs={"placeholder": "Ana Silva"}),
    )
    password = forms.CharField(
        label="Palavra-passe",
        strip=False,
        help_text="Mínimo 10 caracteres, sem semelhança com o email.",
        widget=forms.PasswordInput(),
    )
    organization = forms.ModelChoiceField(
        label="Organização (opcional)",
        required=False,
        queryset=Organization._base_manager.none(),
        help_text="Se escolhida, o utilizador recebe acesso imediato a essa organização.",
    )
    role = forms.ChoiceField(
        label="Papel",
        required=False,
        choices=[("", "— sem organização —"), *SYSTEM_ROLES.items()],
        initial="agent",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["organization"].queryset = Organization._base_manager.filter(
            status=Organization.Status.ACTIVE
        ).order_by("legal_name")

    def clean(self):
        cleaned = super().clean()
        organization = cleaned.get("organization")
        if organization is not None and not cleaned.get("role"):
            cleaned["role"] = "agent"
        if organization is None:
            cleaned["role"] = ""
        return cleaned


class ManualSubscriptionActivationForm(forms.Form):
    plan = forms.ModelChoiceField(label="Plano", queryset=Plan.objects.none())
    billing_cycle = forms.ChoiceField(label="Ciclo", choices=Subscription.BillingCycle.choices)
    start_at = forms.DateTimeField(
        label="Início do período",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
    )
    end_at = forms.DateTimeField(
        label="Fim do período",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
    )
    notes = forms.CharField(label="Notas", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plan"].queryset = Plan.objects.filter(is_active=True).order_by("name")

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_at")
        end = cleaned.get("end_at")
        if start and end and end <= start:
            raise forms.ValidationError("O fim do período tem de ser posterior ao início.")
        return cleaned
