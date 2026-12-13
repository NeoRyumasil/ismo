from __future__ import annotations

import argparse
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

from pyshacl import validate
from rdflib import Graph, Namespace
from rdflib.namespace import RDF

ISMO_URI = "http://www.semanticweb.org/ismo/ontologies/2026/ismo#"
SH = Namespace("http://www.w3.org/ns/shacl#")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_TTL = PROJECT_ROOT / "Ontology" / "ismo_inferred.ttl"
DEFAULT_SHAPES_TTL = PROJECT_ROOT / "Ontology" / "ismo_shape.ttl"
DEFAULT_REPORT_TTL = PROJECT_ROOT / "Report" / "shacl_report.ttl"


def short(node: object) -> str:
    s = str(node)
    if s.startswith(ISMO_URI):
        return f"ismo:{s[len(ISMO_URI):]}"
    if s.startswith(str(SH)):
        return f"sh:{s[len(str(SH)):]}"
    return s


def summarize_results(report_graph: Graph) -> Tuple[Counter, Dict[Tuple[str, str, str], List[str]]]:
    severity_counts: Counter = Counter()
    grouped: Dict[Tuple[str, str, str], List[str]] = defaultdict(list)

    for res in report_graph.subjects(RDF.type, SH.ValidationResult):
        sev = short(report_graph.value(res, SH.resultSeverity) or SH.Violation)
        path = short(report_graph.value(res, SH.resultPath) or "(NodeShape/SPARQL)")
        msg = str(report_graph.value(res, SH.resultMessage) or "-")
        focus = short(report_graph.value(res, SH.focusNode) or "-")

        severity_counts[sev] += 1
        grouped[(sev, path, msg)].append(focus)

    return severity_counts, grouped


def run_shacl_evaluation(
    data_path: Path,
    shapes_path: Path,
    report_path: Path,
    inference_mode: str,
    max_samples: int,
) -> bool:
    if not data_path.exists():
        raise FileNotFoundError(f"File data ontologi tidak ditemukan: {data_path}")
    if not shapes_path.exists():
        raise FileNotFoundError(f"File SHACL shapes tidak ditemukan: {shapes_path}")

    t0 = time.time()
    data_g = Graph()
    data_g.parse(str(data_path), format="turtle")
    shapes_g = Graph()
    shapes_g.parse(str(shapes_path), format="turtle")
    print(f"[1/3] Data loaded   : {data_path.name} ({len(data_g):,} triples)")
    print(f"      Shapes loaded : {shapes_path.name} ({len(shapes_g):,} triples)")

    print(f"[2/3] Menjalankan validasi pySHACL (inference='{inference_mode}')...")
    t1 = time.time()
    conforms, results_graph, _ = validate(
        data_graph=data_g,
        shacl_graph=shapes_g,
        inference=inference_mode,
        abort_on_first=False,
        allow_infos=True,
        allow_warnings=True,  # Warning tidak menggagalkan conforms; hanya Violation
        meta_shacl=False,
        advanced=True,
    )
    elapsed = time.time() - t1

    sev_counts, grouped = summarize_results(results_graph)
    n_viol = sev_counts.get("sh:Violation", 0)
    n_warn = sev_counts.get("sh:Warning", 0)
    n_info = sev_counts.get("sh:Info", 0)

    print("\n" + "=" * 76)
    print("HASIL EVALUASI SHACL — ISMO")
    print("=" * 76)
    print(f"Status Conforms : {'[PASS] CONFORMS (0 Violation)' if conforms else '[FAIL] TIDAK CONFORMS'}")
    print(f"Durasi Validasi : {elapsed:.2f} detik (total {time.time() - t0:.2f} detik)")
    print(f"Ringkasan       : Violation = {n_viol} | Warning = {n_warn} | Info = {n_info}")
    print("=" * 76)

    if grouped:
        order = {"sh:Violation": 0, "sh:Warning": 1, "sh:Info": 2}
        for (sev, path, msg), nodes in sorted(
            grouped.items(), key=lambda item: (order.get(item[0][0], 9), -len(item[1]))
        ):
            unique_nodes = sorted(set(nodes))
            sample = ", ".join(unique_nodes[:max_samples])
            tail = f" ... (+{len(unique_nodes) - max_samples} lainnya)" if len(unique_nodes) > max_samples else ""
            print(f"\n[{sev}] ({len(nodes)} temuan) | Path: {path}")
            print(f"  Pesan  : {msg}")
            print(f"  Sampel : {sample}{tail}")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    results_graph.serialize(destination=str(report_path), format="turtle")
    print(f"\n[3/3] Laporan SHACL lengkap tersimpan di:\n      {report_path}")
    return conforms


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluasi SHACL untuk ontologi ISMO.")
    parser.add_argument("--data", default=str(DEFAULT_DATA_TTL), help="File ontologi target (.ttl)")
    parser.add_argument("--shapes", default=str(DEFAULT_SHAPES_TTL), help="File SHACL shapes (.ttl)")
    parser.add_argument("--report", default=str(DEFAULT_REPORT_TTL), help="Output laporan SHACL (.ttl)")
    parser.add_argument(
        "--inference",
        default="none",
        choices=["none", "rdfs", "owlrl", "both"],
        help="Mode inferensi pySHACL (gunakan 'none' untuk ismo_inferred.ttl, 'rdfs' untuk ismo_populated.ttl)",
    )
    parser.add_argument("--samples", type=int, default=8, help="Jumlah sampel focusNode per aturan")
    args = parser.parse_args()

    ok = run_shacl_evaluation(
        data_path=Path(args.data).resolve(),
        shapes_path=Path(args.shapes).resolve(),
        report_path=Path(args.report).resolve(),
        inference_mode=args.inference,
        max_samples=args.samples,
    )
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()