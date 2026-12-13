from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, List, Set

from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS

ISMO_NS = "http://www.semanticweb.org/ismo/ontologies/2026/ismo#"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Isi sesuai penilaian OntoClean kamu: "+R" (rigid), "~R" (semi-rigid), "-R" (non-rigid)
RIGIDITY_ANNOTATIONS: Dict[str, str] = {
    "FinancialInstrument": "+R",
    "EquitySecurity": "+R",
    "IDXListedShare": "+R",
    "ListedIssuer": "+R",
    "ConventionalIssuer": "+R",
    "ShariaIssuer": "+R",
    "ShariaCompliantShare": "~R",
    "ScreenedShariaShare": "~R",
    "ShariaIssuerShare": "~R",
    "NonShariaShare": "~R",
    "FlaggedShariaShare": "-R",
    "WatchlistListedShare": "-R",
    "HighRiskWatchlistShare": "-R",
    "PreOpeningEligibleShare": "-R",
    "DividendEligibleHolding": "-R",
    "ShareHolding": "-R",
}


def short(u: URIRef) -> str:
    s = str(u)
    return f"ismo:{s[len(ISMO_NS):]}" if s.startswith(ISMO_NS) else s


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit pewarisan rigiditas (OntoClean) pada ontologi ISMO.")
    parser.add_argument("--input", default=str(PROJECT_ROOT / "Ontology" / "ismo_inferred.ttl"))
    args = parser.parse_args()

    g = Graph()
    g.parse(args.input, format="turtle")

    classes = sorted(
        [c for c in g.subjects(RDF.type, OWL.Class) if isinstance(c, URIRef) and str(c).startswith(ISMO_NS)],
        key=str,
    )

    parents_of: Dict[str, List[str]] = {}
    children_of: Dict[str, List[str]] = {short(c): [] for c in classes}

    for c in classes:
        cname = short(c)
        ps = [
            short(p) for p in g.objects(c, RDFS.subClassOf)
            if isinstance(p, URIRef) and str(p).startswith(ISMO_NS) and p != c
        ]
        parents_of[cname] = sorted(set(ps))
        for p_short in parents_of[cname]:
            children_of.setdefault(p_short, []).append(cname)

    print("=== PEMETAAN PARENT -> CHILD (ISMO) ===")
    for c in classes:
        cname = short(c)
        local = cname.split(":", 1)[1]
        tag = RIGIDITY_ANNOTATIONS.get(local, "?")
        kids = sorted(set(children_of.get(cname, [])))
        if kids:
            print(f"{cname:34s} [{tag:2s}] -> anak: {', '.join(kids)}")

    print("\n=== CEK PELANGGARAN ATURAN: PARENT (+R) => ANAK HARUS (+R) ===")
    violations = 0
    for c in classes:
        cname = short(c)
        child_local = cname.split(":", 1)[1]
        child_tag = RIGIDITY_ANNOTATIONS.get(child_local)
        for p_short in parents_of[cname]:
            parent_local = p_short.split(":", 1)[1]
            parent_tag = RIGIDITY_ANNOTATIONS.get(parent_local)
            if parent_tag == "+R" and child_tag is not None and child_tag != "+R":
                violations += 1
                print(f"[PELANGGARAN] Parent {p_short} (+R) punya anak {cname} ({child_tag})!")

    if violations == 0:
        print("Tidak ada pelanggaran aturan 'parent +R => anak +R' pada anotasi yang didefinisikan.")


if __name__ == "__main__":
    main()