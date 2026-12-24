"""Formulários da interface do Unified Inbox."""

from django import forms

from apps.crm.models import ContactTag

from .models import Conversation


class ReplyForm(forms.Form):
    body = forms.CharField(
        label="Mensagem",
        max_length=4096,
        widget=forms.Textarea(
            attrs={
                "rows": 2,
                "placeholder": "Escreve a resposta ao contacto…",
                "maxlength": 4096,
                # Estilo "barra de conversa": sem borda própria dentro do contentor.
                "class": "flex-1 border-0 bg-transparent px-0 py-1 text-sm focus:ring-0",
            }
        ),
    )


class InternalNoteForm(forms.Form):
    body = forms.CharField(
        label="Nota interna",
        max_length=5000,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Nota visível apenas à equipa…",
                "maxlength": 5000,
            }
        ),
    )


class AssignForm(forms.Form):
    assigned_to = forms.ModelChoiceField(
        label="Responsável",
        queryset=None,
        required=False,
        empty_label="Sem responsável",
    )

    def __init__(self, *args, members, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to"].queryset = members


class TransferForm(forms.Form):
    to_user = forms.ModelChoiceField(
        label="Transferir para",
        queryset=None,
        required=True,
        empty_label="Escolhe um membro…",
    )

    def __init__(self, *args, members, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["to_user"].queryset = members


class LabelsForm(forms.Form):
    tags = forms.ModelMultipleChoiceField(
        label="Etiquetas",
        queryset=ContactTag.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tags"].queryset = ContactTag.objects.order_by("name")


class StatusForm(forms.Form):
    status = forms.ChoiceField(
        label="Estado",
        choices=Conversation.Status.choices,
    )
