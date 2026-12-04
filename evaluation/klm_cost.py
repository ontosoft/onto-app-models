"""KLM interaction cost of generated FAMs — a quality measure, not a checker.

The correctness cascade (workflow_sound, pellet_consistent, green_light)
answers "is this model right?". This script answers a different question:
"how much user effort does this design cost?" — so rule-based and agentic
designs of the SAME shapes can be compared on a number.

How it works
------------
The deterministic cooperative decider (the exact green_light code path)
walks through each model and fills every form with valid values. The
recorded transcript is then priced with Keystroke-Level Model operators
(Card/Moran/Newell 1980; mental-operator placement per Kieras' heuristics):

    K = 0.28 s   one keystroke (average skilled typist)
    P = 1.10 s   point at a target with the mouse
    B = 0.20 s   mouse button click (press + release)
    H = 0.40 s   homing a hand between keyboard and mouse
    M = 1.35 s   mental preparation for a unit task

    per text field:  M + H(mouse) + P + B (click into field)
                       + H(keyboard) + len(value) * K
    per button:      M + H(mouse) + P + B

System response time (KLM's R operator) is excluded on purpose: the
measure is USER effort, and every design under comparison runs on the
same engine.

Why the comparison is fair, and what it can and cannot show
-----------------------------------------------------------
The same decider enters the same values for the same shapes, so two
designs of one corpus differ only where their STRUCTURE differs: number
of form pages (each costs a submit click + M), decision clicks, loops a
cooperative user enters. All designs must serve the same SHACL-required
fields, so the typing floor is constant by construction — identical
scores for structurally equivalent designs are a correct result
("the agent's edits are interaction-cost neutral"), not an artifact.
The decider is an error-free expert in the KLM sense; real users are
slower in absolute terms, but ratios between designs remain meaningful.

Usage (from backend/, with the top-level .env loaded)::

    set -a && source ../.env && set +a
    PYTHONPATH=$PWD uv run python ../evaluation/klm_cost.py \
        [--json /tmp/klm_results.json]

Runtime is a few minutes: loading each model's world through HermiT
dominates (~17 s per model); the walkthrough itself is fast.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

from app.model_generator import generate_appmodel_from_shacl
from app.model_generator.normalize import normalize_shapes
from app.model_tester.agent_core import Transcript
from app.model_tester.runner import run_model_test
from app.model_tester.violations import DeterministicDecider
from rdflib import Graph

K, P, B, H, M = 0.28, 1.10, 0.20, 0.40, 1.35
FIELD_FIXED = M + H + P + B + H  # everything per field except the typing
BUTTON = M + H + P + B

REPO = Path(__file__).resolve().parent.parent
EXAMPLES = REPO / "backend/app/model_generator/examples"
RUNS = REPO / "evaluation/runs"

#: The comparison matrix: per corpus the rule-based design (generated
#: fresh from the seeded shapes) against the confirmed agentic designs
#: archived in evaluation/runs/. Extend here when new runs are confirmed.
CASES: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "core-person",
        "core-person.shapes.ttl",
        [
            ("agentic 7B (run 22)", "run22_qwen7b_coreperson_masked.ttl"),
            ("agentic 14B (run 23)", "run23_qwen14b_coreperson_masked.ttl"),
        ],
    ),
    (
        "conference",
        "conference.shapes.ttl",
        [
            ("agentic 7B (run 18)", "run18_qwen7b_conference_masked.ttl"),
            ("agentic 14B (run 20)", "run20_qwen14b_conference_masked.ttl"),
            (
                "agentic 7B 3-cycle (run 21)",
                "run21_qwen7b_conference_masked_3c.ttl",
            ),
        ],
    ),
]


def klm_score(transcript: Transcript) -> dict[str, Any]:
    """Price one cooperative transcript in KLM seconds, with the counts
    that explain where the time goes."""
    forms = clicks = fields = chars = 0
    seconds = 0.0
    for step in transcript.steps:
        action = step.action
        if action.action == "fill_form":
            forms += 1
            for value in (action.fields or {}).values():
                fields += 1
                chars += len(value)
                seconds += FIELD_FIXED + len(value) * K
            seconds += BUTTON  # the submit click of the form
        elif action.action == "fill" and action.value is not None:
            fields += 1
            chars += len(action.value)
            seconds += FIELD_FIXED + len(action.value) * K
        elif action.action == "click":
            clicks += 1
            seconds += BUTTON
        # "finish" is agent bookkeeping, not a user action
    return {
        "forms": forms,
        "decision_clicks": clicks,
        "fields": fields,
        "chars_typed": chars,
        "klm_seconds": round(seconds, 1),
    }


def normalized(shapes_path: Path) -> str:
    """The decider must see the same normalized contract the checkers see
    (run-22 lesson: raw third-party shapes contain unfillable constructs)."""
    graph = Graph().parse(data=shapes_path.read_text(encoding="utf-8"), format="turtle")
    graph, _report = normalize_shapes(graph)
    return graph.serialize(format="turtle")


def walk(label: str, fam_ttl: str, shapes_ttl: str) -> dict[str, Any]:
    """One cooperative walkthrough of one model, scored."""
    decide = DeterministicDecider(shapes_ttl, adversarial=False)
    report = run_model_test(
        fam_ttl, shapes_ttl, "cooperative", decide, max_steps=30, dl_oracle=False
    )
    row: dict[str, Any] = {
        "label": label,
        "completed": report.completed,
        "passed": report.passed,
    }
    assert report.transcript is not None
    row.update(klm_score(report.transcript))
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="KLM interaction cost: rule-based vs agentic FAM designs"
    )
    parser.add_argument(
        "--json", default=None, help="also write the rows as JSON to this file"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.ERROR)
    logging.getLogger("ontoui_app").setLevel(logging.ERROR)

    rows: list[dict[str, Any]] = []
    for corpus, shapes_file, agentic in CASES:
        shapes_ttl = normalized(EXAMPLES / shapes_file)
        rule_based = generate_appmodel_from_shacl(
            (EXAMPLES / shapes_file).read_text(encoding="utf-8")
        )
        rows.append(walk(f"{corpus}: rule-based", rule_based.rdf, shapes_ttl))
        for label, fam_file in agentic:
            fam_ttl = (RUNS / fam_file).read_text(encoding="utf-8")
            rows.append(walk(f"{corpus}: {label}", fam_ttl, shapes_ttl))

    header = (
        f"{'model':42} {'ok':3} {'forms':>5} {'clicks':>6} "
        f"{'fields':>6} {'chars':>5} {'KLM s':>7}"
    )
    print(header)
    print("-" * len(header))
    for row in rows:
        ok = "yes" if row["completed"] else "NO"
        print(
            f"{row['label']:42} {ok:3} {row['forms']:>5} "
            f"{row['decision_clicks']:>6} {row['fields']:>6} "
            f"{row['chars_typed']:>5} {row['klm_seconds']:>7.1f}"
        )

    if args.json:
        out = Path(args.json)
        out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(f"\nwritten: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
