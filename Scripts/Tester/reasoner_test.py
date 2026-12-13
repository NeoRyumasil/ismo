from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, List, Optional

from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import OWL, RDF
import owlready2
import owlready2.reasoning
from owlready2 import (
    OwlReadyInconsistentOntologyError,
    default_world,
    get_ontology,
    sync_reasoner_pellet,
)

# Namespace & Path
ONTO_IRI_STR = "http://www.semanticweb.org/ismo/ontologies/2026/ismo"
ONTO_IRI = URIRef(ONTO_IRI_STR)
ISMO_URI = f"{ONTO_IRI_STR}#"
ISMO = Namespace(ISMO_URI)
SWRLA = Namespace("http://swrl.stanford.edu/ontologies/3.3/swrla.owl#")

FIBO_PREFIXES = {
    "fibo-be-le-cb": "https://spec.edmcouncil.org/fibo/ontology/BE/LegalEntities/CorporateBodies/",
    "fibo-fbc-fi-fi": "https://spec.edmcouncil.org/fibo/ontology/FBC/FinancialInstruments/FinancialInstruments/",
    "fibo-sec-eq-eq": "https://spec.edmcouncil.org/fibo/ontology/SEC/Equities/EquityInstruments/",
    "fibo-cae-ce-act": "https://spec.edmcouncil.org/fibo/ontology/CAE/CorporateEvents/CorporateActions/",
    "fibo-fbc-fct-mkt": "https://spec.edmcouncil.org/fibo/ontology/FBC/FunctionalEntities/Markets/",
    "fibo-fbc-fct-rga": "https://spec.edmcouncil.org/fibo/ontology/FBC/FunctionalEntities/RegulatoryAgencies/",
    "fibo-fnd-arr-cls": "https://spec.edmcouncil.org/fibo/ontology/FND/Arrangements/ClassificationSchemes/",
    "fibo-fnd-arr-doc": "https://spec.edmcouncil.org/fibo/ontology/FND/Arrangements/Documents/",
    "fibo-ind-mkt-bas": "https://spec.edmcouncil.org/fibo/ontology/IND/MarketIndices/BasketIndices/",
    "fibo-sec-sec-lst": "https://spec.edmcouncil.org/fibo/ontology/SEC/Securities/SecuritiesListings/",
}

INTERNAL_PREFIXES = (
    "owlready_ontology",
    "http://inferrences",
    "http://anonymous",
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# RAM default JVM (MB)
owlready2.reasoning.JAVA_MEMORY = 4096


# Helper
def as_list(val: Any) -> List[Any]:
    """Menormalisasi nilai properti Owlready2 (FunctionalProperty maupun list) menjadi list."""
    if val is None:
        return []
    return val if isinstance(val, list) else [val]


def get_entity(onto: Any, local_name: str) -> Any:
    """Ambil entitas (class/individual) dengan fallback IRI penuh."""
    ent = onto[local_name]
    if ent is not None:
        return ent
    return default_world.search_one(iri=f"{ISMO_URI}{local_name}")


def find_input_ontology(explicit_path: Optional[str]) -> Path:
    if explicit_path:
        p = Path(explicit_path).resolve()
        if not p.exists():
            raise FileNotFoundError(f"File ontologi tidak ditemukan: {p}")
        return p

    candidates = [
        PROJECT_ROOT / "Ontology" / "ismo.ttl",
        PROJECT_ROOT / "Ontology" / "ismo_populated.ttl",
    ]
    for c in candidates:
        if c.exists():
            return c.resolve()

    tried = "\n  - ".join(str(c) for c in candidates)
    raise FileNotFoundError(f"File ontologi tidak ditemukan. Dicari di:\n  - {tried}")


def check_java_available() -> str:
    java_exe = getattr(owlready2, "JAVA_EXE", "java") or "java"
    if Path(java_exe).exists() or shutil.which(java_exe):
        return java_exe
    raise EnvironmentError(
        "Java (JDK/JRE) tidak ditemukan di PATH. Install JDK 11/17 atau set owlready2.JAVA_EXE."
    )


def convert_ttl_to_rdfxml_exact(input_path: Path, temp_owl_path: Path) -> None:
    t0 = time.time()
    g = Graph()
    g.parse(str(input_path), format="turtle")
    g.serialize(destination=str(temp_owl_path), format="xml")
    print(f"[1/3] Loaded {input_path.name} (pure 1:1): {len(g):,} triples ({time.time() - t0:.2f}s)")


def run_pellet_explain(java_exe: str, owl_path: Path) -> None:
    pellet_dir = Path(owlready2.__file__).resolve().parent / "pellet"
    cmd = [
        java_exe,
        f"-Xmx{owlready2.reasoning.JAVA_MEMORY}M",
        "-cp",
        str(pellet_dir / "*"),
        "pellet.Pellet",
        "explain",
        str(owl_path),
    ]
    print("\n--- Pellet Explain (Diagnosa Konflik) ---")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout.strip():
        print(proc.stdout.strip())
    if proc.stderr.strip():
        print(proc.stderr.strip())


# Reasoner
def run_pure_reasoner(
    java_exe: str,
    input_path: Path,
    output_ttl_path: Path,
    debug_level: int,
    infer_prop_values: bool = True,
    infer_data_prop_values: bool = True,
) -> bool:
    with tempfile.TemporaryDirectory() as tmpdir:
        temp_owl = Path(tmpdir) / "ismo_raw.owl"
        convert_ttl_to_rdfxml_exact(input_path, temp_owl)

        onto = get_ontology(str(temp_owl.resolve())).load()

        print("[2/3] Menjalankan Pellet reasoner (OWL + SWRL + Property Values)...")
        t0 = time.time()
        try:
            with onto:
                sync_reasoner_pellet(
                    infer_property_values=infer_prop_values,
                    infer_data_property_values=infer_data_prop_values,
                    debug=debug_level,
                )
        except OwlReadyInconsistentOntologyError as exc:
            print("\n" + "=" * 72)
            print("[FAIL] ONTOLOGI TIDAK KONSISTEN!")
            print("Detail:", exc)
            print("=" * 72)
            run_pellet_explain(java_exe, temp_owl)
            return False

        elapsed = time.time() - t0
        unsat = list(default_world.inconsistent_classes())
        print(f"      [PASS] Ontologi KONSISTEN! Selesai dalam {elapsed:.2f} detik.")
        print(f"      Unsatisfiable classes: {len(unsat)}")
        if unsat:
            print("      [WARN] Kelas unsatisfiable:", [c.name for c in unsat])

        print("\n=== HASIL INFERENSI KELAS ===")
        for cls_name in [
            "ShariaIssuerShare",
            "ScreenedShariaShare",
            "ShariaCompliantShare",
            "NonShariaShare",
            "FlaggedShariaShare",
            "WatchlistListedShare",
            "PreOpeningEligibleShare",
            "HighRiskWatchlistShare",
            "DividendEligibleHolding",
        ]:
            cls = get_entity(onto, cls_name)
            if cls is None:
                continue
            items = sorted(i.name for i in cls.instances())
            sample = ", ".join(items[:8]) + (" ..." if len(items) > 8 else "")
            print(f"  - {cls_name:24s} ({len(items):3d}): {sample}")

        print("\n=== SAMPEL INFERENSI PROPERTI / SWRL ===")
        for share_name in [
            "BBCA_Share",
            "BBRI_Share",
            "BRIS_Share",
            "TLKM_Share",
            "ACST_Share",
            "LAPD_Share",
            "JMAS_Share",
        ]:
            s = get_entity(onto, share_name)
            if not s:
                continue
            boards = [b.name for b in as_list(getattr(s, "listedOnBoard", None))]
            mechs = [m.name for m in as_list(getattr(s, "tradedWithMechanism", None))]
            notasi = [n.name for n in as_list(getattr(s, "hasSpecialNotation", None))]
            min_p = as_list(getattr(s, "minPriceIDR", None))
            frac = as_list(getattr(s, "priceFractionIDR", None))
            step = as_list(getattr(s, "maxPriceStepIDR", None))
            ara = as_list(getattr(s, "araPercentage", None))
            arb = as_list(getattr(s, "arbPercentage", None))
            nom = as_list(getattr(s, "arNominalLimit", None))
            print(
                f"  - {share_name:10s} | Board={boards} | Mech={mechs} | Notasi={notasi}\n"
                f"               | MinPrice={min_p} | Fraksi={frac} | MaxStep={step} "
                f"| ARA={ara} | ARB={arb} | AR_Nom={nom}"
            )

        g_out = Graph()
        g_out.bind("", ISMO)
        g_out.bind("ismo", ISMO)
        g_out.bind("swrla", SWRLA)
        for pfx, uri in FIBO_PREFIXES.items():
            g_out.bind(pfx, Namespace(uri))

        for s, p, o in default_world.as_rdflib_graph():
            s_str, p_str, o_str = str(s), str(p), str(o)
            if any(bad in s_str or bad in p_str or bad in o_str for bad in INTERNAL_PREFIXES):
                continue
            if p == RDF.type and o == OWL.Ontology:
                continue
            g_out.add((s, p, o))

        # Pastikan hanya ada satu deklarasi Ontology IRI resmi
        g_out.add((ONTO_IRI, RDF.type, OWL.Ontology))

        output_ttl_path.parent.mkdir(parents=True, exist_ok=True)
        g_out.serialize(destination=str(output_ttl_path), format="turtle")
        print(f"\n[3/3] Graf terinferensi ({len(g_out):,} triples) tersimpan di:\n      {output_ttl_path}")
        return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Pure Pellet Reasoner Test untuk ISMO.")
    parser.add_argument("--input", default=None, help="Path file ontologi input (.ttl)")
    parser.add_argument("--output", default=None, help="Path file output graf terinferensi (.ttl)")
    parser.add_argument("--debug", type=int, default=1, choices=[0, 1, 2], help="Level debug Pellet")
    parser.add_argument("--memory", type=int, default=4096, help="Alokasi RAM JVM dalam MB (default: 4096)")
    parser.add_argument("--no-prop-values", action="store_true", help="Nonaktifkan infer_property_values (lebih cepat)")
    parser.add_argument("--no-data-prop-values", action="store_true", help="Nonaktifkan infer_data_property_values")
    args = parser.parse_args()

    owlready2.reasoning.JAVA_MEMORY = args.memory

    java_exe = check_java_available()
    input_path = find_input_ontology(args.input)
    output_path = Path(args.output).resolve() if args.output else (input_path.parent / "ismo_inferred.ttl")

    print(f"Input  : {input_path}")
    print(f"Output : {output_path}\n")

    ok = run_pure_reasoner(
        java_exe,
        input_path,
        output_path,
        debug_level=args.debug,
        infer_prop_values=not args.no_prop_values,
        infer_data_prop_values=not args.no_data_prop_values,
    )
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()