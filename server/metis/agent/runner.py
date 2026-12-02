"""Runs one agent run end to end: the body of the ``run_graph`` job.

Under the run's Redis lock the runner loads the run, moves it to ``running``, drives the
graph (``thread_id`` = run id), publishes its events and settles the run's status:

- every stage a node sets is copied to ``ideas.stage`` (``agent/stage_sync.py``), so a later
  run starts where this one stopped;
- the graph ends → ``succeeded``, or ``failed`` when it set ``last_error`` (the step limit);
- the graph pauses on ``interrupt()`` → ``awaiting_user`` with the question stored;
- the API set ``cancel:{run_id}`` → ``cancelled`` at the next step boundary;
- anything raises → ``failed`` with a stable error code (never the raw exception text).

It starts a new run from the idea's stage, resumes a paused one with ``Command(resume=...)``,
and continues a crashed one from its last checkpoint. Each run gets its own ``LLMGateway``
(closed when the stream ends); the Interviewer, Researcher, Scorer, Advisor and Architect are
real, the other specialists are stubs, and ``AGENT_STUB_SPECIALISTS`` makes every specialist a
stub. No database transaction is open while the graph runs: every status change is its own
short, committed transaction, and the terminal ``run_status`` event is published after its row is
committed.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from typing import Any, Literal
from uuid import UUID

import httpx
from langchain_core.runnables import RunnableConfig
from langchain_mcp_adapters.sessions import McpHttpClientFactory
from langgraph.types import Command, StreamMode
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from metis.adapters.feature_flags import build_feature_flag_provider
from metis.agent.checkpoint import open_checkpointer
from metis.agent.graph import CompiledGraph, build_graph
from metis.agent.llm import LLMGateway
from metis.agent.run_events import RunEventPublisher
from metis.agent.run_lock import RunLock, hold_run_lock
from metis.agent.specialists.advisor import build_advisor
from metis.agent.specialists.architect import build_architect
from metis.agent.specialists.integrator import build_integrator
from metis.agent.specialists.interviewer import build_interviewer
from metis.agent.specialists.planner import build_planner
from metis.agent.specialists.researcher import build_researcher
from metis.agent.specialists.scorer import build_scorer
from metis.agent.specialists.stubs import SpecialistNode
from metis.agent.stage_sync import save_stage, stages_in
from metis.agent.state import initial_state
from metis.agent.supervisor import Specialist
from metis.core.config import get_settings
from metis.core.db import get_session_maker, set_workspace
from metis.core.errors import ERROR_CATALOG, ErrorCode, FeatureDisabledError, MetisError
from metis.core.events import RunEventType
from metis.core.logging import get_logger
from metis.core.ports import FeatureFlagProvider, FlagContext
from metis.core.run_control import cancel_requested
from metis.helpers.http import ClientFactory, provider_http_factory
from metis.modules import ideas, identity
from metis.modules.ideas import RunKind, RunStatus, Stage, WorkflowRun
from metis.modules.ideas.helpers.run_transitions import TERMINAL_STATUSES

# Each step's checkpoint is written before the next step starts, so a killed worker (or a
# cancel) loses no completed step.
# The stream includes subgraphs: LangGraph only streams the model output of a specialist's
# own tool-calling loop (a subgraph) when asked to.
STREAM_MODES: list[StreamMode] = ["updates", "messages", "custom", "tasks"]

CONVERSION_EVENT = "run_completed_successfully"

logger = get_logger(__name__)


@dataclass(frozen=True)
class RunnerDeps:
    """What the runner talks to besides Redis; tests replace them (nodes, test database, LLM).

    ``specialists`` replaces nodes by specialist (over the real ones and the stubs);
    ``llm_http_client`` makes the HTTP client each run's chat models use; ``exa_http_client`` makes
    the one the Researcher's Exa session uses and ``oauth_http_client`` the one a Linear token
    refresh uses (default for both: the shared provider client); ``mcp_http_client`` builds the
    HTTP client under Linear's MCP sessions (default: the library's).
    """

    sessions: async_sessionmaker[AsyncSession]
    database_url: str
    specialists: Mapping[Specialist, SpecialistNode] | None = None
    llm_http_client: Callable[[], httpx.AsyncClient] | None = None
    exa_http_client: ClientFactory | None = None
    oauth_http_client: ClientFactory | None = None
    mcp_http_client: McpHttpClientFactory | None = None
    flags: FeatureFlagProvider | None = None


def default_deps() -> RunnerDeps:
    return RunnerDeps(sessions=get_session_maker(), database_url=get_settings().database_url)


@dataclass(frozen=True)
class Outcome:
    """How a stream ended."""

    kind: Literal["done", "interrupted", "cancelled", "lock_lost"]
    interrupt: dict[str, Any] | None = None
    last_error: str | None = None


async def execute_run(
    redis: Redis,
    run_id: UUID,
    workspace_id: UUID,
    resume: Any = None,
    *,
    deps: RunnerDeps | None = None,
) -> None:
    """Run ``run_id`` until it finishes, pauses for the user, is cancelled or fails.

    A run whose lock another worker holds, one already finished, and a resume for a run
    that is not waiting for the user are all left untouched.
    """
    deps = deps or default_deps()
    settings = get_settings()
    async with hold_run_lock(
        redis,
        run_id,
        ttl_seconds=settings.run_lock_ttl_seconds,
        heartbeat_seconds=settings.run_lock_heartbeat_seconds,
    ) as lock:
        if not lock.acquired:
            logger.info("run.lock_held")
            return
        run = await _load(deps, workspace_id, run_id)
        if run is None or not _should_run(run, resume):
            return
        publisher = RunEventPublisher(str(run_id), redis)
        if await cancel_requested(redis, run_id):
            await _settle(deps, publisher, run, Outcome("cancelled"))
            return
        try:
            # The job's own timeout fails the run here. A worker shutdown cancels the job
            # instead and leaves the run ``running``, for recovery to pick up.
            async with asyncio.timeout(settings.agent_job_timeout_seconds):
                await _drive(deps, redis, publisher, lock, run, resume)
        except Exception as exc:  # noqa: BLE001  (every failure is recorded on the run)
            await _fail(deps, publisher, run, exc)


async def _drive(
    deps: RunnerDeps,
    redis: Redis,
    publisher: RunEventPublisher,
    lock: RunLock,
    run: WorkflowRun,
    resume: Any,
) -> None:
    async with _scoped(deps, run.workspace_id) as session:
        await ideas.mark_running(session, run.workspace_id, run.id)
    await publisher.status(RunStatus.RUNNING.value)
    logger.info("run.started", resumed=resume is not None)
    async with publisher.flushing():
        outcome = await _stream(deps, redis, publisher, lock, run, resume)
    await _settle(deps, publisher, run, outcome)


async def _stream(
    deps: RunnerDeps,
    redis: Redis,
    publisher: RunEventPublisher,
    lock: RunLock,
    run: WorkflowRun,
    resume: Any,
) -> Outcome:
    gateway = LLMGateway(
        run.workspace_id,
        run.id,
        sessions=deps.sessions,
        http_client=deps.llm_http_client() if deps.llm_http_client else None,
        flags=deps.flags,
    )
    try:
        return await _stream_graph(deps, redis, publisher, lock, run, resume, gateway)
    finally:
        await gateway.aclose()


async def _stream_graph(
    deps: RunnerDeps,
    redis: Redis,
    publisher: RunEventPublisher,
    lock: RunLock,
    run: WorkflowRun,
    resume: Any,
    gateway: LLMGateway,
) -> Outcome:
    async with open_checkpointer(deps.database_url) as saver:
        graph = build_graph(saver, specialists=_specialists(deps, gateway, redis))
        config: RunnableConfig = {"configurable": {"thread_id": str(run.id)}}
        await _sync_checkpoint_stage(graph, config, deps, run)
        payload = await _input(graph, config, deps, run, resume)
        interrupt: dict[str, Any] | None = None
        async for namespace, mode, chunk in graph.astream(
            payload, config, stream_mode=STREAM_MODES, durability="sync", subgraphs=True
        ):
            if lock.lost:
                return Outcome("lock_lost")
            if namespace and not _published_from_inner_loop(mode, chunk):
                continue
            if mode == "updates" and isinstance(chunk, Mapping):
                await _save_stages(deps, run, chunk)
                await _record_progress(deps, run)
            interrupt = interrupt or await publisher.handle(mode, chunk)
            if mode == "updates" and await cancel_requested(redis, run.id):
                return Outcome("cancelled")
        if interrupt is not None:
            return Outcome("interrupted", interrupt=interrupt)
        final = (await graph.aget_state(config)).values
        return Outcome("done", last_error=final.get("last_error"))


def _published_from_inner_loop(mode: str, chunk: Any) -> bool:
    """A specialist's inner tool loop publishes its model output and its gate decisions only."""
    if mode == "messages":
        return True
    return (
        mode == "custom"
        and isinstance(chunk, Mapping)
        and chunk.get("type") == RunEventType.GATE.value
    )


async def _sync_checkpoint_stage(
    graph: CompiledGraph, config: RunnableConfig, deps: RunnerDeps, run: WorkflowRun
) -> None:
    """Save the checkpoint's stage on the idea before (re)starting a run.

    The checkpoint is written before the runner sees a node's ``updates`` chunk, so a crash
    in between leaves ``ideas.stage`` one step behind; this catches it up.
    """
    if run.kind is not RunKind.PIPELINE:
        return
    stage = (await graph.aget_state(config)).values.get("stage")
    if stage is None:
        return
    async with _scoped(deps, run.workspace_id) as session:
        await save_stage(session, run.workspace_id, run.idea_id, Stage(stage))


async def _record_progress(deps: RunnerDeps, run: WorkflowRun) -> None:
    """Touch the run after each step so recovery sees it is making progress."""
    async with _scoped(deps, run.workspace_id) as session:
        await ideas.touch_run(session, run.workspace_id, run.id)


async def _save_stages(deps: RunnerDeps, run: WorkflowRun, update: Mapping[str, Any]) -> None:
    """Copy the stage a node just set to ``ideas.stage``, in its own short transaction."""
    if run.kind is not RunKind.PIPELINE:
        return
    for stage in stages_in(update):
        async with _scoped(deps, run.workspace_id) as session:
            await save_stage(session, run.workspace_id, run.idea_id, stage)


def _specialists(
    deps: RunnerDeps, gateway: LLMGateway, redis: Redis
) -> Mapping[Specialist, SpecialistNode]:
    """The real specialists (none with ``AGENT_STUB_SPECIALISTS``), then ``deps`` overrides."""
    real: dict[Specialist, SpecialistNode] = {}
    if not get_settings().agent_stub_specialists:
        real[Specialist.INTERVIEWER] = build_interviewer(gateway, partial(_scoped, deps), redis)
        real[Specialist.RESEARCHER] = build_researcher(
            gateway,
            partial(_scoped, deps),
            redis,
            deps.exa_http_client or provider_http_factory(),
        )
        real[Specialist.SCORER] = build_scorer(
            gateway,
            partial(_scoped, deps),
            redis,
            deps.exa_http_client or provider_http_factory(),
        )
        real[Specialist.ADVISOR] = build_advisor(
            gateway,
            partial(_scoped, deps),
            redis,
            deps.exa_http_client or provider_http_factory(),
        )
        real[Specialist.ARCHITECT] = build_architect(gateway, partial(_scoped, deps))
        real[Specialist.PLANNER] = build_planner(
            gateway,
            partial(_scoped, deps),
            redis,
            deps.oauth_http_client or provider_http_factory(),
            deps.mcp_http_client,
        )
        real[Specialist.INTEGRATOR] = build_integrator(
            partial(_scoped, deps),
            redis,
            deps.oauth_http_client or provider_http_factory(),
            deps.mcp_http_client,
            gateway=gateway,
        )
    return {**real, **(deps.specialists or {})}


async def _input(
    graph: CompiledGraph, config: RunnableConfig, deps: RunnerDeps, run: WorkflowRun, resume: Any
) -> Any:
    """What to feed the graph: the answer, nothing (continue a checkpoint) or a fresh start."""
    if resume is not None:
        return Command(resume=resume)
    if (await graph.aget_state(config)).values:
        return None  # crash recovery: continue from the last checkpoint
    async with _scoped(deps, run.workspace_id) as session:
        idea = await ideas.get_idea(session, run.workspace_id, run.idea_id)
        overview = await identity.get_settings_overview(session, run.workspace_id)
    stage = idea.stage
    if run.kind is RunKind.RESCORE:
        stage = Stage.SCORING
    elif run.kind is RunKind.MARKET_RECHECK:
        stage = Stage.RESEARCHING
    return initial_state(
        run_id=run.id,
        workspace_id=run.workspace_id,
        idea_id=idea.id,
        stage=stage,
        run_kind=run.kind,
        max_steps=overview.settings.max_steps,
        continuation_prompt=run.user_prompt,
    )


async def _settle(
    deps: RunnerDeps, publisher: RunEventPublisher, run: WorkflowRun, outcome: Outcome
) -> None:
    """Record how the stream ended on the run, then publish it (after the commit)."""
    ws, run_id = run.workspace_id, run.id
    if outcome.kind == "lock_lost":
        # This worker no longer owns the run, so it writes nothing: the scheduled recovery job
        # re-enqueues the run (or leaves it to the worker that took the lock).
        logger.warning("run.stopped_lock_lost")
        return
    if outcome.kind == "interrupted":
        assert outcome.interrupt is not None
        async with _scoped(deps, ws) as session:
            await ideas.mark_awaiting_user(session, ws, run_id, outcome.interrupt)
        await publisher.publish(RunEventType.INTERRUPT, outcome.interrupt)
        await publisher.status(RunStatus.AWAITING_USER.value)
    elif outcome.kind == "cancelled":
        async with _scoped(deps, ws) as session:
            await ideas.mark_cancelled(session, ws, run_id)
        await publisher.status(RunStatus.CANCELLED.value)
    elif outcome.last_error:
        await _record_failure(deps, publisher, run, _error(outcome.last_error))
    else:
        async with _scoped(deps, ws) as session:
            await ideas.mark_succeeded(session, ws, run_id)
        await publisher.status(RunStatus.SUCCEEDED.value)
        await _record_conversion(deps, ws)
    logger.info("run.settled", outcome=outcome.kind)


async def _record_conversion(deps: RunnerDeps, workspace_id: UUID) -> None:
    """Record the experiment conversion for a succeeded run; a failure never changes the run."""
    try:
        flags = deps.flags or build_feature_flag_provider(get_settings())
        await flags.track_event(
            CONVERSION_EVENT,
            FlagContext(workspace_id=workspace_id, environment=get_settings().app_env),
        )
    except Exception:  # noqa: BLE001  (tracking must never fail a run)
        logger.warning("run.conversion_failed", exc_info=True)


async def _fail(
    deps: RunnerDeps, publisher: RunEventPublisher, run: WorkflowRun, exc: Exception
) -> None:
    code = exc.code if isinstance(exc, MetisError) else ErrorCode.RUN_FAILED
    if isinstance(exc, FeatureDisabledError):
        logger.warning(
            "run.blocked",
            code=code.value,
            reason=(exc.meta or {}).get("reason"),
            detail=str(exc),
        )
    else:
        logger.exception("run.failed", code=code.value)
    try:
        await _record_failure(deps, publisher, run, _error(code.value))
    except Exception:  # noqa: BLE001
        # Leave the run as it is; crash recovery or the user's next action takes it from here.
        logger.exception("run.failure_not_recorded")


async def _record_failure(
    deps: RunnerDeps, publisher: RunEventPublisher, run: WorkflowRun, error: dict[str, str]
) -> None:
    async with _scoped(deps, run.workspace_id) as session:
        await ideas.mark_failed(session, run.workspace_id, run.id, error)
    await publisher.status(RunStatus.FAILED.value, error=error)


def _error(code: str) -> dict[str, str]:
    """``{code, message}`` with the catalog's title: never raw exception text."""
    try:
        title = ERROR_CATALOG[ErrorCode(code)].title
    except ValueError:
        title = ERROR_CATALOG[ErrorCode.RUN_FAILED].title
    return {"code": code, "message": title}


async def _load(deps: RunnerDeps, workspace_id: UUID, run_id: UUID) -> WorkflowRun | None:
    async with _scoped(deps, workspace_id) as session:
        try:
            return await ideas.get_run(session, workspace_id, run_id)
        except MetisError:
            logger.warning("run.not_found")
            return None


def _should_run(run: WorkflowRun, resume: Any) -> bool:
    if run.status in TERMINAL_STATUSES:
        logger.info("run.already_finished", status=run.status.value)
        return False
    if resume is not None and run.status != RunStatus.AWAITING_USER:
        logger.warning("run.resume_ignored", status=run.status.value)
        return False
    if resume is None and run.status == RunStatus.AWAITING_USER:
        logger.info("run.awaiting_answer")
        return False
    return True


@asynccontextmanager
async def _scoped(deps: RunnerDeps, workspace_id: UUID) -> AsyncGenerator[AsyncSession]:
    """One short transaction scoped to the workspace; committed when the block ends."""
    async with deps.sessions() as session, session.begin():
        await set_workspace(session, workspace_id)
        yield session
