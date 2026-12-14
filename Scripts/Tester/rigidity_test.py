from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, List

from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF, RDFS

ISMO_NS = "http://www.semanticweb.org/ismo/ontologies/2026/ismo#"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Label OntoClean: "+R" (Rigid) dan "-R" (Non-Rigid)
RIGIDITY_ANNOTATIONS: Dict[str, str] = {
    
    # RIGID (+R) 

    # Instrumen Dasar
    "FinancialInstrument": "+R",
    "EquitySecurity": "+R",
    "OtherShariaSecurity": "+R",

    # Aksi Korporasi & Efek Harga (Event / Perdurant)
    "CorporateAction": "+R",
    "DividendAction": "+R",
    "CashDividend": "+R",
    "InterimCashDividend": "+R",
    "RightsIssueAction": "+R",
    "StockSplitAction": "+R",
    "MarketPriceEffect": "+R",
    "ExDividendPriceAdjustment": "+R",

    # Infrastruktur Pasar, Papan, Mekanisme & Indeks
    "MarketInfrastructure": "+R",
    "ListingBoard": "+R",
    "MainBoard": "+R",
    "DevelopmentBoard": "+R",
    "AccelerationBoard": "+R",
    "NewEconomyBoard": "+R",
    "WatchlistBoard": "+R",
    "TradingMechanism": "+R",
    "ContinuousAuction": "+R",
    "FullCallAuction": "+R",
    "AutoRejectionRule": "+R",
    "EquityIndex": "+R",
    "CompositeIndex": "+R",
    "LiquidIndex": "+R",
    "ShariaIndex": "+R",

    # Klasifikasi, Aturan & Dokumen Regulasi
    "RegulatoryClassification": "+R",
    "IDXICSector": "+R",
    "ShariaSecuritiesList": "+R",
    "PeriodicDES": "+R",
    "IncidentalDES": "+R",
    "ShariaScreeningRule": "+R",
    "SpecialNotation": "+R",
    "BankruptcyOrPKPUNotation": "+R",
    "ComplianceReportingNotation": "+R",
    "FinancialDistressNotation": "+R",
    "MultiVotingOrNewEconNotation": "+R",
    "RegulatorySanctionNotation": "+R",
    "SpecialMonitoringNotation": "+R",

    # Aktivitas Bisnis
    "BusinessActivity": "+R",
    "PermissibleBusinessActivity": "+R",
    "ProhibitedBusinessActivity": "+R",
    "GamblingActivity": "+R",
    "HaramOrHarmfulProductActivity": "+R",
    "InterestBasedFinancialActivity": "+R",
    "UncertaintyRiskActivity": "+R",

    # Lembaga Pasar & Regulator
    "MarketParticipant": "+R",
    "RegulatoryAgency": "+R",
    "CapitalMarketRegulator": "+R",
    "StockExchange": "+R",

    # NON-RIGID (-R)

    # Peran Emiten & Saham Tercatat (bisa delisting / berubah status)
    "IDXListedShare": "-R",
    "ListedIssuer": "-R",
    "ConventionalIssuer": "-R",
    "ShariaIssuer": "-R",

    # Status Kepatuhan Syariah (dinamis per evaluasi DES Mei & November)
    "ShariaCompliantShare": "-R",
    "ScreenedShariaShare": "-R",
    "ShariaIssuerShare": "-R",
    "NonShariaShare": "-R",

    # Status Pemantauan, Notasi & Perdagangan (sementara / kondisional)
    "WatchlistListedShare": "-R",
    "FlaggedShariaShare": "-R",
    "HighRiskWatchlistShare": "-R",
    "PreOpeningEligibleShare": "-R",

    # Kepemilikan & Kelayakan Dividen (kondisional terhadap waktu / Cum Date)
    "ShareHolding": "-R",
    "DividendEligibleHolding": "-R",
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
    unannotated = []
    for c in classes:
        cname = short(c)
        local = cname.split(":", 1)[1]
        tag = RIGIDITY_ANNOTATIONS.get(local, "?")
        if tag == "?":
            unannotated.append(cname)
        kids = sorted(set(children_of.get(cname, [])))
        if kids:
            print(f"{cname:34s} [{tag:2s}] -> anak: {', '.join(kids)}")

    if unannotated:
        print(f"\n[WARN] Kelas belum dianotasi ({len(unannotated)}): {', '.join(unannotated)}")

    print("\n=== 1. CEK ATURAN BAKU ONTOCLEAN: PARENT (-R) TIDAK BOLEH PUNYA ANAK (+R) ===")
    strict_violations = 0
    for c in classes:
        cname = short(c)
        child_tag = RIGIDITY_ANNOTATIONS.get(cname.split(":", 1)[1])
        for p_short in parents_of[cname]:
            parent_tag = RIGIDITY_ANNOTATIONS.get(p_short.split(":", 1)[1])
            if parent_tag == "-R" and child_tag == "+R":
                strict_violations += 1
                print(f"[PELANGGARAN ONTOCLEAN] Parent {p_short} (-R) punya anak {cname} (+R)!")

    if strict_violations == 0:
        print("[PASS] 0 pelanggaran pada aturan baku OntoClean (-R -> +R).")

    print("\n=== 2. CEK PEWARISAN KETAT: PARENT (+R) -> ANAK (-R) (TRADE-OFF OWL/PELLET) ===")
    tradeoff_cases = 0
    for c in classes:
        cname = short(c)
        child_tag = RIGIDITY_ANNOTATIONS.get(cname.split(":", 1)[1])
        for p_short in parents_of[cname]:
            parent_tag = RIGIDITY_ANNOTATIONS.get(p_short.split(":", 1)[1])
            if parent_tag == "+R" and child_tag == "-R":
                tradeoff_cases += 1
                print(f"[CATATAN] Parent {p_short} (+R) punya anak {cname} (-R).")

    if tradeoff_cases == 0:
        print("Tidak ada kasus Parent (+R) -> Anak (-R).")

    print(f"\nRingkasan: Pelanggaran Baku (-R -> +R) = {strict_violations} | Catatan (+R -> -R) = {tradeoff_cases}")


if __name__ == "__main__":
    main()