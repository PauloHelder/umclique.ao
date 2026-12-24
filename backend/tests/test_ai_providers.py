"""Adaptadores chat/embeddings para os providers usados pelos agentes."""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import override_settings

from apps.knowledge.models import AIEmbeddingConfiguration
from apps.knowledge.providers import generate_embedding, generate_reply
from apps.tenants.context import tenant_context

pytestmark = pytest.mark.django_db


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def _chat_agent(provider, *, model="test-model", base_url="", key="tenant-secret"):
    return SimpleNamespace(
        chat_provider=provider,
        chat_model=model,
        chat_base_url=base_url,
        chat_api_key=key,
        temperature=Decimal("0.3"),
        max_tokens_per_day=10000,
        instructions="Responde com base nos documentos.",
        personality="Atencioso",
    )


@pytest.mark.parametrize(
    ("provider", "base_url", "expected_url", "response", "expected_text"),
    [
        (
            "openai",
            "",
            "https://api.openai.com/v1/chat/completions",
            {
                "choices": [{"message": {"content": "Resposta OpenAI"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 4},
            },
            "Resposta OpenAI",
        ),
        (
            "openrouter",
            "",
            "https://openrouter.ai/api/v1/chat/completions",
            {
                "choices": [{"message": {"content": "Resposta OpenRouter"}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 5},
            },
            "Resposta OpenRouter",
        ),
        (
            "anthropic",
            "",
            "https://api.anthropic.com/v1/messages",
            {
                "content": [{"type": "text", "text": "Resposta Anthropic"}],
                "usage": {"input_tokens": 12, "output_tokens": 6},
            },
            "Resposta Anthropic",
        ),
        (
            "gemini",
            "",
            "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent",
            {
                "candidates": [
                    {"content": {"parts": [{"text": "Resposta Gemini"}]}}
                ],
                "usageMetadata": {
                    "promptTokenCount": 13,
                    "candidatesTokenCount": 7,
                },
            },
            "Resposta Gemini",
        ),
    ],
)
def test_chat_providers_use_their_native_endpoint_and_parse_response(
    monkeypatch, provider, base_url, expected_url, response, expected_text
):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["headers"] = {
            key.lower(): value for key, value in request.header_items()
        }
        seen["body"] = json.loads(request.data.decode())
        return FakeResponse(response)

    monkeypatch.setattr("apps.knowledge.providers.urllib.request.urlopen", fake_urlopen)
    with override_settings(AI_PROVIDER_SIMULATE=False):
        result = generate_reply(
            model_configuration=None,
            agent=_chat_agent(provider, base_url=base_url),
            query="Qual é o horário?",
            context_chunks=[{"title": "FAQ", "content": "Abrimos às oito."}],
        )

    assert seen["url"] == expected_url
    assert result["text"] == expected_text
    assert result["prompt_tokens"] > 0
    assert result["completion_tokens"] > 0
    if provider in ("openai", "openrouter"):
        assert seen["headers"]["authorization"] == "Bearer tenant-secret"
        assert seen["body"]["model"] == "test-model"
    elif provider == "anthropic":
        assert seen["headers"]["x-api-key"] == "tenant-secret"
        assert seen["headers"]["anthropic-version"] == "2023-06-01"
        assert seen["body"]["system"]
    else:
        assert seen["headers"]["x-goog-api-key"] == "tenant-secret"
        assert "systemInstruction" in seen["body"]


def test_gemini_embedding_uses_tenant_key_and_parses_vector(
    workspace, monkeypatch
):
    with tenant_context(workspace.tenant):
        config = AIEmbeddingConfiguration.objects.create(
            tenant=workspace.tenant,
            provider=AIEmbeddingConfiguration.Provider.GEMINI,
            model="gemini-embedding-test",
        )
        config.api_key = "private-embedding-key"
        config.save()

    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["headers"] = {
            key.lower(): value for key, value in request.header_items()
        }
        return FakeResponse({"embedding": {"values": [0.2, -0.4, 0.8]}})

    monkeypatch.setattr("apps.knowledge.providers.urllib.request.urlopen", fake_urlopen)
    with override_settings(AI_PROVIDER_SIMULATE=False):
        vector = generate_embedding(
            model_configuration=config,
            text="Informação autorizada.",
        )

    assert seen["url"].endswith(
        "/models/gemini-embedding-test:embedContent"
    )
    assert seen["headers"]["x-goog-api-key"] == "private-embedding-key"
    assert vector == [0.2, -0.4, 0.8]
