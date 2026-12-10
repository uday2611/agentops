import json
from dataclasses import dataclass
from urllib.parse import quote

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from .core import cipher, settings
from .models import Provider


class ProviderError(Exception):
    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Completion:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class Adapter:
    def __init__(self, key=""):
        self.key = key

    async def post(self, url, body, headers=None):
        try:
            async with httpx.AsyncClient(timeout=None, follow_redirects=False, trust_env=False) as client:
                response = await client.post(url, json=body, headers=headers)
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            raise ProviderError(f"Provider returned HTTP {status}", status == 429 or status >= 500) from None
        except httpx.RequestError:
            raise ProviderError("Provider connection failed", True) from None
        except (ValueError, TypeError):
            raise ProviderError("Provider returned unreadable data") from None

    async def embed(self, model, texts):
        raise ProviderError("Embeddings are unsupported for this provider")


class OpenAI(Adapter):
    base = "https://api.openai.com/v1"

    @property
    def headers(self):
        return {"Authorization": f"Bearer {self.key}"}

    async def complete(self, model, messages, temperature, max_tokens):
        reasoning = model.startswith(("o1", "o3", "o4", "gpt-5"))
        data = await self.post(f"{self.base}/chat/completions", {
            "model": model, "messages": messages, "max_completion_tokens": max_tokens,
            **({} if reasoning else {"temperature": temperature}),
        }, self.headers)
        usage = data.get("usage") or {}
        return Completion(data["choices"][0]["message"]["content"] or "",
                          usage.get("prompt_tokens"), usage.get("completion_tokens"))

    async def embed(self, model, texts):
        data = await self.post(f"{self.base}/embeddings", {"model": model, "input": texts}, self.headers)
        return [item["embedding"] for item in sorted(data["data"], key=lambda item: item["index"])]


class Gemini(Adapter):
    base = "https://generativelanguage.googleapis.com/v1beta/models"

    @property
    def headers(self):
        return {"x-goog-api-key": self.key}

    async def complete(self, model, messages, temperature, max_tokens):
        system = [message["content"] for message in messages if message["role"] == "system"]
        body = {"contents": [{"role": "model" if message["role"] == "assistant" else "user",
                              "parts": [{"text": message["content"]}]}
                             for message in messages if message["role"] != "system"],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": "\n".join(system)}]}
        data = await self.post(f"{self.base}/{quote(model, safe='')}:generateContent", body, self.headers)
        if not data.get("candidates"):
            raise ProviderError("Gemini returned no response candidates")
        parts = data["candidates"][0].get("content", {}).get("parts", [])
        usage = data.get("usageMetadata") or {}
        output = usage.get("candidatesTokenCount")
        if output is not None:
            output += usage.get("thoughtsTokenCount", 0)
        return Completion("".join(part.get("text", "") for part in parts if not part.get("thought")),
                          usage.get("promptTokenCount"), output)

    async def embed(self, model, texts):
        data = await self.post(f"{self.base}/{quote(model, safe='')}:batchEmbedContents", {
            "requests": [{"model": f"models/{model}", "content": {"parts": [{"text": value}]}}
                         for value in texts],
        }, self.headers)
        return [item["values"] for item in data["embeddings"]]


class Ollama(Adapter):
    async def complete(self, model, messages, temperature, max_tokens):
        data = await self.post(f"{settings.ollama_url.rstrip('/')}/api/chat", {
            "model": model, "messages": messages, "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        })
        return Completion(data["message"]["content"], data.get("prompt_eval_count"), data.get("eval_count"))

    async def embed(self, model, texts):
        data = await self.post(f"{settings.ollama_url.rstrip('/')}/api/embed", {"model": model, "input": texts})
        return data["embeddings"]


class Demo(Adapter):
    async def complete(self, model, messages, temperature, max_tokens):
        prompt = messages[-1]["content"]
        if prompt.startswith("Select one allowed tool"):
            source = json.loads(prompt.split("\n", 1)[1])
            question = source["prompt"].lower()
            if question.startswith("calculate ") and "calculator" in source["tools"]:
                return Completion(json.dumps({"tool": "calculator", "arguments": {"expression": question[10:].strip("?")}}))
            if question.startswith("count words:") and "word_count" in source["tools"]:
                return Completion(json.dumps({"tool": "word_count", "arguments": {"text": source["prompt"][12:].strip()}}))
            return Completion("{}")
        if prompt.startswith("Plan briefly"):
            return Completion("Find the relevant supplied evidence and answer directly.")
        source = json.loads(prompt)
        if source.get("tool_result") is not None:
            return Completion(str(source["tool_result"]))
        evidence = source.get("context", [])
        answer = evidence[0] if evidence and model == "demo-grounded" else "I could not determine the answer from the available information."
        if source.get("output_format") == "json":
            return Completion(json.dumps({"answer": answer}))
        return Completion(answer)


ADAPTERS = {"openai": OpenAI, "gemini": Gemini, "ollama": Ollama, "demo": Demo}


def adapter(db, workspace, provider, model, validate_model=True):
    if provider == "demo":
        if workspace.demo and model in {"demo-grounded", "demo-baseline"}:
            return Demo()
        raise HTTPException(422, "Demo models are available only in demo workspaces")
    if workspace.demo:
        raise HTTPException(422, "Real providers are available only in live workspaces")
    credential = db.scalar(select(Provider).where(Provider.workspace_id == workspace.id, Provider.provider == provider))
    if credential is None or (validate_model and credential.models and model not in credential.models):
        raise HTTPException(422, "Configure this provider and model in Settings")
    if credential.encrypted_key:
        try:
            key = cipher().decrypt(credential.encrypted_key).decode()
        except Exception:
            raise HTTPException(503, "Provider credentials could not be decrypted") from None
    else:
        key = ""
    if provider in {"openai", "gemini"} and not key:
        raise HTTPException(422, "Provider API key is required")
    return ADAPTERS[provider](key)
