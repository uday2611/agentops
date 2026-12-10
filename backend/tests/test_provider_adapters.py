import asyncio

import httpx
import pytest

from app.providers import Gemini, Ollama, OpenAI, ProviderError


@pytest.mark.parametrize(("provider", "fragment", "payload", "input_tokens", "output_tokens"), [
    (OpenAI, "/chat/completions", {"choices": [{"message": {"content": "Result"}}],
                                  "usage": {"prompt_tokens": 7, "completion_tokens": 2}}, 7, 2),
    (Gemini, ":generateContent", {"candidates": [{"content": {"parts": [{"text": "Result"}]}}],
                                  "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2,
                                                    "thoughtsTokenCount": 3}}, 7, 5),
    (Ollama, "/api/chat", {"message": {"content": "Result"}, "prompt_eval_count": 7}, 7, None),
])
def test_provider_usage_mappings(monkeypatch, provider, fragment, payload, input_tokens, output_tokens):
    real_client = httpx.AsyncClient

    def handler(request):
        assert fragment in request.url.path
        assert "secret-fixture" not in str(request.url)
        if provider is OpenAI:
            assert request.headers["authorization"] == "Bearer secret-fixture"
        if provider is Gemini:
            assert request.headers["x-goog-api-key"] == "secret-fixture"
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: real_client(transport=httpx.MockTransport(handler), **options))
    result = asyncio.run(provider("secret-fixture").complete("test-model", [{"role": "user", "content": "Test"}], .2, 64))
    assert (result.text, result.input_tokens, result.output_tokens) == ("Result", input_tokens, output_tokens)


def test_provider_error_hides_upstream_payload(monkeypatch):
    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda _: httpx.Response(429, text="Sensitive upstream body"))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: real_client(transport=transport, **options))
    with pytest.raises(ProviderError, match="Provider returned HTTP 429") as failure:
        asyncio.run(OpenAI("test").complete("test-model", [], .2, 64))
    assert failure.value.retryable
