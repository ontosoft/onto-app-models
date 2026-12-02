<h1 align="center">
  <img src="frontend/public/assets/images/ontoui-logo.svg" alt="OntoUI">

  <a href="docs/README.md">Documentation</a> |
  <a href="docs/testing.md">Testing</a> |
  <a href="https://doi.org/10.3390/digital5040056">Paper</a>
</h1>


# Onto Application Models 

This project investigates the generation of smart, logic-based applications for the population of knowledge graphs. It includes the following segments:

- Logic-based applications are themselves written as knowledge graphs (RDF files).
- A logic-based application combines the form of the collected data with the functionality to collect it, both expressed in one knowledge graph.
- The OBOP ontology is developed to describe these applications together with their target ontologies.
- Logic-based applications can be generated from SHACL models by two application generators:
  - a deterministic, rule-based generator, and
  - an agentic generator driven by LLM agents under constrained decoding.
- The generated web applications collect data and thereby produce knowledge graphs that conform to the specified SHACL models.
- Logic-based reasoning tools automatically ensure that the generated applications are correct: SHACL validation, OWL-DL consistency checking (Pellet/HermiT), workflow soundness over the process layer, and temporal logic (LTL_f) over recorded runs.

The work contributes to modeling applications with complementary logic families — OWL-DL, SHACL, workflow soundness, and LTL_f — where each family catches a class of errors the others cannot.

## Publications

The approach implemented here is described in the following article. If you
use this software in your research, please cite it (GitHub's
"Cite this repository" button serves the same citation via
[`CITATION.cff`](CITATION.cff)):

> Rutesic, P.; Pfisterer, D.; Paulheim, H.; Fischer, S.
> **Transforming SHACL Shape Graphs into HTML Applications for Populating
> Knowledge Graphs.** *Digital* **2025**, *5*(4), 56.
> [doi:10.3390/digital5040056](https://doi.org/10.3390/digital5040056)

<details>
<summary>BibTeX</summary>

```bibtex
@Article{digital5040056,
  AUTHOR         = {Rutesic, Petko and Pfisterer, Dennis and Paulheim, Heiko and Fischer, Stefan},
  TITLE          = {Transforming SHACL Shape Graphs into HTML Applications for Populating Knowledge Graphs},
  JOURNAL        = {Digital},
  VOLUME         = {5},
  YEAR           = {2025},
  NUMBER         = {4},
  ARTICLE-NUMBER = {56},
  URL            = {https://www.mdpi.com/2673-6470/5/4/56},
  ISSN           = {2673-6470},
  DOI            = {10.3390/digital5040056}
}
```

</details>

## Installation


### Option1: Running with Docker

The easiest way to run the whole system is with Docker. First step is to clone the repository.

git clone https://github.com/ontosoft/onto-app-models.git
cd onto-app-models

Run the system using the command:
docker-compose up

The front-end of the application will be available at:
http://localhost:5173/ (the backend API at http://localhost:8000).

## Documentation

The documentation index lives in [docs/](docs/README.md); the
[User Guide](docs/user-guide.md) walks through the application page by
page.

## Architecture

The project consists of two parts. The first one is the backend that processes the majority of functions and the second is the frontend that previews the GUI of the application. Models are written in the form of rdf knowledge graphs. The backend has a mechanism to keep state of the application and to execute functions according to the program specification in model files. The division of the project in frontend and backend is also caused by the fact that the libraries for working with rdf graphs implemented in JavaScript are not as well-developed as those using Python programming language. 

### Backend

The backend is implemented using the Python programming language with the FastAPI framework and the uvicorn server. Its API (prefix `/api/v1`) has two groups of routes:

 1. **Application engine routes** (`/api/v1/generator/*`): `/upload_rdf_file`, `/run_application`, `/app_exchange_post` and `/app_exchange_get` (the exchange loop a running application communicates through), `/stop_application`, and model-loading helpers. Each request carries an `X-Onto-Session` header, so several applications run in parallel, isolated per session.

 2. **Authenticated management routes**: users and login, app models (`/appmodels`, including the BPMN export), SHACL shapes documents (`/shapes`), and agentic generation runs (`/generator/agentic_runs`, with live progress for the monitoring page).


 ### Frontend

 The frontend part is the place where the user interface is presented to users according to the specification in the model.

 ## Model

 An application model (FAM — functional application model) is a single RDF knowledge graph with two layers: an OBOP layer describing the UI (blocks, fields, layouts, buttons, actions) and a BBO process layer describing the workflow (when each form is shown and what happens after a submit). The backend reads it into an internal static model and executes it with a process engine.

 See [Model structure](docs/model-structure.md) for a commented minimal example and pointers to complete runnable models.

 ## One simple use case

 Log in, open the **App-models** page and pick one of the seeded example models (for instance *Complete Restaurant*). **Run** opens the generated application: fill the forms, submit, and watch the produced knowledge graph grow in the panel below. **View Model** shows the same model as a BPMN process diagram and as RDF source. The complete walk-through is in the [User Guide](docs/user-guide.md).

# Deployment

Deployment to the OpenStack staging environment (Terraform, Ansible, Docker Compose behind Caddy) is documented under [deployment/](deployment/). The staging workflow can be executed locally with `act --secret-file .secrets` (see `deployment/docs/deploy-act.md`).


# Development Environment

To run the application locally (without Docker containers), follow these steps:

## 1. Install PostgreSQL

Install PostgreSQL on your local machine and create the application database:

```bash
psql -U postgres -c "CREATE DATABASE app;"


## 2. Load environment variables
From the root directory of the project, run:

set -a; source .env; set +a

 This loads the .env file into your current shell's memory.

## 3. Run backend prestart script
Switch to the backend directory and execute:
 
bash scripts/prestart.sh

This command initializes the service and runs database migrations (Alembic).

## 4. Start the backend

From the same directory, run:

fastapi dev app/main.py

This starts the FastAPI backend.

## 5. Start the frontend

Navigate to the frontend directory and run:

bun run dev

This starts the frontend development server.
