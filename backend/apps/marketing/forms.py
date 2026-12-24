"""Formularios de gestao de marketing para a interface web."""

import json

from django import forms

from apps.crm.models import Contact
from apps.whatsapp.models import Channel

from .models import ContentItem, MarketingList, Segment


class MarketingListForm(forms.Form):
    name = forms.CharField(label="Nome", max_length=120)
    description = forms.CharField(label="Descricao", required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)


class SegmentForm(forms.Form):
    name = forms.CharField(label="Nome", max_length=120)
    description = forms.CharField(label="Descricao", required=False, widget=forms.Textarea(attrs={"rows": 2}))
    filters_json = forms.CharField(
        label="Filtros JSON",
        required=False,
        initial="{}",
        widget=forms.Textarea(attrs={"rows": 5, "spellcheck": "false"}),
        help_text='Exemplo: {"status": "customer", "has_email": true}',
    )

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)

    def clean_filters_json(self):
        raw = self.cleaned_data.get("filters_json") or "{}"
        try:
            filters = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError("Os filtros têm de ser JSON válido.") from exc
        if not isinstance(filters, dict):
            raise forms.ValidationError("Os filtros têm de ser um objecto JSON.")
        return filters


class CampaignForm(forms.Form):
    name = forms.CharField(label="Nome da campanha", max_length=120)
    channel = forms.ChoiceField(label="Canal", choices=(("whatsapp", "WhatsApp"), ("email", "Email")))
    marketing_list = forms.ModelChoiceField(label="Lista", queryset=MarketingList.objects.none(), required=False)
    segment = forms.ModelChoiceField(label="Segmento", queryset=Segment.objects.none(), required=False)
    whatsapp_channel = forms.ModelChoiceField(label="Canal WhatsApp", queryset=Channel.objects.none(), required=False)
    subject = forms.CharField(label="Assunto (email)", max_length=200, required=False)
    template_name = forms.CharField(label="Template WhatsApp aprovado", max_length=120, required=False)
    template_language = forms.CharField(label="Idioma do template", max_length=10, required=False, initial="pt")
    content = forms.CharField(label="Conteudo", widget=forms.Textarea(attrs={"rows": 5}))
    scheduled_at = forms.DateTimeField(
        label="Agendar para",
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
    )

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        if tenant is not None:
            self.fields["marketing_list"].queryset = MarketingList.objects.filter(tenant=tenant, is_active=True)
            self.fields["segment"].queryset = Segment.objects.filter(tenant=tenant, is_active=True)
            self.fields["whatsapp_channel"].queryset = Channel.objects.filter(
                tenant=tenant, type=Channel.Type.WHATSAPP, is_active=True
            ).order_by("name")
        self.fields["whatsapp_channel"].required = False

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("marketing_list") and not cleaned.get("segment"):
            raise forms.ValidationError("Selecciona uma lista ou um segmento.")
        if cleaned.get("channel") == "whatsapp" and not cleaned.get("whatsapp_channel"):
            # Em desenvolvimento/testes pode usar o provider explicitamente simulado.
            from django.conf import settings

            if not getattr(settings, "MARKETING_CAMPAIGN_SIMULATE", False):
                self.add_error("whatsapp_channel", "Selecciona um canal WhatsApp.")
        return cleaned


class ContentItemForm(forms.Form):
    title = forms.CharField(label="Titulo", max_length=200)
    body = forms.CharField(label="Conteudo", required=False, widget=forms.Textarea(attrs={"rows": 5}))
    channel = forms.CharField(label="Canal", max_length=30, initial="whatsapp")
    status = forms.ChoiceField(label="Estado", choices=ContentItem.Status.choices, initial=ContentItem.Status.IDEA)
    scheduled_for = forms.DateTimeField(
        label="Data agendada",
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"],
    )

    def __init__(self, *args, tenant=None, **kwargs):
        # Aceita o `tenant` passado por `_TenantFormView` (sem campos por tenant).
        super().__init__(*args, **kwargs)


class ListMemberForm(forms.Form):
    marketing_list = forms.ModelChoiceField(label="Lista", queryset=MarketingList.objects.none())
    contact = forms.ModelChoiceField(label="Contacto", queryset=Contact.objects.none())

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        if tenant is not None:
            self.fields["marketing_list"].queryset = MarketingList.objects.filter(tenant=tenant, is_active=True)
            self.fields["contact"].queryset = Contact.objects.filter(
                tenant=tenant, is_active=True
            ).exclude(status=Contact.Status.ARCHIVED)


class ConsentForm(forms.Form):
    contact = forms.ModelChoiceField(label="Contacto", queryset=Contact.objects.none())
    channel = forms.ChoiceField(label="Canal", choices=(("whatsapp", "WhatsApp"), ("email", "Email")))
    status = forms.ChoiceField(label="Consentimento", choices=(
        ("opted_in", "Autorizou comunicacoes"),
        ("opted_out", "Cancelou comunicacoes"),
    ))

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        if tenant is not None:
            self.fields["contact"].queryset = Contact.objects.filter(tenant=tenant, is_active=True)
