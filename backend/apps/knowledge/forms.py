from django import forms

from .models import KnowledgeBase, KnowledgeDocument


class KnowledgeBaseForm(forms.Form):
    name = forms.CharField(label="Nome", max_length=120)
    description = forms.CharField(label="Descricao", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    is_active = forms.BooleanField(label="Activa", required=False, initial=True)


class KnowledgeDocumentForm(forms.Form):
    title = forms.CharField(label="Titulo", max_length=200)
    source_type = forms.ChoiceField(label="Tipo", choices=KnowledgeDocument.SourceType.choices, initial=KnowledgeDocument.SourceType.TEXT)
    content_text = forms.CharField(label="Conteudo / texto extraido", required=False, widget=forms.Textarea(attrs={"rows": 8}))


class AIAgentForm(forms.Form):
    name = forms.CharField(label="Nome", max_length=80)
    instructions = forms.CharField(label="Instrucoes", required=False, widget=forms.Textarea(attrs={"rows": 5}))
    personality = forms.CharField(label="Personalidade", required=False)
    knowledge_bases = forms.ModelMultipleChoiceField(label="Bases de conhecimento", queryset=KnowledgeBase.objects.none(), required=False)
    is_active = forms.BooleanField(label="Activo", required=False, initial=True)

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        if tenant is not None:
            self.fields["knowledge_bases"].queryset = KnowledgeBase.objects.filter(tenant=tenant, is_active=True).order_by("name")
