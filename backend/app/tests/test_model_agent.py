"""Design-loop contract: scripted edits -> checker cascade -> confirmation.

The LLM is replaced by scripted deciders (CI needs no Ollama), so these
tests pin the loop's four properties: a sensible edit sequence ends in a
CONFIRMED model through the REAL checker cascade; agent mistakes become
corrective feedback instead of crashes; a red checker triggers a repair
round whose report reaches the next observation; and the repair budget
caps an unfixable candidate.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.model_agent import EDIT_SCHEMA, EditAction, agentic_generate

EXAMPLES = Path(__file__).parent.parent / "model_generator" / "examples"


def _restaurant_shapes() -> str:
    return (EXAMPLES / "restaurant.shapes.ttl").read_text(encoding="utf-8")


class ScriptedDecider:
    """Replay a fixed action list; repeat the last one when exhausted
    (an exhausted script keeps answering 'done', like a satisfied agent)."""

    def __init__(self, actions: list[dict[str, Any]]) -> None:
        self._actions = actions
        self._index = 0
        #: The schema handed in per step - lets tests pin the loop's
        #: dynamic/static schema contract.
        self.schemas: list[dict[str, Any] | None] = []

    def __call__(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any] | None = None,
    ) -> tuple[EditAction, int]:
        self.schemas.append(schema)
        data = self._actions[min(self._index, len(self._actions) - 1)]
        self._index += 1
        return EditAction.from_dict(data), 0


def _stub_green(fam_ttl: str, shapes_ttl: str) -> tuple[bool, str]:
    return True, "stub: green"


def test_scripted_design_run_is_confirmed_by_the_real_checkers() -> None:
    """Green path end to end: group Price+Description, then done - through
    the REAL cascade (Pellet consistency + both scripted engine runs)."""
    decide = ScriptedDecider(
        [
            {
                "action": "group_fields",
                "fields": ["Price", "Description"],
                "reasoning": "price and description describe the same dish",
            },
            {"action": "done", "rationale": "grouped, rest is fine"},
        ]
    )
    result = agentic_generate(_restaurant_shapes(), decide)

    assert result.confirmed, result.transcript.reason
    assert result.model is not None
    assert "dish_row_0" in result.model.rdf
    assert result.repair_rounds == 0
    assert result.transcript.verdict == "pass"
    assert len(result.transcript.steps) == 2
    # Every checker of the single 'done' attempt went green.
    assert all(entry["passed"] for entry in result.checker_reports[0])


def test_agent_mistakes_become_feedback_not_crashes() -> None:
    """An unknown field and an unknown action are answered with corrective
    outcome texts; the session survives and the run still confirms."""
    decide = ScriptedDecider(
        [
            {"action": "reorder_field", "field": "No such field", "position": 0},
            {"action": "make_coffee"},
            {"action": "reorder_field", "field": "Dish name"},  # missing position
            {"action": "done", "rationale": "giving up on edits"},
        ]
    )
    result = agentic_generate(_restaurant_shapes(), decide, checkers=(_stub_green,))

    outcomes = [step.outcome for step in result.transcript.steps]
    assert "no field named" in outcomes[0]
    assert "unknown action" in outcomes[1]
    assert "needs 'field' and 'position'" in outcomes[2]
    assert result.confirmed


def test_red_checker_feeds_repair_round() -> None:
    """A checker that rejects the first 'done' puts its report into the
    next observation; the second 'done' then confirms."""
    calls = {"n": 0}

    def red_then_green(fam_ttl: str, shapes_ttl: str) -> tuple[bool, str]:
        calls["n"] += 1
        if calls["n"] == 1:
            return False, "synthetic-red: the first candidate is rejected"
        return True, "green now"

    decide = ScriptedDecider(
        [
            {"action": "done", "rationale": "first try"},
            {"action": "done", "rationale": "second try"},
        ]
    )
    result = agentic_generate(_restaurant_shapes(), decide, checkers=(red_then_green,))

    assert result.repair_rounds == 1
    assert result.confirmed
    # The red report reached the agent as repair feedback.
    second_observation = result.transcript.steps[1].observation
    assert "REPAIR FEEDBACK" in second_observation
    assert "synthetic-red" in second_observation
    assert len(result.checker_reports) == 2


def test_repair_budget_caps_an_unfixable_candidate() -> None:
    def always_red(fam_ttl: str, shapes_ttl: str) -> tuple[bool, str]:
        return False, "synthetic-red: never good enough"

    decide = ScriptedDecider([{"action": "done", "rationale": "try"}])
    result = agentic_generate(
        _restaurant_shapes(),
        decide,
        checkers=(always_red,),
        max_repair_rounds=2,
    )

    assert not result.confirmed
    assert result.model is None
    assert result.repair_rounds == 2
    assert result.transcript.verdict == "fail"
    assert not result.transcript.aborted
    assert "repair budget" in result.transcript.reason


def test_edit_action_schema_and_describe() -> None:
    """from_dict tolerates junk; describe carries the parameters (the loop's
    repeat guard compares these strings); the schema enum names exactly the
    actions the environment dispatches."""
    empty = EditAction.from_dict({})
    assert empty.action == ""
    assert "unknown action" in empty.describe()

    coerced = EditAction.from_dict(
        {"action": "reorder_field", "field": "Price", "position": "2"}
    )
    assert coerced.position == 2
    assert 'move field "Price" to position 2' == coerced.describe()

    grouped = EditAction.from_dict(
        {"action": "group_fields", "fields": ["Price", "Description"]}
    )
    assert 'group fields "Price", "Description" into one row' == grouped.describe()

    assert set(EDIT_SCHEMA["properties"]["action"]["enum"]) == {
        "reorder_field",
        "group_fields",
        "move_entity",
        "set_loop",
        "add_relation",
        "remove_relation",
        "inspect",
        "done",
    }


def test_step_guard_rolls_back_a_red_edit() -> None:
    """Ladder rung 2: a mutating edit the guard vetoes is rolled back and
    explained; with no guard (None) the same edit sticks. The stub guard
    exercises the transaction mechanics without Java/Pellet."""
    from app.model_agent.environment import EditEnv
    from app.model_generator.editing import EditSession

    shapes = _restaurant_shapes()
    session = EditSession.from_shacl(shapes)
    env = EditEnv(
        session,
        shapes,
        step_guard=lambda fam_ttl, shapes_ttl: (False, "stub veto"),
    )

    before = session.summary()
    outcome = env.apply(
        EditAction(action="group_fields", fields=["Price", "Description"])
    )
    assert "rejected by the step guard" in outcome
    assert "stub veto" in outcome
    assert "rolled back" in outcome
    assert session.summary() == before
    assert env.guard_rejections == 1


def test_trajectory_provenance_graph() -> None:
    """Rung 4: the edit trajectory becomes a queryable PROV-O graph -
    one DesignRun, one EditStep per step chained via wasInformedBy, the
    confirmed model wasGeneratedBy the run, and SPARQL can ask which
    step grouped fields."""
    from rdflib import RDF
    from rdflib.namespace import PROV

    from app.model_agent.provenance import EDIT, trajectory_graph

    shapes = _restaurant_shapes()
    decide = ScriptedDecider(
        [
            {"action": "group_fields", "fields": ["Price", "Description"]},
            {"action": "done", "rationale": "ok"},
        ]
    )
    result = agentic_generate(shapes, decide, checkers=(_stub_green,))
    graph = trajectory_graph(
        result,
        shapes,
        llm_model="scripted",
        schema_mode="dynamic",
        step_guard="off",
    )

    runs = list(graph.subjects(RDF.type, EDIT.DesignRun))
    assert len(runs) == 1
    steps = list(graph.subjects(RDF.type, EDIT.EditStep))
    assert len(steps) == 2
    assert len(list(graph.subject_objects(PROV.wasInformedBy))) == 1
    assert len(list(graph.subjects(PROV.wasGeneratedBy, runs[0]))) == 1

    grouped = list(
        graph.query(
            "SELECT ?s WHERE { ?s <https://w3id.org/ontoui-edit#action> "
            "'group_fields' }"
        )
    )
    assert len(grouped) == 1


def test_cycle_detector_warns_then_aborts() -> None:
    """Moving a form back and forth changes the state every step, so
    neither the repeat guard nor the no-op nudge fires - the cycle
    detector must warn on the second visit of a state and abort on the
    third (run 18 burned 9 steps circling a form through 4 positions)."""
    shapes = _restaurant_shapes()
    decide = ScriptedDecider(
        [
            {"action": "move_entity", "entity": "menu", "position": 2},
            {"action": "move_entity", "entity": "menu", "position": 1},
            {"action": "move_entity", "entity": "menu", "position": 2},
            {"action": "move_entity", "entity": "menu", "position": 1},
        ]
    )
    result = agentic_generate(shapes, decide, checkers=(_stub_green,))
    transcript = result.transcript
    assert transcript.aborted
    assert "same state" in (transcript.reason or "")
    # Second visits of the draft state / the moved state carry the note.
    assert "going in circles" in transcript.steps[1].outcome
    assert "going in circles" in transcript.steps[2].outcome
    assert len(transcript.steps) == 4


def test_noop_edits_nudge_towards_done() -> None:
    """An accepted edit that changes nothing must say so and point to
    'done' instead of repeating a plain 'ok' (run 15: the agent looped on
    an already-existing group until the repeat guard killed the run)."""
    from app.model_agent.environment import EditEnv
    from app.model_generator.editing import EditSession

    shapes = _restaurant_shapes()
    session = EditSession.from_shacl(shapes)
    env = EditEnv(session, shapes)

    first = env.apply(
        EditAction(action="group_fields", fields=["Price", "Description"])
    )
    assert first == "ok - the fields now share one horizontal row"
    again = env.apply(
        EditAction(action="group_fields", fields=["Price", "Description"])
    )
    assert "nothing changed" in again
    assert "'done'" in again


def test_dynamic_schema_tracks_the_session_state() -> None:
    """The per-step schema enumerates exactly the names that currently
    exist, follows mutations, and leaves the static EDIT_SCHEMA untouched;
    the static ablation condition hands the constant to the decider."""
    from app.model_agent.environment import EditEnv
    from app.model_generator.editing import EditSession

    shapes = _restaurant_shapes()
    session = EditSession.from_shacl(shapes)
    env = EditEnv(session, shapes)

    schema = env.edit_schema()
    props = schema["properties"]
    names = [ent.iri_token for ent in session.entities]
    labels = [prop.label for ent in session.entities for prop in ent.properties]
    assert props["entity"]["enum"] == names
    assert props["source"]["enum"] == names
    assert props["target"]["enum"] == names
    assert props["field"]["enum"] == labels
    assert props["fields"]["items"]["enum"] == labels
    assert "Price" in labels
    assert props["position"]["minimum"] == 0
    assert props["position"]["maximum"] >= 1
    # The static base schema must stay enum-free (the ablation baseline).
    assert "enum" not in EDIT_SCHEMA["properties"]["field"]

    # A mutation is reflected in the next build.
    session.move_entity(names[-1], 0)
    assert env.edit_schema()["properties"]["entity"]["enum"][0] == names[-1]

    # The loop hands the chosen condition to the decider.
    dynamic = ScriptedDecider([{"action": "done", "rationale": "ok"}])
    agentic_generate(shapes, dynamic, checkers=(_stub_green,))
    assert "enum" in dynamic.schemas[0]["properties"]["entity"]  # type: ignore[index]

    static = ScriptedDecider([{"action": "done", "rationale": "ok"}])
    agentic_generate(shapes, static, checkers=(_stub_green,), schema_mode="static")
    assert static.schemas[0] is EDIT_SCHEMA


def test_masked_schema_is_the_admissible_action_menu() -> None:
    """Rung 3: a oneOf branch per admissible action; group branches are
    scoped to ONE form's labels, remove_relation enumerates only existing
    relation IRIs per source, and 'position' is required only where it
    belongs."""
    from app.model_agent.environment import EditEnv
    from app.model_generator.editing import EditSession

    shapes = _restaurant_shapes()
    session = EditSession.from_shacl(shapes)
    env = EditEnv(session, shapes)

    schema = env.masked_schema()
    by_action: dict[str, list[dict[str, Any]]] = {}
    for branch in schema["oneOf"]:
        name = branch["properties"]["action"]["enum"][0]
        by_action.setdefault(name, []).append(branch)

    # Group branches: one per form with >= 2 fields, scoped to its labels.
    per_form = by_action["group_fields"][0]["properties"]["fields"]["oneOf"]
    assert [b["items"]["enum"] for b in per_form] == [
        [p.label for p in ent.properties]
        for ent in session.entities
        if len(ent.properties) >= 2
    ]

    # remove_relation: one branch per source, only its existing IRIs.
    assert {
        b["properties"]["source"]["enum"][0]: b["properties"]["property_iri"]["enum"]
        for b in by_action["remove_relation"]
    } == {
        ent.iri_token: [rel.path for rel in ent.relationships]
        for ent in session.entities
        if ent.relationships
    }

    # Per-branch required lists replace the flat schema's position hack.
    assert "position" in by_action["reorder_field"][0]["required"]
    assert "position" in by_action["move_entity"][0]["required"]
    assert "position" not in by_action["done"][0]["required"]
    assert "inspect" in by_action

    # The loop hands the masked menu to the decider.
    masked = ScriptedDecider([{"action": "done", "rationale": "ok"}])
    agentic_generate(shapes, masked, checkers=(_stub_green,), schema_mode="masked")
    assert "oneOf" in masked.schemas[0]  # type: ignore[operator]


def test_masked_add_relation_menu_comes_from_the_shapes() -> None:
    """Rung 3b: add_relation branches enumerate only vocabulary-backed
    object properties the source does not already store (SPARQL over the
    input shapes); sh:maxCount 1 locks 'multiple' to false in the
    grammar."""
    from app.model_agent.environment import EditEnv
    from app.model_generator.editing import EditSession

    ttl = """
    @prefix sh:  <http://www.w3.org/ns/shacl#> .
    @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
    @prefix x:   <http://example.org/x/> .
    x:AShape a sh:NodeShape ; sh:targetClass x:A ; sh:order 0 ;
        sh:property [ sh:path x:aName ; sh:datatype xsd:string ;
                      sh:name "A name" ; sh:order 0 ] ;
        sh:property [ sh:path x:hasB ; sh:node x:BShape ;
                      sh:maxCount 1 ; sh:order 1 ] .
    x:BShape a sh:NodeShape ; sh:targetClass x:B ; sh:order 1 ;
        sh:property [ sh:path x:bName ; sh:datatype xsd:string ;
                      sh:name "B name" ; sh:order 0 ] .
    """
    session = EditSession.from_shacl(ttl)
    assert session.object_properties() == [("http://example.org/x/hasB", True)]

    # 'a' already stores hasB, so nothing is addable for it; after
    # removing the relation the menu offers the pair again, with
    # 'multiple' grammar-locked to false (sh:maxCount 1).
    env = EditEnv(session, ttl)
    adds = [
        b
        for b in env.masked_schema()["oneOf"]
        if b["properties"]["action"]["enum"][0] == "add_relation"
    ]
    assert ("a", "http://example.org/x/hasB") not in {
        (
            b["properties"]["source"]["enum"][0],
            b["properties"]["property_iri"]["enum"][0],
        )
        for b in adds
    }

    session.remove_relation("a", "http://example.org/x/hasB")
    adds = [
        b
        for b in env.masked_schema()["oneOf"]
        if b["properties"]["action"]["enum"][0] == "add_relation"
    ]
    menu = {
        (
            b["properties"]["source"]["enum"][0],
            b["properties"]["property_iri"]["enum"][0],
        ): b["properties"]["multiple"]
        for b in adds
    }
    assert menu[("a", "http://example.org/x/hasB")] == {
        "type": "boolean",
        "enum": [False],
    }


def test_masked_add_relation_scopes_source_and_target_by_domain_range() -> None:
    """Rung 3c: a property is offered only from sources whose class falls
    under a declared domain (incl. rdfs:subClassOf inheritance), and its
    target enum holds only entities under a declared range."""
    from app.model_agent.environment import EditEnv
    from app.model_generator.editing import EditSession

    ttl = """
    @prefix sh:   <http://www.w3.org/ns/shacl#> .
    @prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
    @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
    @prefix x:    <http://example.org/x/> .
    x:C rdfs:subClassOf x:A .
    x:AShape a sh:NodeShape ; sh:targetClass x:A ; sh:order 0 ;
        sh:property [ sh:path x:aName ; sh:datatype xsd:string ;
                      sh:name "A name" ; sh:order 0 ] ;
        sh:property [ sh:path x:hasB ; sh:node x:BShape ; sh:order 1 ] .
    x:BShape a sh:NodeShape ; sh:targetClass x:B ; sh:order 1 ;
        sh:property [ sh:path x:bName ; sh:datatype xsd:string ;
                      sh:name "B name" ; sh:order 0 ] .
    x:CShape a sh:NodeShape ; sh:targetClass x:C ; sh:order 2 ;
        sh:property [ sh:path x:cName ; sh:datatype xsd:string ;
                      sh:name "C name" ; sh:order 0 ] .
    """
    session = EditSession.from_shacl(ttl)
    assert session.relation_catalog() == {
        "http://example.org/x/hasB": (
            False,
            frozenset({"http://example.org/x/A"}),
            frozenset({"http://example.org/x/B"}),
        )
    }

    env = EditEnv(session, ttl)
    adds = [
        b
        for b in env.masked_schema()["oneOf"]
        if b["properties"]["action"]["enum"][0] == "add_relation"
    ]
    menu = {
        (
            b["properties"]["source"]["enum"][0],
            b["properties"]["property_iri"]["enum"][0],
        ): b["properties"]["target"]["enum"]
        for b in adds
    }
    # 'a' stores hasB already, 'b' (class B) falls under no domain of it;
    # 'c' inherits domain A via rdfs:subClassOf. Targets are range-scoped.
    assert menu == {("c", "http://example.org/x/hasB"): ["b"]}


def test_env_checkers_validate_against_normalized_shapes() -> None:
    """Run-22 regression: the EditSession builds the model from NORMALIZED
    shapes, so the environment's checkers must validate against the same
    contract. With the raw input instead, an rdf:langString field makes the
    green_light round trip permanently red (the runner stores untagged
    strings) - a failure no model edit can repair, so the agent flails
    until the repeat guard aborts. The environment therefore normalizes
    shapes_ttl once in __init__."""
    from app.model_agent.environment import EditEnv
    from app.model_generator.editing import EditSession

    ttl = """
    @prefix sh:  <http://www.w3.org/ns/shacl#> .
    @prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
    @prefix ex:  <http://example.org/x/> .

    ex:AShape a sh:NodeShape ; sh:targetClass ex:A ;
        sh:property [ sh:path ex:name ; sh:datatype rdf:langString ] .
    """
    env = EditEnv(EditSession.from_shacl(ttl), ttl)
    assert "langString" not in env.shapes_ttl
    assert "xsd:string" in env.shapes_ttl
