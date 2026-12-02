"""Agentic generation runs: start, observe, list.

POST creates a ``generation_run`` row and executes the design agent in a
background thread inside the API container (stage 1 of the monitoring
plan - an engine-worker/Redis executor can replace ``_execute_run``
later without changing the API). The per-step callback updates the
row's ``steps``/``last_action`` after every edit, so polling
``GET /{id}`` shows live progress while ``status`` is ``running``; a
confirmed run stores its model as an AppModel (dual-write RDF+JSON-LD)
and links it via ``app_model_id``.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlmodel import Session, func, select

from app.api.deps import CurrentUser, SessionDep
from app.api.routes.appmodels import convert_rdf_to_jsonld
from app.core.db import engine
from app.model_agent.environment import pellet_consistent
from app.model_agent.loop import OllamaEditDecider, agentic_generate
from app.model_agent.provenance import trajectory_graph
from app.models import (
    AppModel,
    GenerationRun,
    GenerationRunCreate,
    GenerationRunDetail,
    GenerationRunPublic,
    GenerationRunsPublic,
    ShapesDocument,
    get_datetime_utc,
)

router = APIRouter(prefix="/generator/agentic_runs", tags=["generation-runs"])
logger = logging.getLogger("ontoui_app")


def _execute_run(run_id: uuid.UUID) -> None:
    """Run the design agent for one row (called in a background thread).

    Opens its own short sessions: one to read the conditions, one per
    step update, one to store the results - the row is the single
    source of truth the frontend polls.
    """
    with Session(engine) as session:
        run = session.get(GenerationRun, run_id)
        if run is None:
            return
        shapes_ttl = run.shapes_ttl
        llm_model = run.llm_model
        schema_mode = run.schema_mode
        step_guard = run.step_guard
        max_steps = run.max_steps
        num_ctx = run.num_ctx

    def on_step(step: Any) -> None:
        with Session(engine) as step_session:
            row = step_session.get(GenerationRun, run_id)
            if row is None:
                return
            row.steps = step.index + 1
            row.last_action = step.action.describe()[:512]
            step_session.add(row)
            step_session.commit()

    try:
        decide = OllamaEditDecider(model=llm_model, num_ctx=num_ctx)
        result = agentic_generate(
            shapes_ttl,
            decide,
            max_steps=max_steps,
            schema_mode=schema_mode,
            step_guard=pellet_consistent if step_guard == "pellet" else None,
            on_step=on_step,
        )
        prov = trajectory_graph(
            result,
            shapes_ttl,
            llm_model=llm_model,
            schema_mode=schema_mode,
            step_guard=step_guard,
        ).serialize(format="turtle")
        report = result.to_dict() | {
            "schema": schema_mode,
            "model": llm_model,
            "step_guard": step_guard,
        }
        with Session(engine) as done_session:
            row = done_session.get(GenerationRun, run_id)
            if row is None:
                return
            row.status = "confirmed" if result.confirmed else "unconfirmed"
            row.outcome = result.transcript.reason
            row.steps = len(result.transcript.steps)
            row.report = report
            row.prov_ttl = prov
            row.finished_at = get_datetime_utc()
            if result.confirmed and result.model is not None and row.store_model:
                # Default title starts with the source shapes document, in
                # the same pattern the rule-based generator uses
                # ("<shapes> (rule-based vN)"); pasted-Turtle runs have no
                # document to name, so they keep the generic fallback.
                shapes_doc = (
                    done_session.get(ShapesDocument, row.shapes_id)
                    if row.shapes_id
                    else None
                )
                default_title = (
                    f"{shapes_doc.name} (agentic design, {llm_model})"
                    if shapes_doc
                    else f"Agentic design ({llm_model})"
                )
                app_model = AppModel(
                    title=row.title or default_title,
                    description=f"Agentically designed; generation run {run_id}",
                    knowledge_graph_rdf=result.model.rdf,
                    knowledge_graph_json=convert_rdf_to_jsonld(result.model.rdf),
                    owner_id=row.owner_id,
                    shapes_id=row.shapes_id,
                    generation_method=f"llm:{llm_model}",
                )
                done_session.add(app_model)
                done_session.flush()
                row.app_model_id = app_model.id
            done_session.add(row)
            done_session.commit()
    except Exception as exc:  # the row must always reach a final state
        logger.exception("generation run %s failed", run_id)
        with Session(engine) as error_session:
            row = error_session.get(GenerationRun, run_id)
            if row is not None:
                row.status = "error"
                row.outcome = str(exc)[:2000]
                row.finished_at = get_datetime_utc()
                error_session.add(row)
                error_session.commit()


@router.post("/", response_model=GenerationRunPublic)
def start_generation_run(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
    run_in: GenerationRunCreate,
) -> Any:
    """Create a run row and start the design agent in the background."""
    shapes_ttl = run_in.shapes_ttl
    if run_in.shapes_id is not None:
        document = session.get(ShapesDocument, run_in.shapes_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Shapes document not found")
        if not (
            document.owner_id == current_user.id
            or getattr(document, "is_public", False)
            or current_user.is_superuser
        ):
            raise HTTPException(status_code=403, detail="Not enough permissions")
        shapes_ttl = document.content
    if not shapes_ttl or not shapes_ttl.strip():
        raise HTTPException(status_code=422, detail="Provide shapes_ttl or shapes_id")

    run = GenerationRun.model_validate(
        run_in.model_dump(exclude={"shapes_ttl"}),
        update={
            "owner_id": current_user.id,
            "shapes_ttl": shapes_ttl,
            "status": "running",
        },
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    background_tasks.add_task(_execute_run, run.id)
    return run


@router.get("/", response_model=GenerationRunsPublic)
def list_generation_runs(
    session: SessionDep,
    current_user: CurrentUser,
    skip: int = 0,
    limit: int = 50,
) -> Any:
    """The caller's runs (all runs for a superuser), newest first."""
    query = select(GenerationRun)
    count_query = select(func.count()).select_from(GenerationRun)
    if not current_user.is_superuser:
        query = query.where(GenerationRun.owner_id == current_user.id)
        count_query = count_query.where(GenerationRun.owner_id == current_user.id)
    count = session.exec(count_query).one()
    runs = session.exec(
        query.order_by(GenerationRun.started_at.desc())  # type: ignore[union-attr]
        .offset(skip)
        .limit(limit)
    ).all()
    return GenerationRunsPublic(data=runs, count=count)


@router.get("/{run_id}", response_model=GenerationRunDetail)
def read_generation_run(
    session: SessionDep, current_user: CurrentUser, run_id: uuid.UUID
) -> Any:
    """One run with its full report and PROV trajectory."""
    run = session.get(GenerationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Generation run not found")
    if run.owner_id != current_user.id and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Not enough permissions")
    return run
