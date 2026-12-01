"""Workflow soundness of a FAM's BBO process (the third checker, Part E).

Petri-net-style soundness (van der Aalst), adapted to the FAM's BBO layer
and checked per container - the main ``bbo:Process`` and, recursively,
every ``bbo:SubProcess``:

* exactly one start event and at least one end event;
* no dangling sequence flows (both endpoints must be flow nodes of the
  SAME container - the BPMN export only warns and drops such flows, here
  they are a hard violation);
* every flow node is reachable from the start event (no dead activity);
* from every flow node some end event is reachable (option to complete -
  in particular, every loop has an exit).

The FAM meta-shapes approximate reachability structurally (M5); this
module proves it by traversal. In temporal-logic terms these are CTL
reachability patterns (``EF task``, ``AG EF end``), which collapse to
plain forward/backward graph search here - no model checker needed.
Pure graph analysis, no reasoner, no simulation: it runs in
microseconds and sits FIRST in the checker cascade.
"""

from __future__ import annotations

from collections import deque

from rdflib import RDF, Graph, Namespace, URIRef

BBO = Namespace("https://www.irit.fr/recherches/MELODI/ontologies/BBO#")

_START_TYPES = (BBO.ProcessStartEvent, BBO.SubProcessStartEvent, BBO.StartEvent)
_END_TYPES = (BBO.EndEvent,)
#: Everything that participates in the token flow; other members of a
#: container (data objects, conditions) are ignored, as in the BPMN export.
_NODE_TYPES = frozenset(
    (
        BBO.SubProcess,
        *_START_TYPES,
        *_END_TYPES,
        BBO.UserTask,
        BBO.ScriptTask,
        BBO.Task,
        BBO.ExclusiveGateway,
        BBO.Gateway,
    )
)


def check_workflow_soundness(graph: Graph) -> list[str]:
    """Every soundness violation of the model's workflow; ``[]`` = sound.

    Each message names its container and node, so a red verdict can be
    acted on directly (the checker contract of the repair loop).
    """
    processes = [
        p
        for p in graph.subjects(RDF.type, BBO.Process)
        if (p, RDF.type, BBO.SubProcess) not in graph
    ]
    if not processes:
        return ["the model contains no bbo:Process"]
    problems: list[str] = []
    for process in sorted(processes):
        _check_container(graph, process, problems)
    return problems


def _local(iri: URIRef) -> str:
    s = str(iri)
    return s.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _reachable(edges: dict[URIRef, list[URIRef]], roots: list[URIRef]) -> set[URIRef]:
    seen = set(roots)
    queue = deque(roots)
    while queue:
        for nxt in edges.get(queue.popleft(), ()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def _check_container(graph: Graph, container: URIRef, problems: list[str]) -> None:
    nodes: set[URIRef] = set()
    subprocesses: list[URIRef] = []
    flows: list[tuple[URIRef, URIRef, URIRef]] = []
    for member in graph.subjects(BBO.has_container, container):
        if not isinstance(member, URIRef):
            continue
        source = graph.value(member, BBO.has_sourceRef)
        target = graph.value(member, BBO.has_targetRef)
        if isinstance(source, URIRef) and isinstance(target, URIRef):
            flows.append((member, source, target))
            continue
        types = set(graph.objects(member, RDF.type))
        if not types & _NODE_TYPES:
            continue
        nodes.add(member)
        if BBO.SubProcess in types:
            subprocesses.append(member)

    name = _local(container)
    starts = sorted(
        n for n in nodes if set(graph.objects(n, RDF.type)) & set(_START_TYPES)
    )
    ends = sorted(n for n in nodes if set(graph.objects(n, RDF.type)) & set(_END_TYPES))
    if len(starts) != 1:
        problems.append(
            f"{name}: expected exactly one start event, found {len(starts)}"
        )
    if not ends:
        problems.append(f"{name}: no end event")

    forward: dict[URIRef, list[URIRef]] = {}
    backward: dict[URIRef, list[URIRef]] = {}
    for flow, source, target in sorted(flows):
        if source not in nodes or target not in nodes:
            problems.append(
                f"{name}: sequence flow {_local(flow)} dangles - its source "
                "or target is not a flow node of this container"
            )
            continue
        forward.setdefault(source, []).append(target)
        backward.setdefault(target, []).append(source)

    if starts:
        for node in sorted(nodes - _reachable(forward, starts)):
            problems.append(
                f"{name}: {_local(node)} is unreachable from the start "
                "event (dead activity)"
            )
    if ends:
        completing = _reachable(backward, ends)
        for node in sorted(nodes - completing):
            problems.append(
                f"{name}: no end event is reachable from {_local(node)} "
                "(a loop or branch without exit)"
            )

    for sub in sorted(subprocesses):
        _check_container(graph, sub, problems)
