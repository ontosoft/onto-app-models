"""generation_run API: start -> background execution -> polled result.

Runs against the real app + DB like test_appmodel_visibility. The design
agent itself is stubbed per monkeypatch with a REAL AgenticResult from a
scripted run (no Ollama): the tests pin the persistence choreography -
row created as running, background executor fills steps/report/prov,
a confirmed run stores and links an AppModel with the dual write.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.core.db import engine
from app.main import app
from app.model_agent.loop import agentic_generate
from app.models import AppModel, GenerationRun
from app.tests.test_model_agent import ScriptedDecider, _stub_green

client = TestClient(app)

GEN_URL = f"{settings.API_V1_STR}/generator/agentic_runs"
EXAMPLES = Path(__file__).parent.parent / "model_generator" / "examples"


def _superuser_headers() -> dict[str, str]:
    response = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={
            "username": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _cleanup(run_id: str) -> None:
    with Session(engine) as session:
        run = session.get(GenerationRun, run_id)
        if run is not None:
            if run.app_model_id is not None:
                model = session.get(AppModel, run.app_model_id)
                run.app_model_id = None
                session.add(run)
                session.flush()
                if model is not None:
                    session.delete(model)
            session.delete(run)
            session.commit()


def test_run_executes_stores_and_links_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.routes import generation_runs as route

    shapes = (EXAMPLES / "restaurant.shapes.ttl").read_text(encoding="utf-8")
    # A genuine AgenticResult, produced without any LLM.
    result = agentic_generate(
        shapes,
        ScriptedDecider(
            [
                {"action": "group_fields", "fields": ["Price", "Description"]},
                {"action": "done", "rationale": "ok"},
            ]
        ),
        checkers=(_stub_green,),
    )
    def fake_generate(*args, **kwargs):
        # Replay the scripted steps through the live-progress callback,
        # exactly like the real loop would.
        on_step = kwargs.get("on_step")
        if on_step is not None:
            for step in result.transcript.steps:
                on_step(step)
        return result

    monkeypatch.setattr(route, "agentic_generate", fake_generate)
    monkeypatch.setattr(route, "OllamaEditDecider", lambda **k: object())

    headers = _superuser_headers()
    response = client.post(
        f"{GEN_URL}/",
        headers=headers,
        json={"llm_model": "stub", "shapes_ttl": shapes, "title": "API test run"},
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["id"]
    # The response was serialized before the background task ran.
    assert response.json()["status"] == "running"

    try:
        # TestClient executes background tasks before returning, so the
        # run has already finished by now.
        detail = client.get(f"{GEN_URL}/{run_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["status"] == "confirmed"
        assert body["steps"] == 2
        assert body["last_action"].startswith("done")
        assert body["report"]["confirmed"] is True
        assert "prov:" in (body["prov_ttl"] or "") or "EditStep" in body["prov_ttl"]
        assert body["app_model_id"] is not None

        with Session(engine) as session:
            model = session.get(AppModel, body["app_model_id"])
            assert model is not None
            assert model.generation_method == "llm:stub"
            assert model.knowledge_graph_json  # dual write happened

        listing = client.get(f"{GEN_URL}/", headers=headers)
        assert listing.status_code == 200
        assert any(r["id"] == run_id for r in listing.json()["data"])
    finally:
        _cleanup(run_id)


def test_run_without_shapes_is_rejected() -> None:
    headers = _superuser_headers()
    response = client.post(f"{GEN_URL}/", headers=headers, json={"llm_model": "stub"})
    assert response.status_code == 422
