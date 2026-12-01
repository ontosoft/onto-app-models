"""Workflow-soundness checker: generated FAMs are sound, broken ones say why.

The checker is pure graph traversal (no reasoner, no simulation), so these
tests pin three properties: both example models pass (regression anchor for
the cascade's new first checker), an injected orphan task is reported as a
dead activity without a completion path, and a hand-built loop without an
exit produces both reachability families of messages.
"""

from __future__ import annotations

from pathlib import Path

from rdflib import RDF, Graph, Namespace, URIRef

from app.model_generator.editing import EditSession
from app.model_generator.soundness import BBO, check_workflow_soundness

EXAMPLES = Path(__file__).parent.parent / "model_generator" / "examples"


def _rendered(name: str) -> Graph:
    shapes = (EXAMPLES / name).read_text(encoding="utf-8")
    generated = EditSession.from_shacl(shapes).render()
    graph = Graph()
    graph.parse(data=generated.rdf, format="turtle")
    return graph


def test_generated_models_are_sound() -> None:
    for name in ("restaurant.shapes.ttl", "conference.shapes.ttl"):
        assert check_workflow_soundness(_rendered(name)) == [], name


def test_orphan_task_is_a_dead_activity_without_completion() -> None:
    graph = _rendered("restaurant.shapes.ttl")
    main = next(
        p
        for p in graph.subjects(RDF.type, BBO.Process)
        if (p, RDF.type, BBO.SubProcess) not in graph
    )
    orphan = URIRef("http://example.org/orphan_task")
    graph.add((orphan, RDF.type, BBO.UserTask))
    graph.add((orphan, BBO.has_container, main))

    problems = check_workflow_soundness(graph)
    assert any("orphan_task" in p and "dead activity" in p for p in problems)
    assert any("orphan_task" in p and "no end event" in p for p in problems)


def test_loop_without_exit_is_reported() -> None:
    """start -> a -> b -> a, with the end event never wired in: the end is
    a dead activity AND no node in the loop can complete."""
    ex = Namespace("http://example.org/")
    graph = Graph()
    graph.add((ex.proc, RDF.type, BBO.Process))

    def node(iri: URIRef, cls: URIRef) -> None:
        graph.add((iri, RDF.type, cls))
        graph.add((iri, BBO.has_container, ex.proc))

    def flow(iri: URIRef, source: URIRef, target: URIRef) -> None:
        graph.add((iri, BBO.has_container, ex.proc))
        graph.add((iri, BBO.has_sourceRef, source))
        graph.add((iri, BBO.has_targetRef, target))

    node(ex.start, BBO.ProcessStartEvent)
    node(ex.a, BBO.UserTask)
    node(ex.b, BBO.UserTask)
    node(ex.end, BBO.EndEvent)
    flow(ex.f1, ex.start, ex.a)
    flow(ex.f2, ex.a, ex.b)
    flow(ex.f3, ex.b, ex.a)

    problems = check_workflow_soundness(graph)
    assert any(
        "end is unreachable" in p or ("end" in p and "dead activity" in p)
        for p in problems
    )
    assert any("without exit" in p for p in problems)
