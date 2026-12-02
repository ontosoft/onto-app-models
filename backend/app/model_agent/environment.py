"""The design agent's environment: an EditSession behind the agent protocol.

Where the tester's ``ProtocolEnv`` wraps a RUNNING application (observe a
page, apply a click), this environment wraps a model UNDER CONSTRUCTION:
observe the IR summary, apply one edit operation. It satisfies the same
``Environment`` protocol from ``model_tester.agent_core`` - observe/apply/
finished - so loop, transcript and instrumentation stay shared between the
tester agent and the design agent.

The ``done`` action is where part D of the design draft lives: the session
renders, and the candidate runs through the checker cascade, cheapest
first. A red checker does not end the run - its report becomes the next
observation (repair feedback), until the repair budget is exhausted.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rdflib import Graph

from app.model_generator.builder import GeneratedModel
from app.model_generator.editing import EditError, EditSession
from app.model_generator.normalize import normalize_shapes
from app.model_generator.soundness import check_workflow_soundness
from app.model_tester import run_model_test
from app.model_tester.reasoning import check_trace_consistency
from app.model_tester.violations import DeterministicDecider

from .actions import (
    EDIT_SCHEMA,
    EditAction,
    build_edit_schema,
    build_masked_schema,
)

#: A checker: (fam_ttl, shapes_ttl) -> (ok, detail). The detail of a red
#: checker is fed back to the agent verbatim, so it must be specific enough
#: to act on (a validation report, a reasoner explanation, a failing oracle).
Checker = Callable[[str, str], tuple[bool, str]]


def workflow_sound(fam_ttl: str, shapes_ttl: str) -> tuple[bool, str]:
    """Checker 0: the BBO workflow is sound (pure graph traversal, ~ms).

    Van-der-Aalst-style soundness over the process layer: one start and
    an end per container, no dangling flows, every node reachable from
    the start, an end reachable from every node (loops can exit). The
    cheapest checker in the cascade, so it runs first; see
    ``model_generator/soundness.py``.
    """
    graph = Graph()
    graph.parse(data=fam_ttl, format="turtle")
    problems = check_workflow_soundness(graph)
    if problems:
        return False, "workflow soundness violated: " + "; ".join(problems)
    return True, (
        "the workflow is sound (every node reachable, completion always possible)"
    )


def pellet_consistent(fam_ttl: str, shapes_ttl: str) -> tuple[bool, str]:
    """Checker 1: the model alone is OWL-DL-consistent (no trace).

    An empty trace makes ``check_trace_consistency`` a pure model audit:
    OBOP's V 0.2 TBox (disjointness, functionality, domains/ranges) against
    the generated individuals. ~2 s with Pellet; catches category confusion
    the meta-shapes cannot (they check structure, not vocabulary logic).
    """
    consistent, detail = check_trace_consistency(fam_ttl, [])
    return consistent, detail or "the model is DL-consistent"


def green_light(fam_ttl: str, shapes_ttl: str) -> tuple[bool, str]:
    """Checker 2: the full model_tester green light, both modes scripted.

    Runs the generated application end to end with the deterministic
    deciders (cooperative: valid data to completion; adversarial: one
    declared-invalid submit must be rejected). ``dl_oracle=False`` because
    checker 1 already proved the model itself consistent - rerunning Pellet
    over model+trace here would double the wall clock for little gain; it
    stays available for confirmation-grade runs via the tester CLI.
    """
    for mode in ("cooperative", "adversarial"):
        decider = DeterministicDecider(shapes_ttl, adversarial=(mode == "adversarial"))
        if mode == "adversarial" and not decider.can_violate:
            # Vacuously green: the shapes declare no violable constraint,
            # so no invalid submit exists that the application could
            # reject. (The cooperative mode has already passed here.)
            return True, (
                "green light (cooperative); adversarial skipped: the shapes "
                "declare no violable constraint, so no invalid submit can "
                "be constructed"
            )
        report = run_model_test(fam_ttl, shapes_ttl, mode, decider, dl_oracle=False)
        if report.passed:
            continue
        # Collect what actually went red: failing oracles first, then the
        # transcript's own abort/fail reason, plus the last step so the
        # agent sees WHERE the run stood when it went wrong.
        reasons = [f"{o.name}: {o.detail}" for o in report.oracles if not o.passed]
        if report.transcript and report.transcript.reason:
            reasons.append(report.transcript.reason)
        tail = ""
        if report.transcript and report.transcript.steps:
            last = report.transcript.steps[-1]
            tail = f" Last step: {last.action.describe()} -> {last.outcome}"
        return False, f"{mode} run failed - {'; '.join(reasons)}.{tail}"
    return True, "green light in both modes"


#: Part D order: cheapest first, stop at the first red. (The FAM meta-shapes
#: need no entry here - they are a post-condition inside render() itself.)
DEFAULT_CHECKERS: tuple[Checker, ...] = (
    workflow_sound,
    pellet_consistent,
    green_light,
)


class EditEnv:
    """Implements the agent ``Environment`` protocol over an EditSession.

    ``apply`` never raises for agent mistakes: an :class:`EditError` or a
    missing parameter comes back as a corrective outcome text that the loop
    feeds into the next step's history - the same contract as
    ``ProtocolEnv.apply``, and the mechanism by which a confused agent can
    recover instead of crashing the run.
    """

    def __init__(
        self,
        session: EditSession,
        shapes_ttl: str,
        checkers: tuple[Checker, ...] | None = None,
        max_repair_rounds: int = 5,
        step_guard: Checker | None = None,
    ) -> None:
        self.session = session
        # The session's draft is built from NORMALIZED shapes
        # (EditSession.from_shacl); the checkers must validate against the
        # same contract. Checking the RAW input instead makes a construct
        # the normalizer rewrote (e.g. an rdf:langString field) permanently
        # red - a mismatch no model edit can ever repair (run 22).
        shapes_graph = Graph()
        shapes_graph.parse(data=shapes_ttl, format="turtle")
        normalize_shapes(shapes_graph)
        self.shapes_ttl = shapes_graph.serialize(format="turtle")
        self.checkers = DEFAULT_CHECKERS if checkers is None else checkers
        self.max_repair_rounds = max_repair_rounds
        #: Ladder rung 2: a checker run after EVERY mutating edit on the
        #: hypothetical result; red rolls the edit back with an explanation
        #: (None = off, the pre-rung-2 behaviour).
        self.step_guard = step_guard
        #: Edits the step guard rejected and rolled back.
        self.guard_rejections = 0
        #: Failed 'done' attempts so far (= repair rounds used).
        self.repair_rounds = 0
        #: One list per 'done' attempt: [{"checker", "passed", "detail"}, ...]
        #: - the raw material for the evaluation metrics (part D).
        self.checker_reports: list[list[dict[str, object]]] = []
        self._feedback: str | None = None
        self._finished = False
        self._result: GeneratedModel | None = None

    # ------------------------------------------------------------ protocol

    @property
    def finished(self) -> bool:
        return self._finished

    @property
    def confirmed(self) -> bool:
        """True only when a rendered candidate passed EVERY checker."""
        return self._result is not None

    @property
    def result(self) -> GeneratedModel | None:
        """The confirmed model, or None (not finished / budget exhausted)."""
        return self._result

    def edit_schema(self) -> dict[str, Any]:
        """The action schema specialised to the session's CURRENT state.

        The environment is the one place that knows what is referencable
        right now, so it also says what the decoding grammar may emit.
        Rebuilt per step: edits change the valid vocabulary.
        """
        entities = self.session.entities
        labels = [prop.label for ent in entities for prop in ent.properties]
        names = [ent.iri_token for ent in entities]
        max_position = (
            max(
                len(entities),
                max((len(ent.properties) for ent in entities), default=0),
            )
            - 1
        )
        return build_edit_schema(labels, names, max_position)

    def masked_schema(self) -> dict[str, Any]:
        """The admissible-action menu for the CURRENT state (rung 3).

        The environment computes symbolically which operations can apply
        right now and hands the decoder a ``oneOf`` of exactly those, with
        per-form and per-source scoped enums - see
        :func:`build_masked_schema`. Rebuilt per step, like
        :meth:`edit_schema`.
        """
        forms = [
            (ent.iri_token, [prop.label for prop in ent.properties])
            for ent in self.session.entities
        ]
        relations = {
            ent.iri_token: [rel.path for rel in ent.relationships]
            for ent in self.session.entities
            if ent.relationships
        }
        # Rungs 3b+3c: the add_relation menu = the SPARQL-derived shapes
        # vocabulary minus what each source already stores, scoped by
        # domain/range subsumption - a property is offered only from
        # sources whose class falls under a declared domain, and its
        # target enum holds only entities whose class falls under a
        # declared range.
        catalog = self.session.relation_catalog()
        all_entities = self.session.entities
        addable: dict[str, list[tuple[str, bool, list[str]]]] = {}
        for ent in all_entities:
            stored = {rel.path for rel in ent.relationships}
            src_supers = self.session.superclasses(ent.class_uri)
            options: list[tuple[str, bool, list[str]]] = []
            for iri, (max_one, domains, ranges) in catalog.items():
                if iri in stored or not (domains & src_supers):
                    continue
                targets = [
                    other.iri_token
                    for other in all_entities
                    if ranges & self.session.superclasses(other.class_uri)
                ]
                if targets:
                    options.append((iri, max_one, targets))
            if options:
                addable[ent.iri_token] = options
        return build_masked_schema(forms, relations, addable_relations=addable)

    def observe(self) -> str:
        """The agent's view: the IR summary, plus pending repair feedback.

        The summary comes from ``EditSession.summary()`` - exactly the state
        the operations manipulate, nothing more. After a red 'done' the
        checker's report is appended, so the next decision is made WITH the
        failure in view (the repair loop of part D).
        """
        text = self.session.summary()
        if self._feedback:
            text += (
                "\n\nREPAIR FEEDBACK - the last 'done' was rejected, "
                f"fix the model first:\n{self._feedback}"
            )
        return text

    def state_fingerprint(self) -> str:
        """The current model state as a comparable string (the summary).

        The loop compares fingerprints across steps to detect CYCLES:
        edit sequences whose single steps all change something but whose
        sum returns to an earlier state (run 18 circled a form through
        four positions - no per-step check can see that).
        """
        return self.session.summary()

    def apply(self, action: EditAction) -> str:
        """Apply one action and report the outcome as a short text."""
        guard = self.step_guard
        guarded = guard is not None and action.action not in ("inspect", "done")
        try:
            before = self.session.summary()
            snap = self.session.snapshot() if guarded else None
            outcome = self._dispatch(action)
            if not outcome.startswith("ok"):
                return outcome
            if self.session.summary() == before:
                # An accepted edit that changed nothing (an existing group
                # re-grouped, a field moved onto its own position): say so
                # and point to 'done' instead of letting the agent spin.
                return (
                    "ok, but nothing changed - the model already looked "
                    "like this. If the design is finished, answer with "
                    "the 'done' action."
                )
            if guard is not None and snap is not None:
                # Ladder rung 2: check the hypothetical result symbolically
                # NOW, roll back on red - immediate, explained feedback
                # instead of a late red light at 'done'.
                ok, detail = guard(self.session.render().rdf, self.shapes_ttl)
                if not ok:
                    self.session.restore(snap)
                    self.guard_rejections += 1
                    return (
                        "rejected by the step guard: this edit would break "
                        f"the model - {detail}. The edit was rolled back; "
                        "the model is unchanged."
                    )
            return outcome
        except EditError as err:
            # The operation refused to apply; its message is written as
            # repair feedback ("no field named X - the fields are: ...").
            return f"rejected: {err}"

    # ------------------------------------------------------------ internals

    def _dispatch(self, action: EditAction) -> str:
        """Map an EditAction onto the EditSession API.

        Missing parameters get a corrective text naming what is needed
        (constrained decoding fixes the shape of a reply, not its sense).
        """
        a = action.action
        if a == "inspect":
            return self.session.summary()
        if a == "done":
            return self._verify()
        if a == "reorder_field":
            if not action.field or action.position is None:
                return "reorder_field needs 'field' and 'position'"
            self.session.reorder_field(action.field, action.position)
            return "ok"
        if a == "group_fields":
            if not action.fields:
                return "group_fields needs 'fields': two or more field labels"
            self.session.group_fields(*action.fields)
            return "ok - the fields now share one horizontal row"
        if a == "move_entity":
            if not action.entity or action.position is None:
                return "move_entity needs 'entity' and 'position'"
            self.session.move_entity(action.entity, action.position)
            return "ok"
        if a == "set_loop":
            if not action.entity or action.looped is None:
                return "set_loop needs 'entity' and 'looped' (true/false)"
            self.session.set_loop(action.entity, action.looped)
            return "ok"
        if a == "add_relation":
            if not (action.source and action.target and action.property_iri):
                return "add_relation needs 'source', 'target' and 'property_iri'"
            self.session.add_relation(
                action.source,
                action.target,
                action.property_iri,
                multiple=bool(action.multiple),
            )
            return "ok - the forms are now connected"
        if a == "remove_relation":
            if not (action.source and action.property_iri):
                return "remove_relation needs 'source' and 'property_iri'"
            self.session.remove_relation(action.source, action.property_iri)
            return "ok"
        allowed = ", ".join(EDIT_SCHEMA["properties"]["action"]["enum"])
        return f"unknown action '{a}' - allowed actions: {allowed}"

    def _verify(self) -> str:
        """Render the candidate and run the checker cascade (part D).

        Green: the run is finished and the model confirmed. Red: the first
        failing checker's detail becomes the next observation's repair
        feedback; after ``max_repair_rounds`` failed attempts the run is
        finished WITHOUT a confirmed model. render() may raise ValueError
        on a meta-shape violation - deliberately not caught: the closed
        operations cannot produce one, so that would be a generator bug,
        never agent feedback.
        """
        rendered = self.session.render()
        attempt: list[dict[str, object]] = []
        for checker in self.checkers:
            name = getattr(checker, "__name__", repr(checker))
            ok, detail = checker(rendered.rdf, self.shapes_ttl)
            attempt.append({"checker": name, "passed": ok, "detail": detail})
            if ok:
                continue
            self.checker_reports.append(attempt)
            self.repair_rounds += 1
            if self.repair_rounds >= self.max_repair_rounds:
                self._finished = True
                return (
                    f"checker {name} failed and the repair budget "
                    f"({self.max_repair_rounds}) is exhausted: {detail}"
                )
            self._feedback = f"{name}: {detail}"
            return (
                f"not confirmed - checker {name} failed:\n{detail}\n"
                "Fix the model with further operations, then try 'done' again."
            )
        self.checker_reports.append(attempt)
        self._feedback = None
        self._result = rendered
        self._finished = True
        return "confirmed: every checker passed"
