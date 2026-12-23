"""Bounded single-worker run store with an optional private SQLite archive."""

import logging
import os
import sqlite3
import threading
import uuid
from collections import OrderedDict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from app.engine.judge.evaluator import BenchmarkMetrics, EvaluationResult
from app.schemas.benchmarks import RunStatus, TargetType

ACTIVE_STATUSES = frozenset({"QUEUED", "RUNNING"})


class TooManyActiveRunsError(RuntimeError):
    """Raised when max_active_runs runs are already queued or running."""


class RunRecord(BaseModel):
    """Immutable snapshot of a run. Updates replace the stored record."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    status: RunStatus = "QUEUED"
    target_type: TargetType
    target_url: str
    comparison_key: str | None = None
    detector_version: str | None = None
    archived: bool = False
    archive_failed: bool = False
    suite_names: list[str]
    mutator_names: list[str] = Field(default_factory=list)
    max_concurrency: int = 5
    sample_size: int | None = None
    requests_per_minute: int | None = None
    metrics: BenchmarkMetrics | None = None
    results: list[EvaluationResult] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    completed_at: datetime | None = None


class RunStore:
    def __init__(self, max_runs: int = 100, max_active_runs: int = 5, *, database: str | None = None) -> None:
        if max_runs < 1 or max_active_runs < 1:
            raise ValueError("max_runs and max_active_runs must be at least 1")
        if max_active_runs > max_runs:
            raise ValueError("max_active_runs cannot exceed max_runs")
        self.max_runs = max_runs
        self.max_active_runs = max_active_runs
        self._runs: OrderedDict[str, RunRecord] = OrderedDict()
        self._lock = threading.Lock()
        self._database = database
        if database:
            Path(database).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with closing(sqlite3.connect(database)) as db:
                db.execute("CREATE TABLE IF NOT EXISTS history_v1 "
                           "(id TEXT PRIMARY KEY, created TEXT, summary TEXT, snapshot TEXT)")
            self._refresh_history()

    def _refresh_history(self) -> None:
        """Merge redacted summaries from other writers. Keep local details in memory."""
        if not self._database:
            return
        try:
            with closing(sqlite3.connect(self._database)) as db:
                rows = db.execute("SELECT summary FROM history_v1 ORDER BY created DESC, rowid DESC LIMIT ?",
                                  (self.max_runs,))
                history = [RunRecord.model_validate_json(row[0]) for row in reversed(rows.fetchall())]
        except sqlite3.Error:
            logging.getLogger(__name__).exception("History refresh unavailable")
            return
        merged = {rid: item for rid, item in self._runs.items() if item.status in ACTIVE_STATUSES}
        merged.update((item.run_id, item) for item in history)
        merged.update((rid, item) for rid, item in self._runs.items() if not item.archived)
        self._runs = OrderedDict(sorted(merged.items(), key=lambda pair: pair[1].created_at))
        self._evict_finished()

    def _archive(self, record: RunRecord) -> None:
        # Never persist target URLs, remote metadata, free-text errors or prompts.
        safe = record.model_copy(update={
            "archived": True,
            "target_url": "mock://local" if record.target_type == "mock" else "[private target]",
            "error": "Previous run failed" if record.error else None,
            "results": [r.model_copy(update={"prompt": "[not retained]", "details": {}})
                        for r in record.results],
        })
        with closing(sqlite3.connect(self._database)) as db, db:
            db.execute("INSERT OR REPLACE INTO history_v1 VALUES (?, ?, ?, ?)",
                       (safe.run_id, safe.created_at.isoformat(), safe.model_dump_json(exclude={"results"}),
                        safe.model_dump_json()))
            db.execute("DELETE FROM history_v1 WHERE id NOT IN "
                       "(SELECT id FROM history_v1 ORDER BY created DESC, rowid DESC LIMIT ?)", (self.max_runs,))

    def create_run(
        self,
        *,
        target_type: TargetType,
        target_url: str,
        suite_names: list[str],
        mutator_names: list[str] | None = None,
        max_concurrency: int = 5,
        sample_size: int | None = None,
        requests_per_minute: int | None = None,
        comparison_key: str | None = None,
    ) -> RunRecord:
        record = RunRecord(
            run_id=str(uuid.uuid4()),
            target_type=target_type,
            target_url=target_url,
            suite_names=list(suite_names),
            mutator_names=list(mutator_names or []),
            max_concurrency=max_concurrency,
            sample_size=sample_size,
            requests_per_minute=requests_per_minute,
            comparison_key=comparison_key,
        )
        with self._lock:
            active = sum(r.status in ACTIVE_STATUSES for r in self._runs.values())
            if active >= self.max_active_runs:
                raise TooManyActiveRunsError(
                    f"{active} runs already in progress (limit {self.max_active_runs})"
                )
            self._runs[record.run_id] = record
            self._evict_finished()
        return record

    def get_run(self, run_id: str) -> RunRecord | None:
        with self._lock:
            if run_id not in self._runs:
                self._refresh_history()
            record = self._runs.get(run_id)
        if record and record.archived and self._database:
            with closing(sqlite3.connect(self._database)) as db:
                row = db.execute("SELECT snapshot FROM history_v1 WHERE id = ?", (run_id,)).fetchone()
                return RunRecord.model_validate_json(row[0]) if row else None
        return record

    def list_runs(self, limit: int = 20, offset: int = 0) -> list[RunRecord]:
        """Newest first."""
        if limit < 0 or offset < 0:
            raise ValueError("limit and offset must be >= 0")
        with self._lock:
            self._refresh_history()
            newest_first = list(reversed(self._runs.values()))
        return newest_first[offset : offset + limit]

    def update_run(self, run_id: str, /, **changes: Any) -> RunRecord:
        """Replace fields on a run. Unknown run ids raise KeyError; run_id itself can't change."""
        unknown = set(changes) - set(RunRecord.model_fields) | ({"run_id"} & set(changes))
        if unknown:
            raise ValueError(f"Cannot update fields: {sorted(unknown)}")
        with self._lock:
            current = self._runs[run_id]
            # Validate the merged record so a bad status or type is rejected.
            updated = RunRecord.model_validate({**current.model_dump(), **changes})
            if self._database and updated.status not in ACTIVE_STATUSES:
                try:
                    self._archive(updated)
                except sqlite3.Error:
                    logging.getLogger(__name__).exception("History unavailable for run %s", run_id)
                    updated = updated.model_copy(update={"archive_failed": True})
            self._runs[run_id] = updated
        return updated

    def __len__(self) -> int:
        with self._lock:
            return len(self._runs)

    def _evict_finished(self) -> None:
        """Drop the oldest finished runs until within max_runs. Caller holds the lock."""
        excess = len(self._runs) - self.max_runs
        if excess <= 0:
            return
        finished = [rid for rid, r in self._runs.items() if r.status not in ACTIVE_STATUSES]
        for run_id in finished[:excess]:
            del self._runs[run_id]


run_store = RunStore(database=os.getenv("AEGIS_HISTORY_DB") or None)


def get_run_store() -> RunStore:
    """FastAPI dependency; tests override it with a fresh store."""
    return run_store


StoreDep = Annotated[RunStore, Depends(get_run_store)]
