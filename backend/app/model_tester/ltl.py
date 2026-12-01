"""LTL over run traces: the fourth logic family of Part E.

The tester records every run as a finite sequence of :class:`TraceStep`
events (``form_presented`` / ``action_performed`` / ``decision_observed``).
This module checks temporal properties of that sequence - LTL_f, linear
temporal logic on finite traces (De Giacomo & Vardi), with the usual
finite-trace semantics: ``X`` is strong (false at the last position),
``G``/``F``/``U`` quantify over the remaining suffix.

Checked properties (each a genuine temporal pattern over the RUN, which
neither the structural checkers nor the reasoner can see):

* **P1** ``G(violation -> F same_form)`` - every rejected submit is
  eventually followed by the SAME form being presented again (the design
  doc's canonical example). "The same form" is data, not a proposition,
  so the formula is instantiated per rejection occurrence with atoms
  closed over that occurrence's form.
* **P2** decisions only after actions - no decision at the start, and
  ``G(X decision -> action)`` (the forward rewriting of "every decision
  is immediately preceded by an action").
* **P3** ``F(form_presented)`` - a run that never shows a form is broken.

Workflow soundness asks the process STRUCTURE whether every run could
complete; these properties ask a CONCRETE recorded run whether it obeyed
the rules. Pure trace scanning, microseconds.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.model_tester.env_protocol import OBOP, TraceStep
from app.model_tester.oracles import OracleResult

_VIOLATION = str(OBOP.FormValidationViolation)


# ------------------------------------------------------------- LTL_f core


class Formula:
    """A formula evaluated at position ``i`` of a finite trace."""

    def holds(self, trace: Sequence[TraceStep], i: int) -> bool:
        raise NotImplementedError


@dataclass(frozen=True)
class Atom(Formula):
    name: str
    pred: Callable[[TraceStep], bool]

    def holds(self, trace: Sequence[TraceStep], i: int) -> bool:
        return i < len(trace) and self.pred(trace[i])


@dataclass(frozen=True)
class Not(Formula):
    sub: Formula

    def holds(self, trace: Sequence[TraceStep], i: int) -> bool:
        return not self.sub.holds(trace, i)


@dataclass(frozen=True)
class Implies(Formula):
    left: Formula
    right: Formula

    def holds(self, trace: Sequence[TraceStep], i: int) -> bool:
        return not self.left.holds(trace, i) or self.right.holds(trace, i)


@dataclass(frozen=True)
class Next(Formula):
    """Strong X: there IS a next position and the formula holds there."""

    sub: Formula

    def holds(self, trace: Sequence[TraceStep], i: int) -> bool:
        return i + 1 < len(trace) and self.sub.holds(trace, i + 1)


@dataclass(frozen=True)
class Always(Formula):
    sub: Formula

    def holds(self, trace: Sequence[TraceStep], i: int) -> bool:
        return all(self.sub.holds(trace, j) for j in range(i, len(trace)))


@dataclass(frozen=True)
class Eventually(Formula):
    sub: Formula

    def holds(self, trace: Sequence[TraceStep], i: int) -> bool:
        return any(self.sub.holds(trace, j) for j in range(i, len(trace)))


@dataclass(frozen=True)
class Until(Formula):
    left: Formula
    right: Formula

    def holds(self, trace: Sequence[TraceStep], i: int) -> bool:
        for j in range(i, len(trace)):
            if self.right.holds(trace, j):
                return True
            if not self.left.holds(trace, j):
                return False
        return False


# ----------------------------------------------------------- atoms in use

_IS_FORM = Atom("form_presented", lambda s: s.kind == "form_presented")
_IS_ACTION = Atom("action_performed", lambda s: s.kind == "action_performed")
_IS_DECISION = Atom("decision_observed", lambda s: s.kind == "decision_observed")


def _presented(form_node: str) -> Atom:
    return Atom(
        f"presented({form_node})",
        lambda s, node=form_node: s.kind == "form_presented" and s.node == node,
    )


# ------------------------------------------------------------- properties


def check_run_properties(trace: Sequence[TraceStep]) -> list[str]:
    """All violated run properties; ``[]`` = the run obeyed P1-P3."""
    if not trace:
        return ["the trace is empty - the run recorded no event at all"]
    problems: list[str] = []

    if not Eventually(_IS_FORM).holds(trace, 0):
        problems.append("P3: no form was ever presented in this run")

    if _IS_DECISION.holds(trace, 0):
        problems.append(
            "P2: the trace starts with an engine decision (no action before it)"
        )
    if not Always(Implies(Next(_IS_DECISION), _IS_ACTION)).holds(trace, 0):
        problems.append(
            "P2: an engine decision was observed without the action "
            "immediately before it"
        )

    for i, step in enumerate(trace):
        if step.kind != "decision_observed" or step.node != _VIOLATION:
            continue
        last_form = next(
            (
                trace[j].node
                for j in range(i - 1, -1, -1)
                if trace[j].kind == "form_presented"
            ),
            None,
        )
        if last_form is None:
            problems.append(f"P1: the rejection at step {i} has no form before it")
        elif not Eventually(_presented(last_form)).holds(trace, i):
            problems.append(
                f"P1: the rejection at step {i} was never followed by the "
                f"same form again ({last_form})"
            )
    return problems


def ltl_run_properties(trace: Sequence[TraceStep]) -> OracleResult:
    """Oracle adapter: Part E row 4, LTL_f over the recorded trace."""
    problems = check_run_properties(trace)
    return OracleResult(
        "ltl_run_properties",
        not problems,
        "; ".join(problems) if problems else "all LTL run properties hold (P1-P3)",
    )
