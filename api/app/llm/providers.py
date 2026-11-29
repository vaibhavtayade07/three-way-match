"""Real provider construction (LangChain ``init_chat_model``). Imported only by the gateway."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.config import Settings

PROVIDER_MAP = {
    "anthropic": "anthropic",
    "gemini": "google_genai",
    "groq": "groq",
    "ollama": "ollama",
}


def model_name(settings: Settings, provider: str) -> str:
    return {
        "anthropic": settings.anthropic_model or "claude-sonnet-5-5",
        "gemini": settings.gemini_model or "gemini-flash-latest",
        "groq": settings.groq_model or "openai/gpt-oss-120b",
        "ollama": settings.ollama_model or "llama3.1:8b",
    }.get(provider, "unknown")


def build_chat_model(settings: Settings, provider: str) -> Any:
    """Create a LangChain chat model. No sampling params: Sonnet 5.5 rejects non-default ones."""
    from langchain.chat_models import init_chat_model

    kwargs: dict[str, Any] = {"max_tokens": 8000, "timeout": 120, "max_retries": 0}
    if provider == "anthropic":
        if not settings.anthropic_api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        kwargs["api_key"] = settings.anthropic_api_key
    elif provider == "gemini":
        kwargs["google_api_key"] = settings.gemini_api_key
        kwargs.pop("max_tokens")
        kwargs["max_output_tokens"] = 8000
    elif provider == "groq":
        kwargs["api_key"] = settings.groq_api_key
    elif provider == "ollama":
        kwargs = {"base_url": settings.ollama_base_url}
    return init_chat_model(
        model_name(settings, provider), model_provider=PROVIDER_MAP[provider], **kwargs
    )


def structured(chat_model: Any, provider: str, schema: type[BaseModel]) -> Any:
    """Structured output returning {"raw", "parsed", "parsing_error"}.

    Anthropic uses native JSON-schema structured outputs: current Claude models reject a forced
    ``tool_choice``, which LangChain's default function-calling mode would send.
    """
    # Groq's gpt-oss models sometimes answer in prose when a tool call is forced; JSON-schema
    # mode constrains the output instead.
    method = "json_schema" if provider in ("anthropic", "ollama", "groq") else "function_calling"
    return chat_model.with_structured_output(schema, method=method, include_raw=True)


def tracing_callbacks(settings: Settings) -> list[Any]:
    """Optional Langfuse callback handler when keys are configured."""
    if not (
        settings.langfuse_host and settings.langfuse_public_key and settings.langfuse_secret_key
    ):
        return []
    try:
        from langfuse.langchain import CallbackHandler

        return [CallbackHandler()]
    except Exception:
        return []
