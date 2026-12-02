# Testing

## Running the suites

Backend (from `backend/`, with the top-level `.env` loaded):

```bash
set -a; source ../.env; set +a   # Settings read the top-level .env
bash scripts/test.sh             # pytest with coverage
bash scripts/lint.sh             # mypy + ruff
```

The suite needs a running PostgreSQL (`docker compose up -d db`) for
the API tests and a Java runtime for the OWL reasoners; no Ollama —
every LLM role is played by scripted deciders in CI.

Frontend (from `frontend/`):

```bash
bun run lint   # biome
bun run test   # playwright
```

## What the tests verify

Beyond ordinary unit tests, two verification stacks guard the generated
applications themselves.

**The checker cascade** confirms (or rejects) every model the design
agent proposes, cheapest first, stopping at the first red:

1. `workflow_sound` — soundness of the BBO process per container
   (exactly one start event, an end event, no dangling sequence flows,
   every node reachable, an end reachable from every node — so loops
   always have an exit). Pure graph traversal, microseconds.
2. `pellet_consistent` — the model alone is OWL-DL-consistent against
   the OBOP TBox (disjointness, functionality, domains/ranges), ~2 s.
3. `green_light` — the generated application is played through
   completely by the model tester, cooperatively (valid data to the
   end) and adversarially (a deliberately invalid submit must be
   rejected).

**The oracle family** judges each simulated run inside `green_light`
(the agent's own verdict never decides):

- `fam_well_formed` — the FAM meta-shapes hold (structural SHACL).
- `process_completed` — the run reached an end event.
- `shacl_round_trip` — the collected data conforms to the input shapes
  (cooperative mode), or `invalid_data_rejected` (adversarial mode).
- `ltl_run_properties` — temporal rules over the recorded trace
  (LTL_f): every rejected submit is eventually followed by the same
  form, decisions appear only right after actions, some form is shown.
- `dl_trace_consistency` — the observed run, asserted as an ABox, does
  not contradict the model (Pellet; optional, the slowest oracle).

Together these are four complementary logic families — OWL-DL, SHACL,
workflow soundness and LTL_f — each catching a class of errors the
others cannot. The design rationale is in
[agentic-model-generator.md](agentic-model-generator.md) (Part E), the
measured results in [../evaluation/runs/](../evaluation/runs/README.md).
