"""Formularios internos de Customer Success."""

import json

from django import forms

from apps.organizations.models import Organization

from .models import (
    ImplementationProject,
    InternalTask,
    ServiceContract,
    ServiceOffering,
    SupportTicket,
)


class ServiceOfferingForm(forms.Form):
    name = forms.CharField(label="Nome", max_length=120)
    service_type = forms.CharField(label="Tipo de serviço", max_length=40, initial="consulting")
    description = forms.CharField(label="Descrição", required=False, widget=forms.Textarea(attrs={"rows": 2}))


class ContractForm(forms.Form):
    client_organization = forms.ModelChoiceField(
        label="Organização cliente", queryset=Organization._base_manager.all()
    )
    service_offering = forms.ModelChoiceField(
        label="Serviço", queryset=ServiceOffering.objects.all(), required=False
    )
    contract_number = forms.CharField(label="Número do contrato", max_length=30)
    service_type = forms.CharField(label="Tipo", max_length=40, initial="implementation")
    status = forms.ChoiceField(label="Estado", choices=ServiceContract.Status.choices)
    start_date = forms.DateField(label="Data de início", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(label="Data de fim", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    value_monthly = forms.DecimalField(label="Valor mensal", min_value=0, decimal_places=2, max_digits=10, required=False)
    value_once = forms.DecimalField(label="Valor único", min_value=0, decimal_places=2, max_digits=10, required=False)
    sla_json = forms.CharField(label="SLA JSON", required=False, initial="{}", widget=forms.Textarea(attrs={"rows": 3}))
    notes = forms.CharField(label="Notas", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def clean_sla_json(self):
        raw = self.cleaned_data.get("sla_json") or "{}"
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError("O SLA tem de ser JSON válido.") from exc
        if not isinstance(data, dict):
            raise forms.ValidationError("O SLA tem de ser um objecto JSON.")
        return data


class ProjectForm(forms.Form):
    contract = forms.ModelChoiceField(label="Contrato", queryset=ServiceContract.objects.all())
    name = forms.CharField(label="Nome do projecto", max_length=160)
    status = forms.ChoiceField(label="Estado", choices=ImplementationProject.Status.choices)
    start_date = forms.DateField(label="Data de início", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    due_date = forms.DateField(label="Prazo", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    checklist_json = forms.CharField(label="Checklist JSON", required=False, initial="[]", widget=forms.Textarea(attrs={"rows": 3}))

    def clean_checklist_json(self):
        raw = self.cleaned_data.get("checklist_json") or "[]"
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError("A checklist tem de ser JSON válido.") from exc
        if not isinstance(data, list):
            raise forms.ValidationError("A checklist tem de ser uma lista JSON.")
        return data


class TicketForm(forms.Form):
    client_organization = forms.ModelChoiceField(
        label="Organização cliente", queryset=Organization._base_manager.all()
    )
    contract = forms.ModelChoiceField(label="Contrato", queryset=ServiceContract.objects.all(), required=False)
    subject = forms.CharField(label="Assunto", max_length=200)
    description = forms.CharField(label="Descrição", required=False, widget=forms.Textarea(attrs={"rows": 4}))
    priority = forms.ChoiceField(label="Prioridade", choices=SupportTicket.Priority.choices)


class InternalTaskForm(forms.Form):
    contract = forms.ModelChoiceField(label="Contrato", queryset=ServiceContract.objects.all(), required=False)
    project = forms.ModelChoiceField(label="Projecto", queryset=ImplementationProject.objects.all(), required=False)
    title = forms.CharField(label="Título", max_length=160)
    description = forms.CharField(label="Descrição", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    priority = forms.ChoiceField(label="Prioridade", choices=InternalTask.Priority.choices)
