from decimal import Decimal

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


PLAN_FEATURE_FIELDS = [
    ("whatsapp", "WhatsApp"),
    ("appointments", "Marcações"),
    ("marketing", "Marketing"),
    ("ai", "IA conversacional"),
    ("advanced_reports", "Relatórios avançados"),
    ("custom_integrations", "Integrações personalizadas"),
]
PLAN_LIMIT_FIELDS = [
    ("users", "Utilizadores"),
    ("channels", "Canais"),
    ("contacts", "Contactos"),
    ("conversations_monthly", "Conversas por mês"),
    ("automations", "Automações"),
    ("ai_agents", "Agentes de IA"),
    ("ai_tokens", "Tokens de IA por mês"),
]


class PlatformPlanEditForm(forms.Form):
    """Edição completa de um plano (preços, teste, limites e funcionalidades).

    Campos de limites/funcionalidades desconhecidos no formulário são preservados
    tal como estão no plano (não são apagados por esta edição).
    """

    name = forms.CharField(label="Nome", max_length=100)
    description = forms.CharField(
        label="Descrição",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    price_monthly = forms.DecimalField(
        label="Preço mensal",
        min_value=Decimal(0),
        max_digits=10,
        decimal_places=2,
    )
    price_annual = forms.DecimalField(
        label="Preço anual",
        min_value=Decimal(0),
        max_digits=10,
        decimal_places=2,
    )
    currency = forms.CharField(label="Moeda", max_length=3, min_length=3, initial="AOA")
    trial_days = forms.IntegerField(label="Dias de teste grátis", min_value=0)
    is_active = forms.BooleanField(label="Plano activo", required=False)
    is_public = forms.BooleanField(
        label="Plano público (visível no registo/upgrade)",
        required=False,
    )

    def __init__(self, *args, plan=None, **kwargs):
        self.plan = plan
        super().__init__(*args, **kwargs)
        for key, label in PLAN_LIMIT_FIELDS:
            self.fields[f"limit_{key}"] = forms.IntegerField(
                label=label,
                required=False,
                min_value=0,
                help_text="Vazio = sem limite.",
            )
        for key, label in PLAN_FEATURE_FIELDS:
            self.fields[f"feature_{key}"] = forms.BooleanField(label=label, required=False)
        if plan is not None and not self.is_bound:
            self.initial.update(
                {
                    "name": plan.name,
                    "description": plan.description,
                    "price_monthly": plan.price_monthly,
                    "price_annual": plan.price_annual,
                    "currency": plan.currency,
                    "trial_days": plan.trial_days,
                    "is_active": plan.is_active,
                    "is_public": plan.is_public,
                }
            )
            limits = plan.limits or {}
            for key, _label in PLAN_LIMIT_FIELDS:
                if key in limits:
                    self.initial[f"limit_{key}"] = limits[key]
            features = plan.features or {}
            for key, _label in PLAN_FEATURE_FIELDS:
                self.initial[f"feature_{key}"] = bool(features.get(key))

    def clean_currency(self):
        value = str(self.cleaned_data.get("currency") or "").strip().upper()
        if len(value) != 3 or not value.isalpha():
            raise forms.ValidationError("A moeda deve ser um código ISO de três letras.")
        return value

    def clean(self):
        cleaned = super().clean()
        limits = dict(self.plan.limits or {}) if self.plan is not None else {}
        for key, _label in PLAN_LIMIT_FIELDS:
            value = cleaned.get(f"limit_{key}")
            if value is None:
                limits.pop(key, None)
            else:
                limits[key] = value
        features = dict(self.plan.features or {}) if self.plan is not None else {}
        for key, _label in PLAN_FEATURE_FIELDS:
            features[key] = bool(cleaned.get(f"feature_{key}"))
        cleaned["limits"] = limits
        cleaned["features"] = features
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
