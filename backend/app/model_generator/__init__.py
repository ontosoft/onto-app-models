"""model_generator — turn a SHACL shapes file into a complete OntoUI app model.

DETERMINISTIC BY CONTRACT: nothing in this package calls an LLM - the same
input always produces the same model. The rule core builds the BBO process +
OBOP UI layer + embedded validation SHACL from SHACL NodeShapes, mirroring
the hand-built restaurant pattern. ``editing.py`` adds equally deterministic
edit operations over the parsed IR; the LLM agent that *chooses* those
operations lives in ``app.model_agent``, and the simulated test/repair loop
in ``app.model_tester``.
"""

from .builder import (
    GeneratedModel,
    generate_appmodel_from_shacl,
    generate_model_graph,
)
from .editing import EditError, EditSession

__all__ = [
    "EditError",
    "EditSession",
    "GeneratedModel",
    "generate_appmodel_from_shacl",
    "generate_model_graph",
]
