"""Shapes normalization: third-party SHACL conventions -> generator input.

Why this exists: real application profiles (measured on SEMIC Core Person
2.1.2) are valid SHACL but break the generator's assumptions in four ways -
one property shape PER CONSTRAINT instead of per path (every field would
appear 2-3 times on the form), empty "marker" node shapes whose target is a
datatype (they would render as empty forms), rdf:langString fields (the
runner stores untagged strings, so the round-trip validation would reject
every submit), and xsd:date (not in the OWL 2 datatype map - the reasoners
crash on it).

The fixture below is a miniature Core Person written in exactly that SEMIC
style; each test pins one normalization rule against it. The last test pins
the opposite guarantee: a file that already follows the generator's
conventions (our bundled examples) must pass through with zero changes.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import XSD, Graph, Namespace

from app.model_generator.normalize import normalize_shapes
from app.model_generator.shacl_reader import read_shapes

SH = Namespace("http://www.w3.org/ns/shacl#")
EXAMPLES = Path(__file__).parent.parent / "model_generator" / "examples"

# A miniature SEMIC-style profile. Every oddity below is copied from the
# real Core Person file, just shrunk to one shape per phenomenon.
SEMIC_STYLE = """
@prefix sh:   <http://www.w3.org/ns/shacl#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix ex:   <http://example.org/x#> .

ex:PersonShape a sh:NodeShape ;
    sh:targetClass ex:Person ;
    sh:property ex:name1, ex:name2, ex:birth, ex:citizenship, ex:address .

# SEMIC style: the SAME path twice, each property shape carrying one
# constraint (Core Person does this for 18 of its paths). Un-normalized,
# the reader would emit TWO "name" fields on the Person form.
ex:name1 sh:path ex:name ; sh:datatype rdf:langString .
ex:name2 sh:path ex:name ; sh:nodeKind sh:Literal ; sh:uniqueLang true .

# A relation whose sh:node target is a marker shape: a NodeShape without
# any property whose targetClass is a DATATYPE, not a class (Core Person's
# DateShape -> xsd:date). A form for a datatype makes no sense; the
# reference must collapse into an ordinary date field.
ex:birth sh:path ex:birthDate ; sh:node ex:DateShape .
ex:DateShape a sh:NodeShape ; sh:targetClass xsd:date .

# A relation whose sh:class is targeted ONLY by an empty marker shape
# (Core Person's CodeShape -> skos:Concept). There is no real form to link
# to, so the reference must become an IRI input field instead of being
# dropped with a reader warning.
ex:citizenship sh:path ex:citizenship ; sh:class skos:Concept .
ex:CodeShape a sh:NodeShape ; sh:targetClass skos:Concept .

# Control case: a relation to a NON-empty shape is a real form-to-form
# relationship and must survive normalization untouched.
ex:address sh:path ex:address ; sh:class ex:Address .
ex:AddressShape a sh:NodeShape ;
    sh:targetClass ex:Address ;
    sh:property [ sh:path ex:street ; sh:datatype xsd:string ] .
"""


@pytest.fixture(scope="module")
def normalized() -> tuple[Graph, list[str]]:
    """Normalize the miniature profile once; every test reads this result."""
    graph = Graph()
    graph.parse(data=SEMIC_STYLE, format="turtle")
    return normalize_shapes(graph)


def test_marker_shapes_are_gone_real_forms_remain(normalized) -> None:
    """Rule 3: DateShape and CodeShape (no properties) must not become
    forms - only Person and Address have anything to fill in."""
    graph, _ = normalized
    entities = {e.iri_token for e in read_shapes(graph)}
    assert entities == {"person", "address"}


def test_duplicate_paths_merge_into_one_field(normalized) -> None:
    """Rule 1: the two property shapes for ex:name must merge into ONE
    field that carries the union of both constraint sets (the nodeKind of
    name2 ends up on the survivor), and the merge is visible in the report
    - nothing happens silently."""
    graph, report = normalized
    person = next(e for e in read_shapes(graph) if e.iri_token == "person")
    names = [p for p in person.properties if p.iri_token == "name"]
    assert len(names) == 1
    preds = {c.pred for c in names[0].constraints}
    assert str(SH.nodeKind) in preds
    assert any("merged 2 property shapes" in line for line in report)


def test_datatype_marker_relation_becomes_datetime_field(normalized) -> None:
    """Rules 2+4 together: the sh:node reference to DateShape becomes a
    plain field (rule 2 copies the marker's xsd:date in), and rule 4 then
    rewrites xsd:date to xsd:dateTime because the OWL reasoners reject
    xsd:date (it is not in the OWL 2 datatype map)."""
    graph, _ = normalized
    person = next(e for e in read_shapes(graph) if e.iri_token == "person")
    birth = next(p for p in person.properties if p.iri_token == "birth_date")
    assert birth.datatype == str(XSD.dateTime)


def test_class_marker_relation_becomes_text_field(normalized) -> None:
    """Rule 2, class-marker branch: skos:Concept has no real form, so the
    citizenship reference becomes a plain xsd:string field - the only
    rendering the engine can execute today. An sh:nodeKind sh:IRI
    constraint instead is unsatisfiable through a text input and made
    every cooperative green_light run fail (run 22). (Backlog: a SKOS
    vocabulary picker would be the proper UI.)"""
    graph, _ = normalized
    person = next(e for e in read_shapes(graph) if e.iri_token == "person")
    citizenship = next(p for p in person.properties if p.iri_token == "citizenship")
    assert citizenship.datatype == str(XSD.string)
    assert not any(c.pred == str(SH.nodeKind) for c in citizenship.constraints)


def test_langstring_becomes_string(normalized) -> None:
    """Rule 4: rdf:langString -> xsd:string. The runner stores submitted
    values as plain untagged literals; an untagged literal never satisfies
    a langString datatype constraint, so without this rewrite the embedded
    round-trip validation would reject every single submit."""
    graph, _ = normalized
    person = next(e for e in read_shapes(graph) if e.iri_token == "person")
    name = next(p for p in person.properties if p.iri_token == "name")
    assert name.datatype == str(XSD.string)


def test_real_relation_survives(normalized) -> None:
    """Control case: normalization must only touch marker references -
    Person -> Address links two real forms and stays a relation (an
    obop:Connection downstream), not a field."""
    graph, _ = normalized
    person = next(e for e in read_shapes(graph) if e.iri_token == "person")
    assert [r.target_iri_token for r in person.relationships] == ["address"]


@pytest.mark.parametrize("example", ["restaurant.shapes.ttl", "conference.shapes.ttl"])
def test_clean_examples_pass_through_untouched(example: str) -> None:
    """The no-op guarantee: our own example files already follow the
    generator's conventions, so the normalizer must not change a single
    triple and must report nothing. This pins that normalization cannot
    drift the behaviour of every existing generation path."""
    graph = Graph()
    graph.parse(data=(EXAMPLES / example).read_text(), format="turtle")
    before = len(graph)
    _, report = normalize_shapes(graph)
    assert report == []
    assert len(graph) == before
