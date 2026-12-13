from pathlib import Path
from rdflib import BNode, Graph
from rdflib.namespace import OWL, RDF, RDFS

INPUT_TTL = Path(r"E:\Github\ismo\Ontology\ismo_clean.ttl")
OUTPUT_TTL = Path(r"E:\Github\ismo\Ontology\ismo_fast.ttl")


def remove_bnode_subtree(g: Graph, root: BNode) -> None:
    stack = [root]
    visited = set()
    while stack:
        node = stack.pop()
        if node in visited or any(True for _ in g.triples((None, None, node))):
            continue
        visited.add(node)
        for s, p, o in list(g.triples((node, None, None))):
            g.remove((s, p, o))
            if isinstance(o, BNode):
                stack.append(o)


def restriction_sig(g: Graph, node: BNode):
    if (node, RDF.type, OWL.Restriction) not in g:
        return None
    prop = g.value(node, OWL.onProperty)
    if prop is None:
        return None
    for pred in (OWL.someValuesFrom, OWL.allValuesFrom, OWL.qualifiedCardinality, OWL.minQualifiedCardinality):
        val = g.value(node, pred)
        if val is not None:
            filler = g.value(node, OWL.onClass) or g.value(node, OWL.onDataRange)
            return (prop, pred, val, filler)
    return None


g = Graph()
g.parse(str(INPUT_TTL), format="turtle")
before = len(g)

# 1. Ubah qualifiedCardinality "1" pada Functional DatatypeProperty -> someValuesFrom
#    (100% setara secara logika OWL, tapi melewati bug performa DataCardinalityRule di Pellet)
func_data_props = (
    set(g.subjects(RDF.type, OWL.DatatypeProperty))
    & set(g.subjects(RDF.type, OWL.FunctionalProperty))
)

converted = 0
for r in set(g.subjects(RDF.type, OWL.Restriction)):
    prop = g.value(r, OWL.onProperty)
    card = g.value(r, OWL.qualifiedCardinality)
    dr = g.value(r, OWL.onDataRange)
    if prop in func_data_props and card is not None and str(card) == "1" and dr is not None:
        g.remove((r, OWL.qualifiedCardinality, card))
        g.remove((r, OWL.onDataRange, dr))
        g.add((r, OWL.someValuesFrom, dr))
        converted += 1

# 2. Hapus duplikasi BNode subClassOf yang sudah ada di superclass atau di equivalentClass sendiri
to_drop = []
for cls in set(g.subjects(RDF.type, OWL.Class)):
    if isinstance(cls, BNode):
        continue
    parent_sigs = set()
    for parent in g.objects(cls, RDFS.subClassOf):
        if isinstance(parent, BNode) or parent == cls:
            continue
        for pb in g.objects(parent, RDFS.subClassOf):
            if isinstance(pb, BNode):
                sig = restriction_sig(g, pb)
                if sig:
                    parent_sigs.add(sig)

    has_equiv = any(True for _ in g.objects(cls, OWL.equivalentClass))
    for b in list(g.objects(cls, RDFS.subClassOf)):
        if not isinstance(b, BNode):
            continue
        sig = restriction_sig(g, b)
        if sig and sig in parent_sigs:
            to_drop.append((cls, RDFS.subClassOf, b))
        elif has_equiv and (
            (b, OWL.intersectionOf, None) in g or (b, OWL.unionOf, None) in g
        ):
            to_drop.append((cls, RDFS.subClassOf, b))

for s, p, o in to_drop:
    g.remove((s, p, o))
    remove_bnode_subtree(g, o)

g.serialize(destination=str(OUTPUT_TTL), format="turtle")
print(f"Converted QCR->someValuesFrom: {converted} | Removed dup subClassOf: {len(to_drop)}")
print(f"Triples: {before:,} -> {len(g):,} (saved to {OUTPUT_TTL})")