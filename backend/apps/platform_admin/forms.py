from django import forms

from apps.billing.models import Plan, Subscription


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
