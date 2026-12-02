"""Model-edit operations over the IR: the action space of the agentic generator.

Step 3 of the design draft (docs/agentic-model-generator.md, Part C): a
closed set of operations that manipulate the parsed IR - never raw Turtle -
so every expressible edit is syntactically well-formed by construction. The
unchanged builder renders the edited IR through the same pipeline as a
deterministic generation (OWL axioms, embedded shapes, FAM meta-shape
post-condition). The LLM agent in ``app.model_agent`` picks these operations
via constrained decoding; this module itself stays deterministic and
LLM-free - the same calls always yield the same IR.

Error contract: an operation either applies or raises :class:`EditError`
with a message precise enough to serve as repair feedback for an agent
("no field named X - the fields are: ..."). Nothing is partially applied.

Deliberately NOT in v1 (see the draft): ``merge_forms``/``split_form`` and
cross-entity ``assign_field`` - one block populates one entity instance, so
these need engine support for multi-shape blocks first (they would violate
meta-shape M3c today).

Layout expressiveness is a flat "row" grouping for
now; the known upgrade path is a LayoutSpec tree in the IR (sections, tabs -
the natural moment to extend OBOP with that vocabulary), to which ``row``
groups migrate trivially as one-level horizontal children.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from dataclasses import field as dataclass_field

from rdflib import Graph, URIRef
from rdflib.namespace import RDFS, SH

from .builder import GeneratedModel, assemble_model, serialize_model
from .ir import EntitySpec, PropSpec, RelationSpec
from .normalize import normalize_shapes
from .shacl_reader import _local, _snake, read_shapes
from .templates import DEFAULT_BASE


class EditError(ValueError):
    """An operation that cannot be applied; the message is repair feedback."""


@dataclass
class EditSession:
    """Holds the parsed IR of one model and applies edit operations to it.

    Create with :meth:`from_shacl`, apply operations, inspect with
    :meth:`summary`, and produce the model with :meth:`render` - repeatedly,
    if desired: the session owns the IR, rendering never mutates it.
    """

    shapes: Graph
    entities: list[EntitySpec]
    base: str = DEFAULT_BASE
    per_form_validation: bool = True
    owl_axioms: bool = True
    _next_row: int = dataclass_field(default=0)
    _relation_catalog: dict[str, tuple[bool, frozenset[str], frozenset[str]]] | None = (
        dataclass_field(default=None)
    )
    _superclasses: dict[str, frozenset[str]] = dataclass_field(default_factory=dict)

    @classmethod
    def from_shacl(cls, shapes_ttl: str, base: str = DEFAULT_BASE) -> EditSession:
        """Parse the input shapes into a fresh session (the generator's draft)."""
        shapes = Graph()
        shapes.parse(data=shapes_ttl, format="turtle")
        normalize_shapes(shapes)
        entities = read_shapes(shapes)
        if not entities:
            raise EditError(
                "No SHACL NodeShape with sh:targetClass found in the input shapes."
            )
        return cls(shapes=shapes, entities=entities, base=base)

    # ------------------------------------------------------------- lookups

    def entity(self, name: str) -> EntitySpec:
        """Find an entity by iri_token or label (case-insensitive)."""
        wanted = name.strip().casefold()
        for ent in self.entities:
            if wanted in (ent.iri_token.casefold(), ent.label.casefold()):
                return ent
        known = ", ".join(e.iri_token for e in self.entities)
        raise EditError(f"no entity named {name!r} - the entities are: {known}")

    def field_candidates(self, name: str) -> list[tuple[EntitySpec, PropSpec]]:
        """All form fields matching ``name`` by label or iri_token
        (case-insensitive) - a label may exist on several forms."""
        wanted = name.strip().casefold()
        return [
            (ent, prop)
            for ent in self.entities
            for prop in ent.properties
            if wanted in (prop.label.casefold(), prop.iri_token.casefold())
        ]

    def field(self, name: str) -> tuple[EntitySpec, PropSpec]:
        """Find a form field by label or iri_token (case-insensitive)."""
        matches = self.field_candidates(name)
        if matches:
            return matches[0]
        known = ", ".join(
            prop.label for ent in self.entities for prop in ent.properties
        )
        raise EditError(f"no field named {name!r} - the fields are: {known}")

    # ---------------------------------------------------------- operations

    def reorder_field(self, field_name: str, position: int) -> None:
        """Move a field to ``position`` (0-based) within its own form."""
        ent, prop = self.field(field_name)
        ent.properties.remove(prop)
        position = max(0, min(int(position), len(ent.properties)))
        ent.properties.insert(position, prop)
        self._renumber(ent)

    def group_fields(self, *field_names: str) -> int:
        """Render the named fields side by side in one horizontal row.

        All fields must belong to the same form; they are made consecutive
        (at the first member's position) and get a shared row id, which the
        builder renders as a nested HorizontalLayout. Returns the row id.
        """
        if len(field_names) < 2:
            raise EditError("group_fields needs at least two fields")
        found = self._resolve_group(field_names)
        entities = {id(ent) for ent, _ in found}
        if len(entities) > 1:
            placed = ", ".join(
                f"{prop.label!r} is on form {ent.iri_token!r}" for ent, prop in found
            )
            raise EditError(
                f"fields of one row must share a form, but: {placed}. "
                "Moving a field to another entity's form is not supported - "
                "a field populates the instance of its own entity."
            )
        props = [prop for _, prop in found]
        if len(set(map(id, props))) != len(props):
            raise EditError("the same field appears twice in the group")
        ent = found[0][0]
        rows = {prop.row for prop in props}
        if (
            len(rows) == 1
            and (existing := next(iter(rows))) is not None
            and len([p for p in ent.properties if p.row == existing]) == len(props)
        ):
            return existing  # exactly this group already exists
        row = self._next_row
        self._next_row += 1
        anchor = min(ent.properties.index(prop) for prop in props)
        for prop in props:
            ent.properties.remove(prop)
        for offset, prop in enumerate(props):
            prop.row = row
            ent.properties.insert(anchor + offset, prop)
        self._renumber(ent)
        return row

    def move_entity(self, entity_name: str, position: int) -> None:
        """Move an entity's subprocess to ``position`` in the main sequence."""
        ent = self.entity(entity_name)
        self.entities.remove(ent)
        position = max(0, min(int(position), len(self.entities)))
        self.entities.insert(position, ent)
        for index, each in enumerate(self.entities):
            each.order = index

    def set_loop(self, entity_name: str, looped: bool) -> None:
        """Enable/disable the "Add another ..." loop of an entity's form."""
        self.entity(entity_name).looped = bool(looped)

    def add_relation(
        self,
        source_name: str,
        target_name: str,
        property_iri: str,
        multiple: bool = False,
    ) -> None:
        """Connect two entities: instances get linked via ``property_iri``.

        Renders as an obop:Connection plus an instance picker on the later
        form; ``multiple=True`` also marks the target entity loopable.
        """
        source = self.entity(source_name)
        target = self.entity(target_name)
        if "://" not in property_iri:
            raise EditError(
                f"{property_iri!r} is not an absolute IRI - the connection "
                "needs the object property to store, e.g. "
                "http://schema.org/hasMenu"
            )
        prop_ref = URIRef(property_iri)
        if any(
            (shape, SH.datatype, None) in self.shapes
            for shape in self.shapes.subjects(SH.path, prop_ref)
        ):
            raise EditError(
                f"{property_iri} is declared with sh:datatype in the input "
                "shapes - it is a literal field property, not an object "
                "property; a connection between entities needs an object "
                "property IRI."
            )
        if any(rel.path == property_iri for rel in source.relationships):
            raise EditError(
                f"{source.iri_token!r} already has a relation {property_iri}"
            )
        source.relationships.append(
            RelationSpec(
                path=property_iri,
                iri_token=_snake(_local(property_iri)),
                target_iri_token=target.iri_token,
                order=len(source.relationships),
                multiple=multiple,
            )
        )
        if multiple:
            target.looped = True

    def remove_relation(self, source_name: str, property_iri: str) -> None:
        """Remove the relation of ``source_name`` stored via ``property_iri``.

        The ex-target's loop flag is recomputed from the remaining relations
        (it stays on only while some multiple-relation still targets it).
        """
        source = self.entity(source_name)
        match = next(
            (rel for rel in source.relationships if rel.path == property_iri), None
        )
        if match is None:
            known = ", ".join(rel.path for rel in source.relationships) or "(none)"
            raise EditError(
                f"{source.iri_token!r} has no relation {property_iri} - "
                f"its relations are: {known}"
            )
        source.relationships.remove(match)
        target = self.entity(match.target_iri_token)
        target.looped = any(
            rel.multiple and rel.target_iri_token == target.iri_token
            for ent in self.entities
            for rel in ent.relationships
        )

    def _resolve_group(
        self, field_names: tuple[str, ...]
    ) -> list[tuple[EntitySpec, PropSpec]]:
        """Resolve group members together: a duplicate label (the same
        field name on two forms) binds to the one form that can host the
        whole group, when such a form exists; otherwise each name falls
        back to its first match and the share-a-form check explains."""
        candidates = []
        for name in field_names:
            matches = self.field_candidates(name)
            if not matches:
                known = ", ".join(
                    prop.label for ent in self.entities for prop in ent.properties
                )
                raise EditError(f"no field named {name!r} - the fields are: {known}")
            candidates.append(matches)
        hosts = [
            ent
            for ent, _ in candidates[0]
            if all(any(ent is other for other, _ in c) for c in candidates[1:])
        ]
        if hosts:
            host = hosts[0]
            return [next((e, p) for e, p in c if e is host) for c in candidates]
        return [c[0] for c in candidates]

    def relation_catalog(
        self,
    ) -> dict[str, tuple[bool, frozenset[str], frozenset[str]]]:
        """The relation vocabulary of the input shapes, via SPARQL.

        Maps every object property (``sh:path`` declared with ``sh:node``
        or ``sh:class``) to ``(single_valued, domains, ranges)``: the
        declaring shapes' ``sh:targetClass``es are its domains, the
        referenced shape's target class (or the ``sh:class`` value) its
        ranges, and ``sh:maxCount 1`` marks it single-valued. This is
        what "relations backed by the shapes" means operationally - the
        masked action schema turns it into the ``add_relation`` menu,
        scoped by domain/range subsumption (rung 3c). Cached: the shapes
        graph never changes during a session.
        """
        if self._relation_catalog is None:
            rows = self.shapes.query(
                """
                SELECT DISTINCT ?domain ?p ?range ?maxCount WHERE {
                    ?nodeShape sh:targetClass ?domain ; sh:property ?ps .
                    ?ps sh:path ?p .
                    { ?ps sh:node ?tShape . ?tShape sh:targetClass ?range }
                    UNION
                    { ?ps sh:class ?range }
                    OPTIONAL { ?ps sh:maxCount ?maxCount }
                }
                """,
                initNs={"sh": SH},
            )
            agg: dict[str, tuple[bool, set[str], set[str]]] = {}
            for row in rows:
                iri = str(row.p)  # type: ignore[union-attr]
                count = row.maxCount  # type: ignore[union-attr]
                max_one = count is not None and int(count.toPython()) <= 1
                prev = agg.setdefault(iri, (False, set(), set()))
                agg[iri] = (
                    prev[0] or max_one,
                    prev[1] | {str(row.domain)},  # type: ignore[union-attr]
                    prev[2] | {str(row.range)},  # type: ignore[union-attr]
                )
            self._relation_catalog = {
                iri: (m, frozenset(d), frozenset(r))
                for iri, (m, d, r) in sorted(agg.items())
            }
        return self._relation_catalog

    def object_properties(self) -> list[tuple[str, bool]]:
        """The relation vocabulary as (iri, single_valued) pairs - the
        domain/range-free view of :meth:`relation_catalog`."""
        return [(iri, m) for iri, (m, _, _) in self.relation_catalog().items()]

    def superclasses(self, class_iri: str) -> frozenset[str]:
        """The class plus all its rdfs:subClassOf ancestors in the shapes.

        The subsumption test behind the domain/range scoping of the
        masked ``add_relation`` menu: an entity is an admissible source
        of a property when its class is-or-descends-from a declared
        domain (analogously for targets and ranges). Deliberately the
        SINGLE plug point for richer reasoning: today a reflexive-
        transitive RDFS closure (SHACL-only inputs declare no OWL class
        axioms, so a DL classification would infer nothing more); once
        the shapes import a real ontology, a Pellet-classified
        subsumption table replaces this closure and nothing else needs
        to change.
        """
        cached = self._superclasses.get(class_iri)
        if cached is None:
            cached = frozenset(
                str(c)
                for c in self.shapes.transitive_objects(
                    URIRef(class_iri), RDFS.subClassOf
                )
            )
            self._superclasses[class_iri] = cached
        return cached

    # -------------------------------------------------------- transactions

    def snapshot(self) -> tuple[list[EntitySpec], int]:
        """Deep copy of the editable state, so an already-applied edit can
        be rolled back (the per-step guard's transaction boundary)."""
        return copy.deepcopy(self.entities), self._next_row

    def restore(self, snap: tuple[list[EntitySpec], int]) -> None:
        """Roll back to a snapshot taken before a rejected edit."""
        self.entities, self._next_row = snap

    # ------------------------------------------------------------- output

    def summary(self) -> str:
        """Human/LLM-readable state of the IR: the agent's observation."""
        lines = []
        for index, ent in enumerate(self.entities):
            loop = " [loops]" if ent.looped else ""
            lines.append(f"form {index}: {ent.iri_token} ({ent.label}){loop}")
            for prop in ent.properties:
                row = f" [row {prop.row}]" if prop.row is not None else ""
                lines.append(f"  - field {prop.label!r}{row}")
            for rel in ent.relationships:
                many = " (multiple)" if rel.multiple else ""
                lines.append(f"  - relation {rel.path} -> {rel.target_iri_token}{many}")
        if any(ent.relationships for ent in self.entities):
            lines.append(
                "(relations are connections between forms, not form fields - "
                "field operations accept only the field labels listed above)"
            )
        return "\n".join(lines)

    def render(self) -> GeneratedModel:
        """Build the model from the edited IR - same pipeline, same
        post-condition (FAM meta-shapes) as a deterministic generation."""
        graph = assemble_model(
            self.shapes,
            self.entities,
            self.base,
            self.per_form_validation,
            self.owl_axioms,
        )
        return serialize_model(graph)

    # ------------------------------------------------------------ helpers

    @staticmethod
    def _renumber(ent: EntitySpec) -> None:
        """Keep PropSpec.order dense and aligned with the list order (the
        builder positions by list order; sh:order in the embedded shape
        follows)."""
        for index, prop in enumerate(ent.properties):
            prop.order = index
