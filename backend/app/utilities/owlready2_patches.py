"""Workaround for an owlready2 bug in parsing HermiT's inferred-property output.

owlready2 (still present in 0.51) parses HermiT's property-assertion dump
with ``pair[1:-1].split(">, <", 1)``, assuming every individual/property is
printed as ``<full-iri>``. HermiT, however, prints IRIs from the built-in
namespaces in PREFIXED form (``rdfs:label``, not
``<http://www.w3.org/2000/01/rdf-schema#label>``), so any model that uses
such an IRI as the object of an object property crashes the parser with
``ValueError: not enough values to unpack``. We hit this the first time with
SEMIC Core Person, whose shapes use ``rdfs:label`` and ``rdfs:seeAlso`` as
field paths (the generated FAM then asserts
``field obop:containsDatatype rdfs:label``).

The fix wraps ``owlready2.reasoning._HERMIT_PROP_REGEXP`` so that its
``findall`` canonicalizes the matched pair lists BEFORE owlready2's own
loop splits them: every element that is a prefixed name becomes a
``<full-iri>``. Elements are handled one by one (an IRI cannot contain
", ", so splitting on it is safe) - no blind text substitution that could
corrupt an IRI. Everything else in owlready2 runs unchanged.
"""

from __future__ import annotations

import re

_PREFIXES = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}
_PREFIXED_NAME = re.compile(r"(rdf|rdfs|owl|xsd):([A-Za-z_][\w.-]*)\Z")


def _canonical_element(element: str) -> str:
    """``rdfs:label`` -> ``<http://...#label>``; bracketed IRIs unchanged."""
    element = element.strip()
    match = _PREFIXED_NAME.match(element)
    if match:
        return f"<{_PREFIXES[match.group(1)]}{match.group(2)}>"
    return element


def _canonical_pairs(block: str) -> str:
    """Canonicalize a HermiT pair block ``(<a>, rdfs:x)(<b>, <c>)...``."""
    if len(block) < 2 or not block.strip("()"):
        return block
    pairs = block[1:-1].split(")(")
    fixed = [
        ", ".join(_canonical_element(e) for e in pair.split(", ")) for pair in pairs
    ]
    return "(" + ")(".join(fixed) + ")"


class _CanonicalizingRegexp:
    """Drop-in for owlready2's compiled regexp: same findall, fixed output."""

    def __init__(self, inner: re.Pattern[str]) -> None:
        self._inner = inner

    def findall(self, output: str) -> list[tuple[str, str, str]]:
        return [
            (
                _canonical_element(prop),
                _canonical_pairs(knowns),
                _canonical_pairs(possibles),
            )
            for prop, knowns, possibles in self._inner.findall(output)
        ]


def install_hermit_prefixed_iri_fix() -> None:
    """Install the wrapper once; safe to call repeatedly."""
    from owlready2 import reasoning

    if not isinstance(reasoning._HERMIT_PROP_REGEXP, _CanonicalizingRegexp):
        reasoning._HERMIT_PROP_REGEXP = _CanonicalizingRegexp(
            reasoning._HERMIT_PROP_REGEXP
        )
