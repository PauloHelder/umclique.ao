"""Formularios do editor por formularios de automacoes (PRD 7.2)."""

import json

from django import forms
from django.core.exceptions import ValidationError

from .models import WorkflowNode, WorkflowTrigger
from .services import ACTION_KEYS


class JSONConfigField(forms.CharField):
    widget = forms.Textarea(attrs={"rows": 4, "spellcheck": "false"})
    default_error_messages = {
        "invalid": "Introduz um objecto JSON valido (ex.: {\"field\": \"contact.source\"}).",
        "not_object": "A configuracao tem de ser um objecto JSON.",
    }

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("required", False)
        super().__init__(*args, **kwargs)

    def prepare_value(self, value):
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, indent=2)
        return value or ""

    def clean(self, value):
        text = (super().clean(value) or "").strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            raise ValidationError(
                self.error_messages["invalid"], code="invalid"
            ) from None
        if not isinstance(parsed, dict):
            raise ValidationError(self.error_messages["not_object"], code="not_object")
        return parsed


class WorkflowForm(forms.Form):
    name = forms.CharField(label="Nome", max_length=120, strip=True)
    description = forms.CharField(
        label="Descricao",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    trigger_event_type = forms.ChoiceField(
        label="Disparador", choices=WorkflowTrigger.EventType.choices
    )
    trigger_config = JSONConfigField(
        label="Filtros do disparador (JSON)",
        help_text=(
            "Opcional. Ex.: {\"channel_id\": 1} ou {\"entity_type\": \"lead\"}. "
            "Deixa vazio para todos os eventos deste tipo."
        ),
    )
    max_executions_per_day = forms.IntegerField(
        label="Limite diario de execucoes", min_value=1, initial=1000
    )

    def __init__(self, *args, workflow=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.workflow = workflow
        if workflow is not None and not self.is_bound:
            trigger = workflow.triggers.order_by("id").first()
            self.initial.update(
                name=workflow.name,
                description=workflow.description,
                trigger_event_type=(
                    trigger.event_type if trigger else WorkflowTrigger.EventType.MESSAGE_RECEIVED
                ),
                trigger_config=trigger.config if trigger else {},
                max_executions_per_day=workflow.max_executions_per_day,
            )


class NodeForm(forms.Form):
    node_type = forms.ChoiceField(
        label="Tipo de no",
        choices=[
            (WorkflowNode.NodeType.CONDITION, "Condicao"),
            (WorkflowNode.NodeType.ACTION, "Accao"),
        ],
    )
    name = forms.CharField(label="Nome do no", max_length=80, strip=True)
    config = JSONConfigField(
        label="Configuracao (JSON)",
        help_text=(
            "Condicao: {\"field\": \"contact.source\", \"operator\": \"equals\", "
            "\"value\": \"whatsapp\"}. Accao: {\"action\": \"create_task\", "
            "\"title\": \"Seguimento\"}. Accoes suportadas: " + ", ".join(ACTION_KEYS)
        ),
    )

    def clean(self):
        cleaned = super().clean()
        if (
            cleaned.get("node_type") == WorkflowNode.NodeType.ACTION
            and "config" in cleaned
            and cleaned["config"].get("action") not in ACTION_KEYS
        ):
            self.add_error(
                "config",
                "Accao invalida. Usa uma de: " + ", ".join(ACTION_KEYS),
            )
        return cleaned
