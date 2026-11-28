"""Application settings (pydantic-settings). Everything comes from the environment."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


def _default(path: str) -> str:
    return str(REPO_ROOT / path)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    llm_provider: str = "mock"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    gemini_api_key: str = ""
    gemini_model: str = ""
    groq_api_key: str = ""
    groq_model: str = ""
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"

    database_url: str = "postgresql+psycopg://twm:twm@127.0.0.1:5434/twm"

    session_secret: str = Field(default="dev-only-change-me", repr=False)
    demo_mode: bool = True
    demo_password: str = Field(default="change-me", repr=False)
    policy_path: str = _default("policy/ap_policy.yaml")
    invoice_storage_path: str = _default("data/invoices")
    einvoice_public_key_path: str = _default("data/keys/test_einvoice_public.pem")
    golden_dir: str = _default("data/golden")
    eval_report_path: str = _default("data/eval/latest.json")
    pii_use_ner: bool = False
    cookie_secure: bool = False
    run_graph_inline: bool = False  # tests: run the graph synchronously in the request
    agent_owner_email: str = "owner@demo.local"
    default_autonomy_level: str = "L1"

    langfuse_host: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = Field(default="", repr=False)

    @property
    def sync_database_url(self) -> str:
        """psycopg (libpq) URL for the LangGraph checkpointer."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
