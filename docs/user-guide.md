# OntoUI User Guide

OntoUI generates data-collection web applications from RDF models and
runs them. This guide walks through the application page by page. To
get a running instance, see the installation section of the top-level
[README](../README.md); after `docker compose up` the frontend is at
http://localhost:5173.

## Signing in

Log in with your account (a fresh instance has the superuser from the
`.env` file: `FIRST_SUPERUSER` / `FIRST_SUPERUSER_PASSWORD`). The
sidebar then offers **Dashboard**, **Shapes**, **App-models** and
**LLM Generator**; superusers also see **Admin** for user management.

## App models

The **App-models** page lists the application models you can use. Every
environment is seeded with public examples (such as *Enter String Form*
and *Complete Restaurant*), and each row offers:

- **Run** — starts the application the model describes (next section).
- **View Model** — opens the model with two tabs: a rendered **BPMN
  diagram** of its process (downloadable as `.bpmn`) and its **RDF**
  source in Turtle. Each model also has its own detail page.
- **Add App Model / Edit / Delete** — manage your own models. A model
  is a single RDF (Turtle) knowledge graph: the system stores it
  together with a JSON-LD copy for querying.

## Running an application

**Run** opens the generated application. Each browser tab runs its own
independent session on the server, so several applications can run in
parallel.

The application presents its forms in the order the model's process
defines. A pristine form shows no validation messages; they appear
after the first submit attempt. Below the form, a panel shows the
**output knowledge graph** growing with every accepted submit — the
triples your entries created, in Turtle.

As a minimal example, the *Enter String Form* model collects one value
for this SHACL shape (a `gr:legalName` of a `gr:BusinessEntity` from
GoodRelations):

```turtle
:shacl_shape_1 a sh:NodeShape ;
    sh:targetClass gr:BusinessEntity ;
    sh:property [
        sh:path gr:legalName ;
        sh:datatype xsd:string ;
        sh:maxCount 1 ;
    ] .
```

Entering a name and pressing **Submit** stores a new
`gr:BusinessEntity` instance with that `gr:legalName` in the output
graph. Submitted values are validated against the model's embedded
SHACL shapes on the server: invalid data is rejected and the same form
is presented again; values are stored as correctly typed literals
(e.g. `xsd:decimal` prices). **Stop** ends the session and returns to
the model list.

## Generating models from SHACL shapes

The **Shapes** page manages SHACL shapes documents. Upload a document
(every environment seeds the generator examples, including the larger
conference scenario) and press **Generate (rule-based)**: the deterministic,
rule-based generator derives a complete application model from it,
which appears under the document and on the App-models page, ready to
run.

## Agentic generation runs

The **LLM Generator** page drives the LLM-based generator and shows
its work live:

- **Start run** asks for the LLM model, the action-schema condition
  (*masked* is the default and strongest), and the input shapes —
  either a stored shapes document or pasted Turtle.
- The run executes on the server. While its status is *running*, the
  table updates every two seconds with the step count and the last
  edit the agent made.
- A finished run links the stored app model (for *confirmed* runs) and
  its detail page shows the full **transcript**: every edit with the
  agent's reasoning, the environment's answer and the LLM latency —
  plus a downloadable **PROV** graph recording the design trajectory
  as RDF provenance.

A run is *confirmed* only when every checker passed: workflow
soundness, OWL-DL consistency and a complete simulated walk-through of
the generated application (see [testing.md](testing.md)).
