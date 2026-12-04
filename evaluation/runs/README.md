# Agentic-design evaluation runs

Durable archive for the design-agent experiment reports. Every run of the
agent writes a JSON report (`--report`); commit it here so results survive
machine cleanups and stay diffable.

## How to produce a run

From `backend/` (local Ollama) or via an SSH tunnel to the staging Ollama:

```bash
cd backend && set -a && source ../.env && set +a
uv run python -m app.model_agent app/model_generator/examples/restaurant.shapes.ttl \
  --model <ollama-model> \
  --ollama-host http://localhost:11435 \
  -o ../evaluation/runs/runN_<model>_<prompt>.ttl \
  --report ../evaluation/runs/runN_<model>_<prompt>.json
```

Naming: `runN_<model>_<prompt>.json`, e.g. `run6_qwen14b_sharpened.json`.
Note the schema/prompt variant in the table below with every run.

## Run log

| Run | Date | Model | Prompt | Schema | Result |
|---|---|---|---|---|---|
| 1 | 2026-11 | qwen2.5:7b-instruct | original | position optional | ✗ not confirmed — 20 steps burned without converging |
| 2 | 2026-11 | qwen2.5:7b-instruct | sharpened | position optional | ✓ confirmed in 6 steps |
| 4 | 2026-11-16 | qwen2.5:14b-instruct | original | position optional | ✗ repeat-guard abort at step 8 — 3× `move_entity` without `position` after 5 flawless edits |
| 5 | 2026-11-16 | qwen2.5:14b-instruct | sharpened | position optional | ✗ repeat-guard abort at step 12 — same failure after 9 good edits (incl. first `set_loop`) |
| 6 | 2026-11-17 | qwen2.5:7b-instruct | original | position required | ✓ confirmed in 4 steps, 0 repair rounds |
| 7 | 2026-11-17 | qwen2.5:7b-instruct | sharpened | position required | ✓ confirmed in 10 steps, 0 repair rounds |
| 8 | 2026-11-17 | qwen2.5:14b-instruct | original | position required | ✓ confirmed in 12 steps, 0 repair rounds |
| 9 | 2026-11-17 | qwen2.5:14b-instruct | sharpened | position required | ✓ confirmed in 12 steps, 0 repair rounds |
| 10 | 2026-11-17 | qwen2.5:14b-instruct | sharpened | dynamic enums | ✓ confirmed in 12 steps, 0 repair rounds |
| 11 | 2026-11-17 | qwen2.5:14b-instruct | sharpened | static (ablation) | ✓ confirmed in 12 steps, 0 repair rounds |
| 12 | 2026-11-24 | qwen2.5:14b-instruct | sharpened | dynamic enums | ✓ confirmed in 11 steps, 0 repair rounds — conference scenario |
| 13 | 2026-11-24 | qwen2.5:14b-instruct | sharpened | static (ablation) | ✓ confirmed in 11 steps, 0 repair rounds — conference scenario |
| 14 | 2026-11-30 | qwen2.5:7b-instruct | sharpened | dynamic enums | ✗ repeat-guard abort at step 7 — conference scenario |
| 15 | 2026-11-30 | qwen2.5:7b-instruct | sharpened | static (ablation) | ✗ repeat-guard abort at step 13 — conference scenario |
| 16 | 2026-12-01 | qwen2.5:7b-instruct | sharpened | dynamic + fixes + guard | ✗ repeat-guard abort at step 5 — conference scenario |
| 17 | 2026-12-01 | qwen2.5:7b-instruct | sharpened | static + fixes + guard | ✗ repeat-guard abort at step 5 — conference scenario |
| 18 | 2026-12-01 | qwen2.5:7b-instruct | sharpened | masked (rung 3+3b) | ✓ confirmed in 16 steps, 0 rejections — conference scenario, first 7B pass |
| 19 | 2026-12-01 | qwen2.5:7b-instruct | sharpened | masked + cycle detector | ✓ confirmed in 7 steps, 0 rejections — conference scenario |
| 20 | 2026-12-01 | qwen2.5:14b-instruct | sharpened | masked + cycle detector | ✓ confirmed in 12 steps, 0 rejections — conference scenario |
| 21 | 2026-12-02 | qwen2.5:7b-instruct | sharpened | masked + 3c menu | ✓ confirmed in 7 steps, 0 rejections — conference scenario, sequence identical to run 19 |
| 22 | 2026-12-02 | qwen2.5:7b-instruct | sharpened | masked + 3c menu | ✓ confirmed in 2 steps, 0 rejections — SEMIC Core Person 2.1.2, first third-party corpus (4th attempt; attempts 1–3 found toolchain bugs, see below) |
| 23 | 2026-12-02 | qwen2.5:14b-instruct | sharpened | masked + 3c menu | ✓ confirmed in 3 steps, 0 rejections — SEMIC Core Person 2.1.2; two no-op `set_loop off` answered by the nudge, then done |

Reports for runs 1–5 were written to a session scratchpad and lost; the
step transcripts are preserved in the research notes. Key finding of the
2×2 matrix (7B/14B × original/sharpened): the `move_entity`-without-
`position` failure is schema-rooted — the flat `EDIT_SCHEMA` could not make
`position` per-action required, and constrained decoding guarantees valid
JSON but not action-specific fields. Neither prompt sharpening nor model
scale removes it; the larger model hits it more often because it attempts
form reordering at all. Fixed by making `position` globally required in
`backend/app/model_agent/actions.py` (runs ≥ 6 use the fixed schema).

Runs 10/11 are the dynamic-schema ablation pair (c6d193a, `--schema`
switch; reports ≥ 10 record their condition themselves): on the small
restaurant shapes both conditions produced STEP-IDENTICAL action
sequences and identical latency (~10.8 s/step) — a null result showing
the enums are cost-neutral; their protective value must be measured on
larger shape sets where dangling references actually occur.

Runs 12/13 repeated the ablation pair on the larger conference scenario
(`conference.shapes.ttl`, 7 entities / 21 fields / 7 relations, commit
5360e76; executed server-side, `--num-ctx 16384`): again step-identical
sequences, isomorphic output graphs, identical latency (~14.1 s/step),
both confirmed in 11 steps. New finding: BOTH conditions were rejected
twice for grouping "Reviewer name" with "Affiliation" — "Affiliation"
exists on two entities and the environment resolved it to the wrong
(author) form. Dynamic enums guard against nonexistent labels but not
against AMBIGUOUS ones; fixing that needs entity-scoped reference
resolution or per-step reasoning guards (improvement-ladder rungs 2–3).

Runs 14/15 are the 7B pair on the conference scenario and the FIRST
divergence between the conditions. Both runs wanted to group the
nonexistent field "isTrackOf" (a relation, not a field). Static (15)
could say it, was rejected with a corrective field list, partially
recovered, then repeated an already-successful group three times and
hit the repeat guard at step 13 (it never tried `done`). Dynamic (14)
could NOT say it - the enum masked the token - but masking does not
remove the intention: the model degenerated to the nearest legal
string, "Track title" twice in one group, and the guard aborted at
step 7. Lesson: grammar-level enums REDIRECT hallucinated references
into different invalid actions and fail silently, while environment
rejections at least explain themselves; preventing the error needs
admissible-action reasoning before generation (ladder rungs 2-3).
Also: dynamic cost real latency on 7B (mean 17.6 s vs 7.7 s per step;
on 14B it was neutral), presumably per-step grammar recompilation -
unverified. And the repeat guard also fires on three identical
SUCCESSFUL no-op repeats, aborting a stable state that only lacked
`done`.

Runs 16/17 repeated the 7B pair after the run-14/15 fixes and the
per-step guard (51337e8). The observation note works - the hallucinated
"isTrackOf" is gone - but the error moved one level up: both conditions
perseverated on a CROSS-FORM group ("Track title", "Chair name",
"Affiliation"), correctly rejected three times, repeat-guard abort at
step 5. No form hosts all three fields, so shared-form resolution cannot
help, and the Pellet step guard never fired (guard_rejections 0 - the
closed operations rarely produce inconsistencies). Cross-form grouping
is exactly what the masked oneOf schema (rung 3, `--schema masked`)
makes unutterable: the first sampled label commits the grammar to one
form. Latency: dynamic again costs on 7B (11.4 vs 7.1 s/step).

Run 18 is the masked-schema measurement (6fc080a + a482c22, 52-branch
oneOf menu incl. the SPARQL-derived add_relation pairs): 7B passes the
conference scenario FOR THE FIRST TIME - confirmed in 16 steps with
ZERO rejections, where runs 14-17 all aborted. Steps 0-4 are exactly
the five semantic one-form rows whose cross-form variant killed the
earlier runs: the first sampled label commits the grammar to one form,
so the model's grouping intention could only come out correct. Masked
is also the fastest condition on 7B (6.5 s/step vs 7.1 static / 11.4
dynamic). Honest caveat: steps 6-14 cycle `move form review` through
positions 2-5 (legal, all different, so no guard catches cycles - a
known gap), and the Pellet step guard again never fired.

Run 19 repeated the masked condition with the cycle detector (d7181f5)
in place: confirmed in 7 steps - two field moves, four single-form
rows, done - with zero rejections, zero cycle warnings and a silent
guard. Honest attribution: the detector never had to fire (the run
simply did not cycle; Ollama at temperature 0 is not bit-deterministic
across server sessions, so the trajectory differs from run 18 from
step 0). What run 19 does establish is robustness: the masked-schema
pass of run 18 was not a one-off - second consecutive 7B success, this
time without any wandering.

Run 20 completes the masked matrix upwards: 14B confirmed in 12 steps
with zero rejections. It followed the exact runs-12/13 plan for the
first six steps, then sailed through the old failure point - the
reviewer "Affiliation" group that was rejected twice back then is a
regular success under the per-form grammar. Step 10 is the first
field sighting of the no-op nudge working as designed: a move onto
the field's own position answered "nothing changed - if finished,
say done", and step 11 was `done`. Masked therefore passes on BOTH
model sizes (7B: runs 18/19 after an 0/4 record; 14B: run 20), at
~16 s/step on 14B - no latency penalty.

Run 21 measured the domain/range-scoped menu (rung 3c, 403ac03: 10
branches instead of 52, add_relation absent on the complete draft):
action sequence and latency identical to run 19 - a behavioural null
result, because the model never wanted add_relation on this scenario.
The gain is structural and shown by construction: 42 declaration-
violating (source, property) pairs left the search space at zero cost,
mirroring the dynamic-enum lesson from runs 10/11.

Run 22 is the first run on a corpus we did not write: SEMIC Core
Person 2.1.2, exactly as published (raw file from
https://github.com/SEMICeu/Core-Person-Vocabulary, releases/2.1.2/shacl/;
normalization — 35 property-shape merges, 7 marker shapes dropped, 19
datatype rewrites — happens inside the pipeline). Confirmed on the 4th
attempt in 2 steps (`set_loop person`, `done`), 0 rejections, 0 repair
rounds, adversarial mode included (invalid birth date rejected). The
three failed attempts are kept because each exposed a real toolchain
bug that our own examples could never trigger: (1) owlready2's HermiT
output parser crashes on prefixed IRIs when rdfs:label is a field path
(fixed in utilities/owlready2_patches.py); (2) the checkers validated
against the RAW shapes while the builder used the normalized ones, so
rdf:langString made green_light permanently red — a mismatch no model
edit can repair; the agent flailed until the repeat guard aborted
(attempt 2, archived) — EditEnv now normalizes once for both;
(3) the class-marker rewrite to sh:nodeKind sh:IRI produced fields no
text input can satisfy, and the adversarial decider had no violation
to inject into a profile of optional strings (attempt 3, archived) —
markers now become plain text fields, date/dateTime/boolean count as
violable, and a profile with NO violable constraint skips the
adversarial mode as vacuous. Latency note: ~90 s/step on 7B (vs 6.5 s
on the conference scenario) — the larger state summary dominates CPU
prompt processing. Run 22 also ships the first PROV-O trajectory
artifact (rung 4).

Run 23 completes Core Person upwards: 14B confirmed in 3 steps with
zero rejections. Instructively, the two models disagreed and BOTH
passed: 7B turned the person loop ON (run 22), 14B tried to turn it
OFF twice — both no-ops on the draft, each answered by the no-op
nudge — and then said done, confirming the deterministic draft
unchanged. The checkers accept either design, so the cascade leaves
real degrees of freedom; the draft itself is the load-bearing part on
this corpus. Masked is now confirmed on both model sizes on a
third-party corpus, mirroring runs 19/20 on the conference scenario.
Latency scales with corpus size, not difficulty: ~210 s/step on 14B
(16 s on the conference scenario), all CPU prompt processing.

Runs 6–9 repeated the full matrix with the fixed schema (staging Ollama,
8 vCPU; original-prompt cells from a worktree that reverts only loop.py
to its pre-sharpening version, so the prompt is the sole variable):
**4/4 confirmed, 0 repair rounds** — including both cells that failed
before. `move_entity` now always carries its position. The schema, not
prompt wording or model scale, was the binding constraint.

## KLM interaction cost (rule-based vs agentic designs)

`evaluation/klm_cost.py` prices the cooperative walkthrough of each
confirmed design with Keystroke-Level Model operators (Card/Moran/
Newell; K=0.28 s, P=1.1 s, B=0.2 s, H=0.4 s, M=1.35 s) — the same
deterministic decider and values per corpus, so designs differ only
where their structure differs (form pages, decision clicks, loops).
Measured 2026-12-03:

| Design | Forms | Clicks | Fields | Chars | KLM time |
|---|---|---|---|---|---|
| Core Person: rule-based | 8 | 9 | 45 | 475 | 340.1 s |
| Core Person: agentic 7B (run 22) | 8 | 9 | 45 | 475 | 340.1 s |
| Core Person: agentic 14B (run 23) | 8 | 9 | 45 | 475 | 340.1 s |
| Conference: rule-based | 7 | 8 | 28 | 317 | 231.1 s |
| Conference: agentic 7B (run 18) | 7 | 8 | 28 | 301 | 226.6 s |
| Conference: agentic 14B (run 20) | 7 | 8 | 28 | 317 | 231.1 s |
| Conference: agentic 7B 3-cycle (run 21) | 7 | 8 | 28 | 317 | 231.1 s |

Reading: identical scores are a correct result, not an artifact — all
designs of one corpus must serve the same SHACL-required fields, so
the typing floor is constant and equality means the agent's edits are
interaction-cost neutral (run 22's loop toggle lies off the cooperative
path; run 23 confirmed the draft unchanged). Run 18 is the one design
whose structure changed the cost (−16 chars, −4.5 s). Reproduce from
`backend/`: `PYTHONPATH=$PWD uv run python ../evaluation/klm_cost.py`.
