"""The owlready2 HermiT-output workaround (utilities/owlready2_patches.py).

Background: owlready2 parses HermiT's inferred-property dump assuming every
IRI is printed as ``<full-iri>``, but HermiT prints built-in-namespace IRIs
prefixed (``rdfs:label``). A shapes file using rdfs:label as a field path -
as SEMIC Core Person does - therefore crashed the whole engine load with
``ValueError: not enough values to unpack`` (first seen in evaluation run
22). These tests pin the canonicalization unit-wise and the end-to-end
engine load that used to crash.
"""

from __future__ import annotations

from app.model_generator.builder import generate_model_graph
from app.model_tester.env_protocol import ProtocolEnv
from app.utilities.owlready2_patches import (
    _canonical_pairs,
    install_hermit_prefixed_iri_fix,
)


def test_prefixed_pair_elements_become_bracketed_iris() -> None:
    """Exactly the shape of output that crashed: the second element of a
    pair printed prefixed. After canonicalization owlready2's
    ``split(">, <", 1)`` finds its separator in every pair."""
    block = "(<http://e.org/f1>, rdfs:label)(<http://e.org/f2>, <http://e.org/x>)"
    fixed = _canonical_pairs(block)
    assert fixed == (
        "(<http://e.org/f1>, <http://www.w3.org/2000/01/rdf-schema#label>)"
        "(<http://e.org/f2>, <http://e.org/x>)"
    )
    for pair in fixed[1:-1].split(")("):
        assert ">, <" in pair  # owlready2's split succeeds on every pair


def test_bracketed_blocks_pass_through_unchanged() -> None:
    """Output that was always fine must stay byte-identical (the wrapper
    may not perturb the normal path), including the empty block."""
    block = "(<http://e.org/a>, <http://e.org/b>)"
    assert _canonical_pairs(block) == block
    assert _canonical_pairs("()") == "()"


def test_install_is_idempotent() -> None:
    """Installing twice must not wrap the wrapper (module import already
    installed it once; a second call has to be a no-op)."""
    from owlready2 import reasoning

    install_hermit_prefixed_iri_fix()
    first = reasoning._HERMIT_PROP_REGEXP
    install_hermit_prefixed_iri_fix()
    assert reasoning._HERMIT_PROP_REGEXP is first


def test_engine_loads_model_with_rdfs_label_field() -> None:
    """End to end: a generated model whose field path is rdfs:label runs
    through HermiT during engine load. Without the patch this raised
    ValueError inside sync_reasoner_hermit; with it the load completes."""
    shapes = """
    @prefix sh:   <http://www.w3.org/ns/shacl#> .
    @prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
    @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
    @prefix ex:   <http://example.org/x#> .

    ex:ThingShape a sh:NodeShape ;
        sh:targetClass ex:Thing ;
        sh:property [ sh:path rdfs:label ; sh:datatype xsd:string ] .
    """
    fam_ttl = generate_model_graph(shapes).serialize(format="turtle")
    ProtocolEnv(fam_ttl)  # must not raise
