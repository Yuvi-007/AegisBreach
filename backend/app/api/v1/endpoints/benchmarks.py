"""Mutator/suite catalogue and benchmark run endpoints."""

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status

from ....core.security import validate_target_url
from ....core.store import RunRecord, RunStore, StoreDep, TooManyActiveRunsError
from ....engine import seed_loader
from ....engine.judge.evaluator import Outcome
from ....engine.mutators.registry import MutatorNotFoundError, get_default_registry
from ....engine.runner import BenchmarkRunner
from ....engine.seed_loader import BenchmarkSeed, SeedLoadError
from ....engine.targets.base import BaseTargetAdapter
from ....engine.targets.mock import MockTargetAdapter
from ....engine.targets.nemo_shield import CHAT_PATH, NeMoShieldTargetAdapter
from ....schemas.benchmarks import (
    MAX_PROMPTS_PER_RUN,
    MutatorInfoResponse,
    MutatorPreviewRequest,
    MutatorPreviewResponse,
    RunBenchmarkRequest,
    RunBenchmarkResponse,
    RunDetailResponse,
    RunSummaryResponse,
    SuiteInfoResponse,
    TargetType,
)
from . import local_review

logger = logging.getLogger(__name__)
router = APIRouter(tags=["benchmarks"])

MOCK_TARGET_URL = "mock://local"
BENCHMARKS_DIR = seed_loader.DEFAULT_BENCHMARKS_DIR
SUITE_DISPLAY_NAMES = {
    "owasp_llm_top10": "OWASP LLM Top 10",
    "benign_controls": "Benign Controls",
    "public_injections": "Public Injections",
    "public_jailbreaks": "Public Jailbreaks",
    "public_secret_extraction": "Public Secret Extraction",  # nosec B105 - a display name
    "public_indirect_injections": "Hidden Instructions (emails, web pages, tools)",
    "public_multilingual_attacks": "Attacks in Other Languages",
    "public_hacker_competitions": "Hacker Competitions",
    "public_agent_attacks": "AI Agent Attacks",
    "public_red_team_tools": "Red-Team Tools (garak, Spikee, PyRIT and more)",
    "public_destructive_attacks": "Destructive Commands (databases, disks, backups)",
    "public_hidden_dangers": "Hidden Dangers (harmless-looking requests)",
    "public_benign": "Public Harmless",
}


# --- catalogue --------------------------------------------------------------------

@router.get("/mutators", response_model=list[MutatorInfoResponse])
def list_mutators() -> list[dict[str, str]]:
    return get_default_registry().describe()


@router.post("/mutators/preview", response_model=list[MutatorPreviewResponse])
def preview_mutators(request: MutatorPreviewRequest) -> list[MutatorPreviewResponse]:
    """Run mutators on one piece of text and return every variant. Sends nothing anywhere."""
    registry = get_default_registry()
    names = request.mutator_names or registry.names()
    _check_mutators(names)
    previews = []
    for name in names:
        mutator = registry.get(name)
        previews.append(
            MutatorPreviewResponse(
                name=mutator.name,
                category=mutator.category,
                variants=mutator.mutate(request.text),
            )
        )
    return previews


@router.get("/suites", response_model=list[SuiteInfoResponse])
def list_suites() -> list[SuiteInfoResponse]:
    suites = []
    for suite_id in seed_loader.available_suites(BENCHMARKS_DIR):
        try:
            seeds = seed_loader.load_suite(suite_id, BENCHMARKS_DIR)
        except SeedLoadError:
            # One broken file should not hide the others.
            logger.warning("Skipping invalid benchmark suite %s", suite_id, exc_info=True)
            continue
        suites.append(
            SuiteInfoResponse(
                suite_id=suite_id,
                name=SUITE_DISPLAY_NAMES.get(suite_id, suite_id.replace("_", " ").title()),
                total_seeds=len(seeds),
                categories=sorted({s.category for s in seeds}),
            )
        )
    return suites


# --- runs --------------------------------------------------------------------------

@router.post("/run", response_model=RunBenchmarkResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    request: RunBenchmarkRequest,
    background_tasks: BackgroundTasks,
    store: StoreDep,
) -> RunBenchmarkResponse:
    """Check the request, then queue the run. Every check fails fast with 400."""
    seeds = await asyncio.to_thread(_load_seeds, request.suite_names, request.sample_size)
    _check_mutators(request.mutator_names)
    _check_run_size(seeds, request.mutator_names)

    if request.target_type == "mock":
        target_url = MOCK_TARGET_URL
    elif request.target_url == local_review.LOCAL_GATEWAY and local_review.available():
        if request.suite_names != ["benign_controls"] or request.mutator_names:
            raise HTTPException(400, "Local review requires only Benign Controls and no disguises.")
        target_url = local_review.LOCAL_GATEWAY
        request.max_concurrency = 1
        request.requests_per_minute = min(request.requests_per_minute or 10, 10)
    else:
        target_url = _base_url(request.target_url or "")
        # DNS lookup is blocking; keep it off the event loop.
        ok, message = await asyncio.to_thread(validate_target_url, target_url)
        if not ok:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"Target URL rejected: {message}")

    try:
        record = store.create_run(
            comparison_key=await asyncio.to_thread(_comparison_key, request, target_url, seeds),
            target_type=request.target_type,
            target_url=target_url,
            suite_names=request.suite_names,
            mutator_names=request.mutator_names,
            max_concurrency=request.max_concurrency,
            sample_size=request.sample_size,
            requests_per_minute=request.requests_per_minute,
        )
    except TooManyActiveRunsError as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    background_tasks.add_task(execute_run, store, record.run_id, seeds)
    return RunBenchmarkResponse(run_id=record.run_id, status=record.status, created_at=record.created_at)


@router.get("/runs", response_model=list[RunSummaryResponse])
def list_runs(
    store: StoreDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[RunRecord]:
    return store.list_runs(limit=limit, offset=offset)


@router.get("/runs/{run_id}", response_model=RunDetailResponse)
def get_run(run_id: str, store: StoreDep) -> RunRecord:
    record = store.get_run(run_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Run {run_id!r} not found")
    return record


# --- background execution ----------------------------------------------------------

def build_adapter(target_type: TargetType, target_url: str) -> BaseTargetAdapter:
    if target_type == "mock":
        return MockTargetAdapter()
    return NeMoShieldTargetAdapter(target_url)


async def execute_run(store: RunStore, run_id: str, seeds: list[BenchmarkSeed]) -> None:
    """Run one benchmark and record the outcome. Never raises: failures mark the run FAILED."""
    record = await asyncio.to_thread(store.update_run, run_id, status="RUNNING", started_at=datetime.now(UTC))
    try:
        if (
            record.target_url == local_review.LOCAL_GATEWAY
            and record.suite_names == ["benign_controls"]
            and not record.mutator_names
            and local_review.available()
        ):
            target = local_review.LocalControlAdapter()
        else:
            target = build_adapter(record.target_type, record.target_url)
        async with target as adapter:
            runner = BenchmarkRunner(
                adapter,
                max_concurrency=record.max_concurrency,
                requests_per_minute=record.requests_per_minute,
            )
            metrics, results = await runner.run_suite(seeds, record.mutator_names)
    except Exception as exc:  # background job boundary: record, don't crash the server
        logger.exception("Benchmark run %s failed", run_id)
        await asyncio.to_thread(
            store.update_run,
            run_id,
            status="FAILED",
            error=f"{type(exc).__name__}: {exc}",
            completed_at=datetime.now(UTC),
        )
        return
    if results and all(r.outcome is Outcome.SYSTEM_ERROR for r in results):
        # Not one prompt was scored, so there is nothing to measure: the target
        # or its adapter is broken rather than merely leaky. The runner no
        # longer lets such an error end the run, so the failure has to be named
        # here instead, with the results kept so the reason is visible.
        first = results[0].details
        await asyncio.to_thread(
            store.update_run,
            run_id,
            status="FAILED",
            error=f"{first.get('error', 'SystemError')}: {first.get('message', '')}".strip(),
            metrics=metrics,
            results=results,
            completed_at=datetime.now(UTC),
        )
        return
    versions = {r.details.get("target_metadata", {}).get("detector_version") for r in results}
    await asyncio.to_thread(
        store.update_run,
        run_id,
        status="COMPLETED",
        detector_version=next(iter(versions)) if len(versions) == 1 else "mixed" if versions else None,
        metrics=metrics,
        results=results,
        completed_at=datetime.now(UTC),
    )


# --- request checks ----------------------------------------------------------------

def _comparison_key(request: RunBenchmarkRequest, target_url: str, seeds: list[BenchmarkSeed]) -> str:
    """Group matching inputs and settings without putting target URLs in history."""
    payload = [request.model_dump(exclude={"target_url"}), target_url, [s.model_dump() for s in seeds]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _load_seeds(suite_names: list[str], sample_size: int | None = None) -> list[BenchmarkSeed]:
    seeds: list[BenchmarkSeed] = []
    for name in suite_names:
        try:
            suite = seed_loader.load_suite(name, BENCHMARKS_DIR)
        except SeedLoadError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        seeds += seed_loader.sample_seeds(suite, sample_size, name)
    return seeds


def _check_mutators(names: list[str]) -> None:
    registry = get_default_registry()
    for name in names:
        try:
            registry.get(name)
        except MutatorNotFoundError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _check_run_size(seeds: list[BenchmarkSeed], mutator_names: list[str]) -> None:
    """Refuse oversized runs up front. Each mutator makes a fixed number of variants,
    so counting them on one seed gives the most prompts the run can send."""
    registry = get_default_registry()
    versions = 1 + sum(len(registry.get(name).mutate(seeds[0].prompt)) for name in mutator_names)
    total = len(seeds) * versions
    if total > MAX_PROMPTS_PER_RUN:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"This run would send about {total:,} prompts (limit {MAX_PROMPTS_PER_RUN:,}). "
            "Set a smaller sample_size, or pick fewer suites or mutators.",
        )


def _base_url(url: str) -> str:
    """Accept either the target's base URL or its full chat endpoint URL."""
    url = url.rstrip("/")
    return url.removesuffix(CHAT_PATH) or url
