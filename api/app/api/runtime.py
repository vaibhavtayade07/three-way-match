"""Process-wide runtime: graph runner + background worker pool."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.agents.graph import GraphRunner
from app.config import Settings
from app.db.models import Case
from app.db.session import session_scope

log = logging.getLogger(__name__)
IN_FLIGHT = ("received", "extracting", "matching", "deciding", "approved")


@dataclass
class Runtime:
    runner: GraphRunner
    pool: Any
    workers: ThreadPoolExecutor
    settings: Settings

    def submit(self, fn: Any, *args: Any) -> None:
        if self.settings.run_graph_inline:
            fn(*args)
        else:
            self.workers.submit(fn, *args)

    def recover(self) -> int:
        """After a restart, continue cases that were mid-run (human-review waits need nothing)."""
        with session_scope() as s:
            rows = s.execute(
                select(
                    Case.id,
                    Case.invoice_file_id,
                    Case.autonomy_level_at_run,
                    Case.policy_version_hash,
                ).where(Case.status.in_(IN_FLIGHT))
            ).all()
        for cid, fid, level, phash in rows:
            snapshot = self.runner.graph.get_state(self.runner.config(str(cid)))
            if not snapshot.values:
                self.submit(self.runner.start, str(cid), str(fid), level, phash)
            elif snapshot.next and "human_review" not in snapshot.next:
                self.submit(self.runner.continue_run, str(cid))
        if rows:
            log.info("recovered %d in-flight case(s)", len(rows))
        return len(rows)

    def close(self) -> None:
        self.workers.shutdown(wait=False, cancel_futures=False)
        self.pool.close()
