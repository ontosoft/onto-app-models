# OntoUI documentation

The entry points, from user-facing to internal:

| Document | What it covers |
|---|---|
| [User Guide](user-guide.md) | Using the application page by page: app models, running generated applications, generating models from SHACL shapes, agentic generation runs. |
| [Model structure](model-structure.md) | The FAM (functional application model): the OBOP UI layer and the BBO process layer, with a commented minimal example and pointers to complete runnable models. |
| [Agentic model generator](agentic-model-generator.md) | Design document of the LLM-agent generator: the edit-operation DSL, the propose–verify–repair loop, FAM meta-shapes, and the reasoning-type matrix (OWL-DL, SHACL, workflow soundness, LTL_f). |
| [Testing](testing.md) | How to run the test suites and what the checker cascade and the oracle family verify. |
| [Evaluation runs](../evaluation/runs/README.md) | The archived experiment series (runs 1–21): conditions, results and findings of the agentic-generator evaluation. |

Repository-level guides live in the top-level [README](../README.md)
(installation, development environment) and under
[deployment/](../deployment/) (staging infrastructure and workflows).
