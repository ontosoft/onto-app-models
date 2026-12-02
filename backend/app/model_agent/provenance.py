"""Edit trajectories as RDF: PROV-O provenance for generated models (rung 4).

The JSON report records HOW a model came to be; this module lifts that
history into RDF so it is queryable and attachable to the artifact:

* the design run is a ``prov:Activity`` (``edit:DesignRun``) associated
  with the LLM as ``prov:SoftwareAgent`` and carrying the run conditions
  (schema mode, step guard, confirmed, repair/guard counters);
* the input shapes are a ``prov:Entity`` identified by content hash,
  ``prov:used`` by the run;
* every edit step is its own ``prov:Activity`` (``edit:EditStep``),
  chained with ``prov:wasInformedBy``, carrying the action name, its
  parameters, the LLM's reasoning sentence, the environment's outcome
  and the LLM latency;
* a confirmed model is a ``prov:Entity`` with ``prov:wasGeneratedBy``
  the run and ``prov:wasDerivedFrom`` the shapes.

With this, "which runs ever grouped a field called X?" or "which models
were designed under the masked schema?" become SPARQL queries over
standard vocabulary - the RDF side of the planned ``generation_run``
persistence.
"""

from __future__ import annotations

import hashlib
import uuid

from rdflib import RDF, RDFS, Graph, Literal, Namespace, URIRef
from rdflib.namespace import PROV

from app.model_generator.templates import DEFAULT_BASE

from .loop import AgenticResult

#: The edit-trajectory vocabulary. PLACEHOLDER IRI: the final published
#: namespace (purl/w3id, versioning) is the user's publishing decision -
#: renaming is this one constant.
EDIT = Namespace("https://w3id.org/ontoui-edit#")

#: EditAction parameters -> vocabulary terms, with their literal mapping.
_STRING_PARAMS = ("field", "entity", "source", "target", "rationale")
_BOOL_PARAMS = ("looped", "multiple")


def trajectory_graph(
    result: AgenticResult,
    shapes_ttl: str,
    *,
    llm_model: str,
    schema_mode: str,
    step_guard: str,
    base: str = DEFAULT_BASE,
) -> Graph:
    """The run's edit trajectory as a PROV-O graph."""
    g = Graph()
    g.bind("prov", PROV)
    g.bind("edit", EDIT)

    run_id = uuid.uuid4().hex[:12]

    def iri(fragment: str) -> URIRef:
        return URIRef(f"{base}prov/{run_id}/{fragment}")

    run = iri("run")
    g.add((run, RDF.type, PROV.Activity))
    g.add((run, RDF.type, EDIT.DesignRun))
    g.add((run, EDIT.schemaMode, Literal(schema_mode)))
    g.add((run, EDIT.stepGuard, Literal(step_guard)))
    g.add((run, EDIT.confirmed, Literal(result.confirmed)))
    g.add((run, EDIT.repairRounds, Literal(result.repair_rounds)))
    g.add((run, EDIT.guardRejections, Literal(result.guard_rejections)))

    agent = iri("agent")
    g.add((agent, RDF.type, PROV.SoftwareAgent))
    g.add((agent, RDFS.label, Literal(llm_model)))
    g.add((run, PROV.wasAssociatedWith, agent))

    shapes_entity = iri("shapes")
    g.add((shapes_entity, RDF.type, PROV.Entity))
    g.add(
        (
            shapes_entity,
            EDIT.sha256,
            Literal(hashlib.sha256(shapes_ttl.encode("utf-8")).hexdigest()),
        )
    )
    g.add((run, PROV.used, shapes_entity))

    previous: URIRef | None = None
    for step in result.transcript.steps:
        node = iri(f"step/{step.index}")
        g.add((node, RDF.type, PROV.Activity))
        g.add((node, RDF.type, EDIT.EditStep))
        g.add((node, EDIT.partOfRun, run))
        g.add((node, EDIT.stepIndex, Literal(step.index)))
        g.add((node, EDIT.llmMillis, Literal(step.llm_ms)))
        g.add((node, EDIT.outcome, Literal(step.outcome)))
        action = step.action
        g.add((node, EDIT.action, Literal(action.action)))
        if action.reasoning:
            g.add((node, EDIT.reasoning, Literal(action.reasoning)))
        for name in _STRING_PARAMS:
            value = getattr(action, name, None)
            if value is not None:
                g.add((node, EDIT[name], Literal(value)))
        for name in _BOOL_PARAMS:
            value = getattr(action, name, None)
            if value is not None:
                g.add((node, EDIT[name], Literal(bool(value))))
        if getattr(action, "position", None) is not None:
            g.add((node, EDIT.position, Literal(int(action.position))))
        for label in getattr(action, "fields", None) or ():
            g.add((node, EDIT.fieldLabel, Literal(label)))
        if getattr(action, "property_iri", None):
            g.add((node, EDIT.propertyIri, URIRef(action.property_iri)))
        if previous is not None:
            g.add((node, PROV.wasInformedBy, previous))
        previous = node

    if result.model is not None:
        model_entity = iri("model")
        g.add((model_entity, RDF.type, PROV.Entity))
        g.add((model_entity, PROV.wasGeneratedBy, run))
        g.add((model_entity, PROV.wasDerivedFrom, shapes_entity))
        g.add(
            (
                model_entity,
                EDIT.sha256,
                Literal(hashlib.sha256(result.model.rdf.encode("utf-8")).hexdigest()),
            )
        )
    return g
