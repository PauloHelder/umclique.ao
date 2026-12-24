from django import forms

from apps.whatsapp.models import Channel

from .models import AIAgent, AIEmbeddingConfiguration, KnowledgeBase, KnowledgeDocument
from .tools import TOOL_DEFINITIONS


def tool_choices():
    return [(item["name"], item["label"]) for item in TOOL_DEFINITIONS]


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
    name = forms.CharField(label="Nome do agente", max_length=80)
    description = forms.CharField(
        label="Descrição", required=False, widget=forms.Textarea(attrs={"rows": 2})
    )
    instructions = forms.CharField(
        label="Instruções", required=False, widget=forms.Textarea(attrs={"rows": 5})
    )
    personality = forms.CharField(label="Personalidade", required=False)
    chat_provider = forms.ChoiceField(
        label="Provider de chat",
        choices=[],
        help_text="Escolhe a API que irá gerar as respostas do agente.",
    )
    chat_model = forms.CharField(
        label="Modelo",
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "gpt-4o-mini / gemini-2.5-flash"}),
    )
    chat_base_url = forms.URLField(
        label="URL base (opcional)",
        required=False,
        assume_scheme="https",
        widget=forms.URLInput(attrs={"placeholder": "https://api.provider.example/v1"}),
        help_text="Obrigatória para Ollama e APIs OpenAI compatíveis.",
    )
    chat_api_key = forms.CharField(
        label="Chave API",
        max_length=1000,
        required=False,
        strip=True,
        widget=forms.PasswordInput(
            render_value=False,
            attrs={"autocomplete": "new-password", "placeholder": "••••••••"},
        ),
        help_text=(
            "Cifrada e isolada nesta organização. Configura a chave em cada agente; "
            "no modo de edição, deixa vazia para a manter."
        ),
    )
    channel = forms.ModelChoiceField(
        label="Canal WhatsApp",
        queryset=Channel.objects.none(),
        required=False,
        empty_label="— sem resposta automática —",
        help_text="Um agente activo por canal. As respostas param quando a conversa é atribuída a uma pessoa.",
    )
    knowledge_bases = forms.ModelMultipleChoiceField(
        label="Bases de conhecimento",
        queryset=KnowledgeBase.objects.none(),
        required=False,
        help_text="O agente responde com factos recuperados destas bases; sem contexto relevante, transfere para atendimento humano.",
    )
    temperature = forms.DecimalField(
        label="Temperatura",
        min_value=0,
        max_value=2,
        decimal_places=2,
        initial="0.30",
    )
    max_tokens_per_day = forms.IntegerField(
        label="Limite diário de tokens",
        min_value=1,
        initial=50000,
    )
    max_context_tokens = forms.IntegerField(
        label="Contexto máximo (tokens)",
        min_value=1,
        max_value=1000000,
        initial=8192,
    )
    input_cost_per_1k = forms.DecimalField(
        label="Custo de entrada / 1000 tokens (USD)",
        min_value=0,
        max_digits=10,
        decimal_places=6,
        required=False,
        initial=0,
        help_text="Opcional; deixa 0 se não quiseres estimar custos neste agente.",
    )
    output_cost_per_1k = forms.DecimalField(
        label="Custo de saída / 1000 tokens (USD)",
        min_value=0,
        max_digits=10,
        decimal_places=6,
        required=False,
        initial=0,
        help_text="Opcional; usado apenas para estimar o custo das execuções.",
    )
    is_active = forms.BooleanField(label="Agente activo", required=False, initial=True)
    auto_attendance = forms.BooleanField(
        label="Auto-atendimento por IA",
        required=False,
        initial=True,
        help_text="Desliga apenas as respostas automáticas da IA neste agente; o atendimento humano no Inbox não é afectado.",
    )
    allowed_actions = forms.MultipleChoiceField(
        label="Ferramentas permitidas",
        choices=[],
        required=False,
        help_text="Só estas ferramentas de negócio podem ser executadas; todas usam dados reais do UmClique.",
    )
    handoff_rules = forms.JSONField(
        label="Regras de transferência (JSON)",
        required=False,
        initial=dict,
        help_text='Ex.: {"user_id": 1} para atribuir a transferência a um responsável específico.',
    )

    def __init__(self, *args, tenant=None, agent=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.agent = agent
        provider_choices = [
            choice for choice in AIAgent.ChatProvider.choices
            if choice[0] != AIAgent.ChatProvider.LEGACY
        ]
        if agent is not None and agent.chat_provider == AIAgent.ChatProvider.LEGACY:
            provider_choices.insert(
                0,
                (
                    AIAgent.ChatProvider.LEGACY,
                    AIAgent.ChatProvider.LEGACY.label,
                ),
            )
        self.fields["chat_provider"].choices = provider_choices
        self.fields["allowed_actions"].choices = tool_choices()
        if tenant is not None:
            self.fields["knowledge_bases"].queryset = KnowledgeBase.objects.filter(tenant=tenant, is_active=True).order_by("name")
            self.fields["channel"].queryset = Channel.objects.filter(
                tenant=tenant,
                type=Channel.Type.WHATSAPP,
                is_active=True,
            ).order_by("name", "id")
        if agent is not None and not self.is_bound:
            self.initial.update(
                name=agent.name,
                description=agent.description,
                instructions=agent.instructions,
                personality=agent.personality,
                chat_provider=agent.chat_provider,
                chat_model=agent.chat_model,
                chat_base_url=agent.chat_base_url,
                channel=agent.channel_id,
                knowledge_bases=agent.knowledge_bases.values_list("pk", flat=True),
                temperature=agent.temperature,
                max_tokens_per_day=agent.max_tokens_per_day,
                max_context_tokens=agent.max_context_tokens,
                input_cost_per_1k=agent.input_cost_per_1k,
                output_cost_per_1k=agent.output_cost_per_1k,
                is_active=agent.is_active,
                auto_attendance=agent.auto_attendance,
                allowed_actions=list(agent.allowed_actions or []),
                handoff_rules=agent.handoff_rules or {},
            )
            self.fields["chat_api_key"].help_text = (
                "Deixa vazio para manter a chave actual. A chave guardada nunca é exibida."
            )

    def clean(self):
        cleaned = super().clean()
        provider = cleaned.get("chat_provider")
        model = (cleaned.get("chat_model") or "").strip()
        base_url = (cleaned.get("chat_base_url") or "").strip().rstrip("/")
        api_key = (cleaned.get("chat_api_key") or "").strip()

        if provider and provider != AIAgent.ChatProvider.LEGACY and not model:
            self.add_error("chat_model", "Indica o modelo escolhido no provider.")
        if provider in (
            AIAgent.ChatProvider.OPENAI_COMPATIBLE,
            AIAgent.ChatProvider.OLLAMA,
        ) and not base_url:
            self.add_error("chat_base_url", "Este provider exige uma URL base.")
        if provider and provider not in (
            AIAgent.ChatProvider.LEGACY,
            AIAgent.ChatProvider.OLLAMA,
        ):
            has_saved_key = (
                self.agent is not None
                and self.agent.chat_provider == provider
                and bool(self.agent.chat_api_key)
            )
            if not api_key and not has_saved_key:
                self.add_error("chat_api_key", "A chave API é obrigatória para este provider.")

        channel = cleaned.get("channel")
        if channel is not None and cleaned.get("is_active", True):
            if not cleaned.get("knowledge_bases"):
                self.add_error(
                    "knowledge_bases",
                    "Associa pelo menos uma base de conhecimento para activar respostas automáticas neste canal.",
                )
            existing = AIAgent.objects.filter(
                tenant=self.tenant, channel=channel, is_active=True
            )
            if self.agent is not None:
                existing = existing.exclude(pk=self.agent.pk)
            if existing.exists():
                self.add_error(
                    "channel",
                    "Já existe um agente activo neste canal. Desactiva-o ou escolhe outro.",
                )
        return cleaned


class PreviewForm(forms.Form):
    query = forms.CharField(
        label="Pergunta de teste",
        max_length=1000,
        widget=forms.Textarea(
            attrs={"rows": 3, "placeholder": "Ex.: Qual é o horário de atendimento?"}
        ),
    )


class AIEmbeddingConfigurationForm(forms.Form):
    provider = forms.ChoiceField(
        label="Provider de embeddings",
        choices=AIEmbeddingConfiguration.Provider.choices,
    )
    model = forms.CharField(
        label="Modelo de embeddings",
        max_length=100,
        widget=forms.TextInput(
            attrs={"placeholder": "text-embedding-3-small / gemini-embedding-001"}
        ),
    )
    base_url = forms.URLField(
        label="URL base (opcional)",
        required=False,
        assume_scheme="https",
        widget=forms.URLInput(attrs={"placeholder": "https://api.provider.example/v1"}),
    )
    api_key = forms.CharField(
        label="Chave API de embeddings",
        max_length=1000,
        required=False,
        strip=True,
        widget=forms.PasswordInput(
            render_value=False,
            attrs={"autocomplete": "new-password", "placeholder": "••••••••"},
        ),
    )

    def __init__(self, *args, configuration=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.configuration = configuration
        if configuration is not None and not self.is_bound:
            self.initial.update(
                provider=configuration.provider,
                model=configuration.model,
                base_url=configuration.base_url,
            )
            self.fields["api_key"].help_text = (
                "Deixa vazio para manter a chave actual; a chave guardada nunca é exibida."
            )
        else:
            self.fields["api_key"].help_text = (
                "Guardada cifrada e isolada nesta organização."
            )

    def clean(self):
        cleaned = super().clean()
        provider = cleaned.get("provider")
        if provider in (
            AIEmbeddingConfiguration.Provider.OPENAI,
            AIEmbeddingConfiguration.Provider.GEMINI,
            AIEmbeddingConfiguration.Provider.OPENAI_COMPATIBLE,
        ):
            has_saved_key = (
                self.configuration is not None
                and self.configuration.provider == provider
                and bool(self.configuration.api_key)
            )
            if not cleaned.get("api_key") and not has_saved_key:
                self.add_error("api_key", "A chave API é obrigatória para este provider.")
        if provider in (
            AIEmbeddingConfiguration.Provider.OPENAI_COMPATIBLE,
            AIEmbeddingConfiguration.Provider.OLLAMA,
        ) and not (cleaned.get("base_url") or "").strip():
            self.add_error("base_url", "Este provider exige uma URL base.")
        return cleaned
