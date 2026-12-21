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
    uploaded_file = forms.FileField(label="Ficheiro (PDF, DOCX ou TXT)", required=False)
    source_url = forms.URLField(label="URL de origem", required=False, assume_scheme="https")

    def clean(self):
        cleaned = super().clean()
        source_type = cleaned.get("source_type")
        if source_type == KnowledgeDocument.SourceType.TEXT and not (cleaned.get("content_text") or "").strip():
            self.add_error("content_text", "O conteúdo é obrigatório para documentos de texto.")
        if source_type in {
            KnowledgeDocument.SourceType.PDF,
            KnowledgeDocument.SourceType.DOCX,
            KnowledgeDocument.SourceType.TXT,
        } and not cleaned.get("uploaded_file") and not (cleaned.get("content_text") or "").strip():
            self.add_error("uploaded_file", "Carrega um ficheiro ou fornece texto extraído.")
        if source_type == KnowledgeDocument.SourceType.URL and not cleaned.get("source_url"):
            self.add_error("source_url", "A URL de origem é obrigatória.")
        return cleaned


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
