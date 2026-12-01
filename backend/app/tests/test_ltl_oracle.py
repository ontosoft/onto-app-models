"""LTL_f run-property oracle: clean traces pass, rule-breaking ones say why.

The properties are temporal patterns over the tester's recorded event
sequence - what neither the structural checkers (process graph) nor the
reasoner (vocabulary logic) can see. P1 is the design doc's canonical
example: every rejected submit is eventually followed by the same form.
"""

from __future__ import annotations

from pathlib import Path

from app.model_generator.editing import EditSession
from app.model_tester import run_model_test
from app.model_tester.env_protocol import OBOP, TraceStep
from app.model_tester.ltl import check_run_properties
from app.model_tester.violations import DeterministicDecider

EXAMPLES = Path(__file__).parent.parent / "model_generator" / "examples"

_VIOL = str(OBOP.FormValidationViolation)
_CONF = str(OBOP.FormValidationConforms)


def _trace(*pairs: tuple[str, str]) -> list[TraceStep]:
    return [TraceStep(kind, node) for kind, node in pairs]


def test_clean_trace_satisfies_all_properties() -> None:
    trace = _trace(
        ("form_presented", "A"),
        ("action_performed", "act"),
        ("decision_observed", _CONF),
        ("form_presented", "B"),
    )
    assert check_run_properties(trace) == []


def test_rejection_must_represent_the_same_form() -> None:
    good = _trace(
        ("form_presented", "A"),
        ("action_performed", "act"),
        ("decision_observed", _VIOL),
        ("form_presented", "A"),
    )
    assert check_run_properties(good) == []

    bad = _trace(
        ("form_presented", "A"),
        ("action_performed", "act"),
        ("decision_observed", _VIOL),
        ("form_presented", "B"),
    )
    assert any(p.startswith("P1") for p in check_run_properties(bad))


def test_decision_requires_the_action_immediately_before() -> None:
    bad = _trace(
        ("form_presented", "A"),
        ("decision_observed", _CONF),
    )
    assert any(p.startswith("P2") for p in check_run_properties(bad))

    starts_with_decision = _trace(
        ("decision_observed", _CONF),
    )
    problems = check_run_properties(starts_with_decision)
    assert any("starts with an engine decision" in p for p in problems)


def test_oracle_is_green_on_a_real_scripted_run() -> None:
    shapes = (EXAMPLES / "restaurant.shapes.ttl").read_text(encoding="utf-8")
    generated = EditSession.from_shacl(shapes).render()
    report = run_model_test(
        generated.rdf,
        shapes,
        "adversarial",
        DeterministicDecider(shapes, adversarial=True),
        dl_oracle=False,
    )
    ltl = next(o for o in report.oracles if o.name == "ltl_run_properties")
    assert ltl.passed, ltl.detail
