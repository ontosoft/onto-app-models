"""The edit-action vocabulary: what the design agent is allowed to say.

The schema below is the whole interface between the LLM and the model: it is
passed to Ollama as the ``format`` parameter, so constrained decoding
guarantees every reply parses into an :class:`EditAction`. The action names
are exactly the v1 operations of ``model_generator.editing.EditSession``,
plus ``inspect`` (re-read the current model summary) and ``done`` (hand the
candidate to the checkers). Typed parameters are used instead of a generic
string-to-string ``args`` object: small local models are markedly more
reliable when every key has its own type and description to condition on
(same experience as the tester's ``ACTION_SCHEMA``).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

#: JSON schema for Ollama's ``format`` parameter. Ollama uses it for
#: constrained decoding: every sampled token must keep the output parseable
#: as an instance of this schema, so the reply is always well-formed JSON
#: with a known shape. The per-key ``description`` texts double as inline
#: documentation for the model - they are part of what it conditions on.
EDIT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reasoning": {
            "type": "string",
            "description": "One short sentence: why this operation.",
        },
        "action": {
            "type": "string",
            "enum": [
                "reorder_field",
                "group_fields",
                "move_entity",
                "set_loop",
                "add_relation",
                "remove_relation",
                "inspect",
                "done",
            ],
        },
        "field": {
            "type": "string",
            "description": "reorder_field only: the field label exactly as shown.",
        },
        "position": {
            "type": "integer",
            "description": "reorder_field/move_entity: the target position, "
            "0-based. Always present; give 0 for actions without a position.",
        },
        "fields": {
            "type": "array",
            "items": {"type": "string"},
            "description": "group_fields only: two or more field labels of "
            "the SAME form, to be rendered side by side in one row.",
        },
        "entity": {
            "type": "string",
            "description": "move_entity/set_loop: the form (entity) name.",
        },
        "looped": {
            "type": "boolean",
            "description": "set_loop only: true shows an 'Add another ...' "
            "button on the form, false removes it.",
        },
        "source": {
            "type": "string",
            "description": "add_relation/remove_relation: the form whose "
            "instance stores the link.",
        },
        "target": {
            "type": "string",
            "description": "add_relation only: the form whose instance is linked to.",
        },
        "property_iri": {
            "type": "string",
            "description": "add_relation/remove_relation: the absolute IRI "
            "of the object property that stores the link.",
        },
        "multiple": {
            "type": "boolean",
            "description": "add_relation only: true if one source instance "
            "links many target instances (makes the target form loop).",
        },
        "rationale": {
            "type": "string",
            "description": "done only: why the design is good now.",
        },
    },
    # "reasoning" is required on purpose: forcing the model to verbalise a
    # justification before the operation improves small-model reliability
    # and gives the transcript an explanation for every step.
    # "position" is required globally because this flat schema cannot make
    # it conditionally required per action; without it, models emit
    # move_entity with no position and loop on the rejection until the
    # repeat guard aborts. Actions that take no position ignore the value.
    "required": ["action", "reasoning", "position"],
}


def build_edit_schema(
    field_labels: list[str],
    entity_names: list[str],
    max_position: int,
) -> dict[str, Any]:
    """EDIT_SCHEMA specialised to the CURRENT model state.

    The reference parameters become ``enum``s of exactly the names that
    exist right now, so constrained decoding cannot emit a dangling
    reference - the grammar-level counterpart of the environment's
    "no field named X" feedback. Callers rebuild it before every LLM
    call, because edits change the valid vocabulary.

    ``property_iri`` stays a free string on purpose: ``add_relation``
    introduces NEW IRIs from the shapes vocabulary, which an enum of the
    existing ones would forbid. The ``position`` bounds are advisory -
    enums translate into the decoding grammar, numeric ranges may not -
    and the operations clamp positions anyway.
    """
    schema = copy.deepcopy(EDIT_SCHEMA)
    props = schema["properties"]
    props["field"]["enum"] = list(field_labels)
    props["fields"]["items"]["enum"] = list(field_labels)
    props["entity"]["enum"] = list(entity_names)
    props["source"]["enum"] = list(entity_names)
    props["target"]["enum"] = list(entity_names)
    props["position"]["minimum"] = 0
    props["position"]["maximum"] = max(0, max_position)
    return schema


def _masked_branch(
    action: str, props: dict[str, Any], required: list[str]
) -> dict[str, Any]:
    """One ``oneOf`` branch: this action with EXACTLY its own parameters.

    The decoder commits to a branch the moment it emits the ``action``
    value: from then on the grammar can only derive this branch's keys,
    enums and required list. That per-branch coupling of action and
    parameters is what the flat EDIT_SCHEMA cannot express (hence its
    globally-required ``position`` workaround). ``action`` is a one-value
    enum rather than ``const`` because enum support in schema-to-grammar
    converters is universal.
    """
    return {
        "type": "object",
        "properties": {
            "reasoning": {
                "type": "string",
                "description": "One short sentence: why this operation.",
            },
            "action": {"type": "string", "enum": [action]},
            **props,
        },
        "required": ["action", "reasoning", *required],
    }


def build_masked_schema(
    forms: list[tuple[str, list[str]]],
    relations_by_source: dict[str, list[str]],
    addable_relations: dict[str, list[tuple[str, bool, list[str]]]] | None = None,
) -> dict[str, Any]:
    """Admissible-action masking (ladder rung 3): the schema IS the menu.

    The environment recomputes this schema from the symbolic model state
    before every LLM call, so the decoding grammar offers exactly the
    actions that are admissible RIGHT NOW - reasoning happens before
    generation, then sampling chooses within the admissible set:

    * an action that cannot apply is absent from the menu entirely
      (``remove_relation`` without relations, ``move_entity`` with one
      entity, ``group_fields`` when no form has two fields);
    * ``group_fields`` scopes its ``fields`` enum per form: the first
      sampled label commits the grammar to that form's array branch, so
      every further label must come from the SAME form - cross-form
      groups and wrongly bound duplicate labels (evaluation runs 12-15)
      are unutterable;
    * ``remove_relation`` gets one branch per source whose
      ``property_iri`` enumerates only that source's existing relation
      IRIs - removing what does not exist is unutterable.

    With ``addable_relations`` (rungs 3b+3c) the ``add_relation`` branch
    becomes a menu too: one branch per (source, property) pair that the
    SPARQL-derived shapes vocabulary backs and the source does not store
    yet, with the ``target`` enum scoped to the property's admissible
    range entities (domain/range subsumption, computed by the caller)
    and ``multiple`` grammar-locked to ``false`` for ``sh:maxCount 1``
    properties. Without it (None), ``property_iri`` stays a free string
    that can mint NEW IRIs - the sh:datatype check in ``add_relation``
    and the per-step guard stand behind it.

    Deliberate limits: duplicates inside one group survive the grammar
    (``uniqueItems`` has no grammar encoding), and numeric ``position``
    bounds are advisory, as in :func:`build_edit_schema`.

    ``forms`` is (entity iri_token, field labels) per entity in current
    order; ``relations_by_source`` maps an entity token to the relation
    IRIs it currently stores; ``addable_relations`` maps a source token
    to the (property IRI, single-valued, admissible target tokens)
    triples it may still add.
    """
    entity_names = [name for name, _ in forms]
    all_labels = [label for _, labels in forms for label in labels]
    max_field_pos = max((len(labels) for _, labels in forms), default=1) - 1
    branches: list[dict[str, Any]] = []

    if all_labels:
        branches.append(
            _masked_branch(
                "reorder_field",
                {
                    "field": {
                        "type": "string",
                        "enum": all_labels,
                        "description": "The field label exactly as shown.",
                    },
                    "position": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": max(0, max_field_pos),
                        "description": "Target position within its own form, 0-based.",
                    },
                },
                ["field", "position"],
            )
        )
    # One array branch PER FORM, each enumerating only that form's labels:
    # the first sampled label picks the branch, the grammar then forces
    # every further label onto the same form. Forms with fewer than two
    # fields cannot host a row and get no branch.
    per_form_groups = [
        {
            "type": "array",
            "items": {"type": "string", "enum": list(labels)},
            "minItems": 2,
            "maxItems": len(labels),
        }
        for _, labels in forms
        if len(labels) >= 2
    ]
    if per_form_groups:
        branches.append(
            _masked_branch(
                "group_fields",
                {
                    "fields": {
                        "description": "Two or more field labels of ONE form, "
                        "rendered side by side in one row.",
                        "oneOf": per_form_groups,
                    },
                },
                ["fields"],
            )
        )
    if len(entity_names) >= 2:
        branches.append(
            _masked_branch(
                "move_entity",
                {
                    "entity": {"type": "string", "enum": list(entity_names)},
                    "position": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": len(entity_names) - 1,
                        "description": "Target position in the main sequence, 0-based.",
                    },
                },
                ["entity", "position"],
            )
        )
    branches.append(
        _masked_branch(
            "set_loop",
            {
                "entity": {"type": "string", "enum": list(entity_names)},
                "looped": {
                    "type": "boolean",
                    "description": "true shows an 'Add another ...' button "
                    "on the form, false removes it.",
                },
            },
            ["entity", "looped"],
        )
    )
    if addable_relations is not None:
        # Rungs 3b+3c: one branch per (source, vocabulary property) the
        # source may still add. Choosing the pair is the whole decision;
        # only the range-scoped target (and, where the shapes allow it,
        # 'multiple') stays open.
        for source, props_list in addable_relations.items():
            for iri, max_one, targets in props_list:
                branches.append(
                    _masked_branch(
                        "add_relation",
                        {
                            "source": {"type": "string", "enum": [source]},
                            "target": {
                                "type": "string",
                                # Rung 3c: only entities whose class falls
                                # under the property's declared range.
                                "enum": list(targets),
                                "description": "The form whose instance is linked to.",
                            },
                            "property_iri": {"type": "string", "enum": [iri]},
                            "multiple": (
                                # sh:maxCount 1 in the shapes: the grammar
                                # itself forbids a multiple connection.
                                {"type": "boolean", "enum": [False]}
                                if max_one
                                else {
                                    "type": "boolean",
                                    "description": "true if one source "
                                    "instance links many target instances.",
                                }
                            ),
                        },
                        ["source", "target", "property_iri"],
                    )
                )
    elif len(entity_names) >= 2:
        branches.append(
            _masked_branch(
                "add_relation",
                {
                    "source": {
                        "type": "string",
                        "enum": list(entity_names),
                        "description": "The form whose instance stores the link.",
                    },
                    "target": {
                        "type": "string",
                        "enum": list(entity_names),
                        "description": "The form whose instance is linked to.",
                    },
                    "property_iri": {
                        "type": "string",
                        "description": "Absolute IRI of the object property "
                        "that stores the link.",
                    },
                    "multiple": {
                        "type": "boolean",
                        "description": "true if one source instance links "
                        "many target instances.",
                    },
                },
                ["source", "target", "property_iri"],
            )
        )
    # One branch per source that HAS relations: choosing the source commits
    # the grammar to that source's relation IRIs. No relations anywhere
    # means remove_relation is simply not on the menu.
    for source, iris in relations_by_source.items():
        if iris:
            branches.append(
                _masked_branch(
                    "remove_relation",
                    {
                        "source": {"type": "string", "enum": [source]},
                        "property_iri": {"type": "string", "enum": list(iris)},
                    },
                    ["source", "property_iri"],
                )
            )
    branches.append(_masked_branch("inspect", {}, []))
    branches.append(
        _masked_branch(
            "done",
            {
                "rationale": {
                    "type": "string",
                    "description": "Why the design is good now.",
                }
            },
            [],
        )
    )
    return {"oneOf": branches}


@dataclass
class EditAction:
    """One decision of the design agent - the Python mirror of EDIT_SCHEMA.

    Only the keys that belong to the chosen ``action`` are meaningful; the
    rest stay ``None``. The environment validates the meaningful ones and
    answers with a corrective outcome text instead of raising, so a confused
    agent gets a chance to recover on the next step.
    """

    action: str
    reasoning: str = ""
    field: str | None = None
    position: int | None = None
    fields: list[str] | None = None
    entity: str | None = None
    looped: bool | None = None
    source: str | None = None
    target: str | None = None
    property_iri: str | None = None
    multiple: bool | None = None
    rationale: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EditAction:
        """Build an action from parsed model output, tolerating missing keys.

        Constrained decoding guarantees well-formed JSON but not sensible
        content - a model may still omit keys or pick nonsense values. This
        constructor therefore never raises: wrong types are coerced where
        harmless and dropped to ``None`` where not, and the environment
        answers a nonsensical action with a corrective outcome text instead
        of an exception, so one bad reply never kills the whole run.
        """
        # The schema says integer, but a model may still emit "2" (string)
        # or something unusable; coerce if possible, else let the
        # environment complain about the missing position.
        position = data.get("position")
        try:
            position = int(position) if position is not None else None
        except (TypeError, ValueError):
            position = None
        # Same idea for the field list: accept any list by stringifying its
        # items, treat anything else (e.g. a single string) as absent.
        fields = data.get("fields")
        return cls(
            action=str(data.get("action", "")),
            reasoning=str(data.get("reasoning", "")),
            field=data.get("field"),
            position=position,
            fields=[str(f) for f in fields] if isinstance(fields, list) else None,
            entity=data.get("entity"),
            looped=data.get("looped"),
            source=data.get("source"),
            target=data.get("target"),
            property_iri=data.get("property_iri"),
            multiple=data.get("multiple"),
            rationale=data.get("rationale"),
        )

    def describe(self) -> str:
        """One human-readable line for this action. Three consumers:

        1. The step prompt's history ("step 0: group fields ... -> ok"):
           each LLM call is self-contained, so past actions reach the model
           as these lines, not as raw JSON.
        2. The loop's repeat guard compares consecutive ``describe()``
           strings to detect a stuck agent - which is why the parameters
           must be part of the text: two reorders of DIFFERENT fields must
           not count as a repetition.
        3. ``Transcript.to_dict()`` records this line per step in the run
           reports and logs.
        """
        if self.action == "reorder_field":
            return f'move field "{self.field}" to position {self.position}'
        if self.action == "group_fields":
            names = ", ".join(f'"{name}"' for name in (self.fields or []))
            return f"group fields {names or '(none)'} into one row"
        if self.action == "move_entity":
            return f'move form "{self.entity}" to position {self.position}'
        if self.action == "set_loop":
            state = "on" if self.looped else "off"
            return f'turn the loop of form "{self.entity}" {state}'
        if self.action == "add_relation":
            many = " (multiple)" if self.multiple else ""
            return (
                f'connect "{self.source}" -> "{self.target}" '
                f"via {self.property_iri}{many}"
            )
        if self.action == "remove_relation":
            return f'remove relation {self.property_iri} from "{self.source}"'
        if self.action == "inspect":
            return "inspect the current model"
        if self.action == "done":
            return f"done: {self.rationale or '(no rationale)'}"
        return f"unknown action '{self.action}'"
