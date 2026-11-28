"""Wires real dependencies + the Postgres checkpointer into a GraphRunner."""

from __future__ import annotations

from typing import Any

from app.agents.deps import AgentDeps, file_policy_provider
from app.agents.graph import GraphRunner
from app.audit.log import AuditLog
from app.config import Settings, get_settings
from app.erp.sql_repo import SqlErpRepository
from app.llm.gateway import LlmGateway
from app.memory.service import MemoryService
from app.services.cases import CaseStore
from app.services.files import FileStore
from app.services.usage import record_llm_usage


def make_checkpointer(settings: Settings) -> tuple[Any, Any]:
    """Return (checkpointer, pool). Tables are created on first use."""
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(conninfo=settings.sync_database_url, max_size=10, open=True,
                          kwargs={"autocommit": True, "prepare_threshold": 0,
                                  "row_factory": dict_row})
    saver = PostgresSaver(pool)  # type: ignore[arg-type]
    saver.setup()
    return saver, pool


def make_deps(settings: Settings | None = None, gateway: LlmGateway | None = None) -> AgentDeps:
    settings = settings or get_settings()
    return AgentDeps(
        repo=SqlErpRepository(),
        store=CaseStore(),
        audit=AuditLog(),
        gateway=gateway or LlmGateway(settings.llm_provider, settings, usage_sink=record_llm_usage),
        memory=MemoryService(),
        policy=file_policy_provider(settings.policy_path),
        files=FileStore(settings.invoice_storage_path),
        settings=settings,
    )


def make_runner(settings: Settings | None = None, gateway: LlmGateway | None = None
                ) -> tuple[GraphRunner, Any]:
    settings = settings or get_settings()
    saver, pool = make_checkpointer(settings)
    return GraphRunner(make_deps(settings, gateway), saver), pool
