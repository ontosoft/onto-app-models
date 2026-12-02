"""Normalize third-party SHACL shapes into the generator's input conventions.

Real-world application profiles (SEMIC Core Vocabularies, DCAT-AP, ...) are
valid SHACL but follow authoring conventions the reader does not expect:
one property shape PER CONSTRAINT instead of per path, empty "marker" node
shapes that only name a range, and datatypes the runtime cannot honour.
Every rewrite here is justified by validation semantics: several property
shapes on one path are an implicit conjunction, so merging them changes
nothing a validator would report; the other rules replace constructs the
downstream toolchain cannot execute (forms for datatypes, language-tagged
round-trips, xsd:date under the OWL 2 datatype map).

Rules, in order:

1. Merge all property shapes of a node shape that share one ``sh:path``
   (otherwise each becomes a separate, duplicated form field).
2. Rewrite relations whose target is a marker shape (a node shape without
   properties) into plain fields: a datatype marker becomes ``sh:datatype``,
   a class marker (e.g. skos:Concept) a plain ``xsd:string`` field - the
   engine has no IRI-input widget yet, and an ``sh:nodeKind sh:IRI``
   constraint no text input can satisfy would make every cooperative run
   fail (seen in run 22; a vocabulary picker is the backlogged upgrade).
   A ``sh:class`` that a non-empty shape also targets stays a real
   relation.
3. Drop the marker shapes themselves - they would render as empty forms.
4. Rewrite datatypes: ``xsd:date`` -> ``xsd:dateTime`` (xsd:date is not in
   the OWL 2 datatype map, so the reasoners reject it), ``rdf:langString``
   and ``rdfs:Literal`` -> ``xsd:string`` (the runner stores plain strings,
   which never satisfy a langString constraint on the round trip).

The shapes document the user stored is never touched: callers parse it into
a Graph and normalize that in-memory copy. The returned report lists every
change, so nothing happens silently - it is also the honest "what did this
corpus need" statement for the evaluation.
"""

from __future__ import annotations

import logging

from rdflib import RDF, RDFS, XSD, Graph
from rdflib.term import Node

from .shacl_reader import SH, _local

logger = logging.getLogger("ontoui_app")

# Datatype-valued marker targets that map to a different field datatype.
_DATATYPE_REWRITES = {
    XSD.date: XSD.dateTime,
    RDF.langString: XSD.string,
    RDFS.Literal: XSD.string,
}


def _is_datatype(term: Node) -> bool:
    return str(term).startswith(str(XSD)) or term in (RDF.langString, RDFS.Literal)


def normalize_shapes(graph: Graph) -> tuple[Graph, list[str]]:
    """Normalize ``graph`` in place; return it plus a report of every change.

    A file already following the generator's conventions (such as the
    bundled examples) passes through untouched with an empty report.
    """
    report: list[str] = []
    _merge_property_shapes(graph, report)
    _rewrite_marker_references(graph, report)
    _drop_marker_shapes(graph, report)
    _rewrite_datatypes(graph, report)
    for line in report:
        logger.info(f"shapes normalization: {line}")
    return graph, report


def _merge_property_shapes(graph: Graph, report: list[str]) -> None:
    """Rule 1: one property shape per (node shape, path).

    The first shape in deterministic order survives and receives every
    predicate-object pair of the others; the reader then sees one field
    (or one relation - sh:node/sh:class on the merged shape still wins).
    """
    for shape in sorted(graph.subjects(RDF.type, SH.NodeShape), key=str):
        by_path: dict[Node, list[Node]] = {}
        for ps in sorted(graph.objects(shape, SH.property), key=str):
            path = graph.value(ps, SH.path)
            if path is not None:
                by_path.setdefault(path, []).append(ps)
        for path, group in sorted(by_path.items(), key=lambda kv: str(kv[0])):
            if len(group) < 2:
                continue
            keeper, *rest = group
            for ps in rest:
                for pred, obj in graph.predicate_objects(ps):
                    graph.add((keeper, pred, obj))
                graph.remove((ps, None, None))
                graph.remove((shape, SH.property, ps))
            report.append(
                f"{_local(shape)}: merged {len(group)} property shapes "
                f"for path {_local(path)}"
            )


def _marker_shapes(graph: Graph) -> dict[Node, Node | None]:
    """Node shapes without any sh:property, mapped to their target class."""
    return {
        shape: graph.value(shape, SH.targetClass)
        for shape in graph.subjects(RDF.type, SH.NodeShape)
        if graph.value(shape, SH.property) is None
    }


def _rewrite_marker_references(graph: Graph, report: list[str]) -> None:
    """Rule 2: a relation into a marker shape becomes a plain field."""
    markers = _marker_shapes(graph)
    non_empty_classes = {
        cls
        for shape in graph.subjects(RDF.type, SH.NodeShape)
        if shape not in markers
        for cls in graph.objects(shape, SH.targetClass)
    }
    # Classes only a marker shape targets: sh:class references to them can
    # never resolve to a real form, so they are rewritten too.
    marker_classes = {
        cls for cls in markers.values() if cls is not None
    } - non_empty_classes

    for ps in sorted(set(graph.subjects(SH.path, None)), key=str):
        node = graph.value(ps, SH.node)
        cls = graph.value(ps, SH["class"])
        if node in markers:
            target = markers[node]
            graph.remove((ps, SH.node, None))
        elif cls in marker_classes:
            target = cls
            graph.remove((ps, SH["class"], None))
        else:
            continue
        path = graph.value(ps, SH.path)
        if target is not None and _is_datatype(target):
            datatype = _DATATYPE_REWRITES.get(target, target)
            graph.add((ps, SH.datatype, datatype))
            report.append(
                f"path {_local(path)}: relation to marker shape rewritten "
                f"to a {_local(datatype)} field"
            )
        else:
            # Class marker (skos:Concept & co.): a free-text field is the
            # only rendering the engine can execute today; a nodeKind-IRI
            # constraint would be unsatisfiable through a text input.
            graph.remove((ps, SH.nodeKind, None))
            graph.add((ps, SH.datatype, XSD.string))
            report.append(
                f"path {_local(path)}: relation to marker shape for "
                f"{_local(target) if target else '(no class)'} rewritten "
                "to a text field (vocabulary picker is future work)"
            )


def _drop_marker_shapes(graph: Graph, report: list[str]) -> None:
    """Rule 3: remove the marker shapes and every reference to them."""
    markers = _marker_shapes(graph)
    for shape in sorted(markers, key=str):
        graph.remove((shape, None, None))
        graph.remove((None, None, shape))
    if markers:
        names = ", ".join(sorted(_local(s) for s in markers))
        report.append(f"dropped {len(markers)} empty marker shape(s): {names}")


def _rewrite_datatypes(graph: Graph, report: list[str]) -> None:
    """Rule 4: replace datatypes the runtime cannot honour."""
    for old, new in _DATATYPE_REWRITES.items():
        rewritten = list(graph.subjects(SH.datatype, old))
        for ps in rewritten:
            graph.remove((ps, SH.datatype, old))
            graph.add((ps, SH.datatype, new))
        if rewritten:
            report.append(
                f"rewrote sh:datatype {_local(old)} -> {_local(new)} "
                f"on {len(rewritten)} property shape(s)"
            )
