from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS, XSD
from rdflib.term import Node

ISMO_NS_STR = "http://www.semanticweb.org/ismo/ontologies/2026/ismo#"
ISMO = Namespace(ISMO_NS_STR)
SH = Namespace("http://www.w3.org/ns/shacl#")
SHAPE = Namespace("http://www.semanticweb.org/ismo/ontologies/2026/shapes#")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ONTOLOGY = PROJECT_ROOT / "Ontology" / "ismo.ttl"
DEFAULT_OUT_SHAPES = PROJECT_ROOT / "Ontology" / "ismo_shape.ttl"


def local_name(uri: URIRef) -> str:
    s = str(uri)
    if "#" in s:
        return s.rsplit("#", 1)[1]
    return s.rstrip("/").rsplit("/", 1)[1]


def is_ismo_class(g: Graph, node: Node) -> bool:
    return isinstance(node, URIRef) and str(node).startswith(ISMO_NS_STR) and (node, RDF.type, OWL.Class) in g


def extract_datatype_facets(g: Graph, dt_node: Node) -> Dict[str, Literal]:
    """Mengambil facet XSD (minInclusive, maxInclusive, minExclusive, dll.) dari DatatypeRestriction."""
    facets: Dict[str, Literal] = {}
    if not isinstance(dt_node, BNode):
        return facets
    restrictions_list = g.value(dt_node, OWL.withRestrictions)
    if not isinstance(restrictions_list, BNode):
        return facets
    for item in Collection(g, restrictions_list):
        if not isinstance(item, BNode):
            continue
        for p, o in g.predicate_objects(item):
            if isinstance(p, URIRef) and str(p).startswith(str(XSD)) and isinstance(o, Literal):
                facets[local_name(p)] = o
    return facets


def extract_range_datatype(g: Graph, prop: URIRef) -> tuple[Set[URIRef], Dict[str, Literal]]:
    """Mendeteksi tipe data XSD dan facet numerik dari rdfs:range sebuah DatatypeProperty."""
    datatypes: Set[URIRef] = set()
    facets: Dict[str, Literal] = {}

    for rng in g.objects(prop, RDFS.range):
        if isinstance(rng, URIRef):
            datatypes.add(rng)
        elif isinstance(rng, BNode):
            on_dt = g.value(rng, OWL.onDatatype)
            if isinstance(on_dt, URIRef):
                datatypes.add(on_dt)
            facets.update(extract_datatype_facets(g, rng))

    return datatypes, facets


def add_decimal_or_integer_constraint(out: Graph, pshape: BNode) -> None:
    """Membuat sh:or agar xsd:decimal maupun xsd:integer diterima sebagai nilai desimal."""
    dec_shape = BNode()
    int_shape = BNode()
    out.add((dec_shape, SH.datatype, XSD.decimal))
    out.add((int_shape, SH.datatype, XSD.integer))

    or_list = BNode()
    Collection(out, or_list, [dec_shape, int_shape])
    out.add((pshape, SH["or"], or_list))


def get_descendants(g: Graph, cls: URIRef) -> Set[URIRef]:
    """Mengambil seluruh subclass (langsung maupun tidak langsung) dari sebuah kelas."""
    descendants: Set[URIRef] = set()
    stack = [cls]
    while stack:
        current = stack.pop()
        for sub in g.subjects(RDFS.subClassOf, current):
            if isinstance(sub, URIRef) and sub not in descendants and sub != current:
                descendants.add(sub)
                stack.append(sub)
    return descendants


def generate_shapes(
    ontology_path: Path,
    output_path: Path,
    include_all_classes: bool = False,
    most_specific_only: bool = False,
) -> None:
    g = Graph()
    g.parse(str(ontology_path), format="turtle")

    func_props: Set[URIRef] = set(g.subjects(RDF.type, OWL.FunctionalProperty))
    obj_props: Set[URIRef] = set(g.subjects(RDF.type, OWL.ObjectProperty))
    data_props: Set[URIRef] = set(g.subjects(RDF.type, OWL.DatatypeProperty))

    # Petakan properti -> kelas domain lokal (hanya URIRef non-blank-node, tanpa duplikat)
    class_props: Dict[URIRef, List[URIRef]] = defaultdict(list)
    for prop in sorted(obj_props | data_props, key=str):
        seen_domains: Set[URIRef] = set()
        for dom in g.objects(prop, RDFS.domain):
            if is_ismo_class(g, dom) and dom not in seen_domains:
                seen_domains.add(dom)
                class_props[dom].append(prop)

    # Tentukan kelas target NodeShape
    all_ismo_classes = sorted(
        [c for c in g.subjects(RDF.type, OWL.Class) if isinstance(c, URIRef) and str(c).startswith(ISMO_NS_STR)],
        key=str,
    )
    if include_all_classes:
        target_classes = all_ismo_classes
    else:
        instantiated = {
            t for ind in g.subjects(RDF.type, OWL.NamedIndividual)
            for t in g.objects(ind, RDF.type)
            if is_ismo_class(g, t)
        }
        target_classes = [c for c in all_ismo_classes if class_props.get(c) or c in instantiated]

    target_set = set(target_classes)
    descendants_map = {c: get_descendants(g, c) for c in target_classes}

    out = Graph()
    out.bind("sh", SH)
    out.bind("rdf", RDF)
    out.bind("rdfs", RDFS)
    out.bind("xsd", XSD)
    out.bind("ismo", ISMO)
    out.bind("shape", SHAPE)

    total_prop_shapes = 0

    for cls in target_classes:
        cname = local_name(cls)
        node_shape = SHAPE[f"{cname}GeneratedShape"]
        out.add((node_shape, RDF.type, SH.NodeShape))
        out.add((node_shape, SH.targetClass, cls))
        out.add((node_shape, RDFS.label, Literal(f"Auto-generated shape for ismo:{cname}")))

        for prop in class_props.get(cls, []):
            # Jika aktif, lewati properti di superclass bila ada subclass target yang juga punya properti ini
            if most_specific_only:
                has_more_specific_target = any(
                    sub in target_set and prop in class_props.get(sub, [])
                    for sub in descendants_map.get(cls, set())
                )
                if has_more_specific_target:
                    continue

            pname = local_name(prop)
            pshape = BNode()
            out.add((node_shape, SH.property, pshape))
            out.add((pshape, SH.path, prop))
            total_prop_shapes += 1

            is_func = prop in func_props
            if is_func:
                out.add((pshape, SH.maxCount, Literal(1, datatype=XSD.integer)))

            if prop in obj_props:
                ranges = [r for r in g.objects(prop, RDFS.range) if is_ismo_class(g, r)]
                if len(ranges) == 1:
                    out.add((pshape, SH["class"], ranges[0]))
                out.add((pshape, SH.severity, SH.Warning))
                out.add((
                    pshape,
                    SH.message,
                    Literal(f"[Auto] Cek relasi ismo:{pname} pada ismo:{cname}."),
                ))

            elif prop in data_props:
                datatypes, facets = extract_range_datatype(g, prop)
                if len(datatypes) == 1:
                    dt = next(iter(datatypes))
                    if dt == XSD.decimal:
                        add_decimal_or_integer_constraint(out, pshape)
                    else:
                        out.add((pshape, SH.datatype, dt))
                for facet_name, facet_val in facets.items():
                    sh_facet = SH[facet_name]
                    if facet_name in {"minInclusive", "maxInclusive", "minExclusive", "maxExclusive"}:
                        out.add((pshape, sh_facet, facet_val))
                out.add((pshape, SH.severity, SH.Violation if is_func or facets else SH.Warning))
                out.add((
                    pshape,
                    SH.message,
                    Literal(f"[Auto] Cek nilai literal ismo:{pname} pada ismo:{cname}."),
                ))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    out.serialize(destination=str(output_path), format="turtle")
    print(f"Ontologi dianalisis  : {ontology_path.name} ({len(g):,} triples)")
    print(f"NodeShape dibuat     : {len(target_classes)} kelas")
    print(f"PropertyShape dibuat : {total_prop_shapes} constraint")
    print(f"Tersimpan di         : {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Deteksi ontologi OWL & generate baseline SHACL shapes.")
    parser.add_argument("--input", default=str(DEFAULT_ONTOLOGY), help="File ontologi input (.ttl)")
    parser.add_argument("--output", default=str(DEFAULT_OUT_SHAPES), help="File output SHACL shapes (.ttl)")
    parser.add_argument("--all-classes", action="store_true", help="Buat NodeShape untuk seluruh kelas ismo:")
    parser.add_argument(
        "--most-specific-only",
        action="store_true",
        help="Hindari duplikasi properti pada superclass bila subclass target juga memilikinya",
    )
    args = parser.parse_args()

    generate_shapes(
        ontology_path=Path(args.input).resolve(),
        output_path=Path(args.output).resolve(),
        include_all_classes=args.all_classes,
        most_specific_only=args.most_specific_only,
    )

if __name__ == "__main__":
    main()