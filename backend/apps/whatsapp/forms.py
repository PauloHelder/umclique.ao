"""Formulário de criação/edição de canais WhatsApp (credenciais nunca reexibidas)."""

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError

from apps.crm.services import normalize_phone

from .models import WhatsAppAccount


class ChannelForm(forms.Form):
    name = forms.CharField(
        label="Nome do canal",
        max_length=80,
        widget=forms.TextInput(
            attrs={"autofocus": True, "placeholder": "Ex.: Atendimento principal"}
        ),
    )
    provider = forms.ChoiceField(
        label="Provedor",
        choices=WhatsAppAccount.Provider.choices,
        help_text="Meta WhatsApp Cloud API é o provedor oficial; Evolution API é self-hosted.",
    )
    phone_number_id = forms.CharField(
        label="Phone Number ID (Meta)",
        max_length=40,
        required=False,
        help_text="Identificador do número na Meta WhatsApp Cloud API.",
    )
    waba_id = forms.CharField(
        label="WABA ID (Meta)",
        max_length=40,
        required=False,
        help_text="WhatsApp Business Account ID (necessário para sincronizar templates).",
    )
    display_phone = forms.CharField(
        label="Número visível (E.164)",
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "+244923456789"}),
    )
    base_url = forms.CharField(
        label="URL da Evolution API",
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "https://evolution.exemplo.ao"}),
    )
    instance_name = forms.CharField(
        label="Instância (Evolution API)",
        max_length=60,
        required=False,
        help_text="Nome da instância na Evolution API.",
    )
    token = forms.CharField(
        label="Token de acesso",
        max_length=500,
        required=False,
        widget=forms.PasswordInput(
            render_value=False, attrs={"autocomplete": "new-password", "placeholder": "••••••••"}
        ),
        help_text="Guardado cifrado em base de dados; nunca é mostrado novamente.",
    )
    webhook_secret = forms.CharField(
        label="Segredo do webhook",
        max_length=255,
        required=False,
        widget=forms.PasswordInput(
            render_value=False, attrs={"autocomplete": "new-password", "placeholder": "••••••••"}
        ),
        help_text=(
            "Evolution API: token de webhook do canal. Meta: opcional "
            "(usa META_APP_SECRET por omissão)."
        ),
    )

    def __init__(self, *args, channel=None, **kwargs):
        self.channel = channel
        super().__init__(*args, **kwargs)
        self.account = None
        if channel is not None:
            self.account = getattr(channel, "whatsapp_account", None)
            if self.account is not None:
                self.fields["name"].initial = channel.name
                self.fields["provider"].initial = self.account.provider
                self.fields["phone_number_id"].initial = self.account.phone_number_id
                self.fields["waba_id"].initial = self.account.waba_id
                self.fields["display_phone"].initial = self.account.display_phone
                self.fields["base_url"].initial = self.account.base_url
                self.fields["instance_name"].initial = self.account.instance_name
            self.fields["token"].help_text = (
                "Deixa em branco para manter o token actual. "
                "Guardado cifrado em base de dados; nunca é mostrado."
            )
            self.fields[
                "webhook_secret"
            ].help_text = "Deixa em branco para manter o segredo actual."
        else:
            self.fields["token"].help_text = (
                "Guardado cifrado em base de dados. Pode usar META_ACCESS_TOKEN ou "
                "EVOLUTION_API_KEY do ambiente se não indicares aqui."
            )

    def clean_display_phone(self):
        value = (self.cleaned_data.get("display_phone") or "").strip()
        if not value:
            return ""
        try:
            return normalize_phone(value)
        except ValidationError as exc:
            raise forms.ValidationError(" ".join(exc.messages)) from None

    def clean_token(self):
        return (self.cleaned_data.get("token") or "").strip()

    def clean_webhook_secret(self):
        return (self.cleaned_data.get("webhook_secret") or "").strip()

    def clean(self):
        cleaned = super().clean()
        provider = cleaned.get("provider")
        if self.account is not None and provider and provider != self.account.provider:
            self.add_error("provider", "O provedor não pode ser alterado depois de criado o canal.")

        for field in ("phone_number_id", "waba_id", "instance_name"):
            if cleaned.get(field):
                cleaned[field] = cleaned[field].strip()
        base_url = (cleaned.get("base_url") or "").strip().rstrip("/")
        if base_url and not base_url.startswith(("http://", "https://")):
            self.add_error("base_url", "A URL tem de começar por http:// ou https://.")
        cleaned["base_url"] = base_url

        if provider == WhatsAppAccount.Provider.META_CLOUD:
            if not cleaned.get("phone_number_id"):
                self.add_error("phone_number_id", "Obrigatório para canais Meta.")
            if (
                not cleaned.get("token")
                and not self.account
                and not getattr(settings, "META_ACCESS_TOKEN", "")
            ):
                self.add_error("token", "O token de acesso Meta é obrigatório.")
        elif provider == WhatsAppAccount.Provider.EVOLUTION_API:
            if not base_url:
                self.add_error("base_url", "Obrigatório para a Evolution API.")
            if not cleaned.get("instance_name"):
                self.add_error("instance_name", "Obrigatório para a Evolution API.")
            if (
                not cleaned.get("token")
                and not self.account
                and not getattr(settings, "EVOLUTION_API_KEY", "")
            ):
                self.add_error("token", "O token da Evolution API é obrigatório.")
        if self.channel is None and not cleaned.get("name"):
            self.add_error("name", "O nome do canal é obrigatório.")
        return cleaned

    def channel_data(self) -> dict:
        cleaned = self.cleaned_data
        return {
            "name": cleaned["name"],
            "provider": cleaned["provider"],
            "phone_number_id": cleaned.get("phone_number_id") or "",
            "waba_id": cleaned.get("waba_id") or "",
            "display_phone": cleaned.get("display_phone") or "",
            "base_url": cleaned.get("base_url") or "",
            "instance_name": cleaned.get("instance_name") or "",
            "token": cleaned.get("token") or "",
            "webhook_secret": cleaned.get("webhook_secret") or "",
        }
