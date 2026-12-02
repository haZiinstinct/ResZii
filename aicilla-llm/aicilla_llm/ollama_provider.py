"""Future-ready local Ollama LLMProvider (connects to an external/local Ollama daemon; no ISO weights)."""

from __future__ import annotations

import httpx

from .openai_provider import OpenAICompatibleProvider


class OllamaProvider(OpenAICompatibleProvider):
    """Local LLM provider speaking Ollama's OpenAI-compatible `/v1` API."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        model: str = "qwen2.5:7b",
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 120.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.ollama_root = base_url.rstrip("/")
        v1_url = self.ollama_root if self.ollama_root.endswith("/v1") else f"{self.ollama_root}/v1"
        super().__init__(
            api_key="ollama",
            model=model,
            base_url=v1_url,
            timeout=timeout,
            client=client,
        )

    def list_local_models(self) -> list[str]:
        url = f"{self.ollama_root}/api/tags"
        resp = httpx.get(url, timeout=5.0)
        resp.raise_for_status()
        data = resp.json()
        return [str(m.get("name")) for m in data.get("models", []) if m.get("name")]

    def health_check(self) -> tuple[bool, str]:
        try:
            models = self.list_local_models()
            return True, f"Ollama erreichbar ({len(models)} Modelle lokal verfügbar)"
        except Exception as exc:
            return False, f"Ollama unter {self.ollama_root} nicht erreichbar: {exc}"
