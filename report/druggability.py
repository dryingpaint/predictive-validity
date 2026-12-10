"""Which proteins get drugged, whether their kind predicts a wrong-target failure, and which Mendelian diseases are
tried.

    python -m report.druggability

Reads preclin.protein_class (pipeline.protein_class), preclin.gene_disease_mechanism (pipeline.targets mechanism),
the primary targets of every program (preclin.moiety_target), the Phase 2 and 3 stops of report/output/stop_causes
programs.csv with their failure modes (report.engaged_modes), and the disease landscape of report.gene_discovery.
Writes report/output/druggability/: genes.csv (each protein-coding gene's family, location, and whether it causes a
Mendelian disease or is a trial target), stops.csv, diseases.csv, numbers.json and the figure (PNG, SVG, PDF, values).

(a) The share of each protein family and location among the genes of the Mendelian diseases with their gene found,
against the share among the proteins that drug programs target. (b) The share of Phase 2 and 3 stops whose target
turned out not to cause the disease, by the kind of target, against every stop. (c) The share of the Mendelian
diseases with one known gene that a drug program has tried, and that have an FDA-approved drug, by how the gene's
variants act. (d) The drugs against KRAS entering their first trial each year, with the year its drug pocket was
found and the year of the first approval. Family and location are read from UniProt alone, never from whether a drug
exists.
"""
from __future__ import annotations

import json
import os
import urllib.request

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from pipeline.gene_discovery import CLASSES, PAIRS_SQL
from report import frame
from report import style as journal
from report.engaged_modes import engaged_modes
from report.figures import styled
from report.gene_discovery import GENE_FOUND, landscape, wilson

OUT = os.path.join(frame.REPO, "report", "output", "druggability")
STOPS = os.path.join(frame.REPO, "report", "output", "stop_causes", "programs.csv")
CLASS_SQL = "SELECT symbol, ensembl_id, family, location FROM preclin.protein_class"
TARGETS_SQL = """SELECT DISTINCT mt.moiety_id, t.ensembl_id FROM preclin.moiety_target mt
                 JOIN preclin.moiety m USING (moiety_id) JOIN public.targets t ON t.id = mt.target_id
                 WHERE mt.is_primary AND m.target_kind = 'human_protein'"""
PROGRAM_MOIETIES_SQL = "SELECT DISTINCT moiety_id FROM preclin.dev_program"
MECHANISM_SQL = "SELECT ensembl_id, mondo_id, risk_mechanism FROM preclin.gene_disease_mechanism"
HGNC_SQL = "SELECT symbol, ensembl_id FROM preclin.hgnc_gene WHERE ensembl_id IS NOT NULL"
# Gene2Phenotype's curated molecular mechanism of each gene-disease pair, the external check on the LLM's labels
G2P_URL = "https://www.ebi.ac.uk/gene2phenotype/api/panel/all/download/"
G2P = os.path.join(frame.REPO, ".cache", "g2p", "g2p_all.csv")
G2P_MECHANISMS = {"loss of function": "loss_of_function", "gain of function": "gain_of_function",
                  "dominant negative": "dominant_negative"}
# The first trial of each drug whose primary target is a given gene
FIRST_TRIAL_SQL = """SELECT mt.moiety_id, min(s.start_date) AS first_trial
                     FROM preclin.moiety_target mt JOIN public.targets t ON t.id = mt.target_id
                     JOIN preclin.dev_program p USING (moiety_id) JOIN preclin.dev_program_trial dt USING (program_id)
                     JOIN preclin.ctgov_study s USING (nct_id)
                     WHERE mt.is_primary AND t.symbol = %s GROUP BY 1"""
CASE = "KRAS"
# Dated events of the case shown in panel d: the switch-II pocket of the G12C mutant (Ostrem et al., Nature 2013)
# and the first FDA approval of a KRAS inhibitor (sotorasib, May 2021)
CASE_EVENTS = [(2013, "Pocket found"), (2021, "First approval")]

FAMILIES = {"gpcr": "GPCR", "ion_channel": "Ion channel", "nuclear_receptor": "Nuclear receptor", "kinase": "Kinase",
            "enzyme": "Other enzyme", "transporter": "Transporter", "receptor": "Other receptor",
            "ligand": "Hormone, cytokine or\ngrowth factor", "transcription_factor": "Transcription factor",
            "other": "Scaffold, structural\nand other"}
LOCATIONS = {"cell_surface": "Cell surface", "secreted": "Secreted", "intracellular": "Inside the cell"}
# A disease's mechanism from its genes' (pipeline.targets mechanism), the order of panel c
MECHANISMS = {"gain_of_function": "Gain of function", "dominant_negative": "Dominant negative",
              "loss_of_function": "Loss of function", "mixed": "Gene acts both ways",
              "unknown": "Not established"}


def disease_mechanism(ms: set[str]) -> str:
    """One disease's mechanism from those of its genes: the one they share; dominant negative when some genes act so
    and none gains function; mixed when some lose and others gain function (or one acts both ways); unknown when no
    gene's is established."""
    ms = ms - {"unknown", "none"}
    if not ms:
        return "unknown"
    if "mixed" in ms or {"loss_of_function", "gain_of_function"} <= ms:
        return "mixed"
    if "gain_of_function" in ms:
        return "gain_of_function"
    return "dominant_negative" if "dominant_negative" in ms else "loss_of_function"


def genes() -> pd.DataFrame:
    """Every protein-coding gene with its family and location, whether it causes a Mendelian disease with its gene
    found, and whether it is a primary target of a drug program."""
    g = frame.query(CLASS_SQL)
    causal = set(frame.query(PAIRS_SQL, (list(CLASSES),)).symbol)
    targets = frame.query(TARGETS_SQL)
    targets = targets[targets.moiety_id.isin(frame.query(PROGRAM_MOIETIES_SQL).moiety_id)]
    return g.assign(mendelian=g.symbol.isin(causal), target=g.ensembl_id.isin(targets.ensembl_id))


def stops(g: pd.DataFrame) -> pd.DataFrame:
    """Every Phase 2 and 3 stop of the headline window (report.stop_causes) with whether its target turned out not to
    cause the disease (an engaged-without-benefit efficacy stop of failure mode not_causal, as Fig. 1b counts it), and
    the family and location of its primary targets: the one they share, multiple when they differ, none when the drug
    has no human protein target."""
    d = pd.read_csv(STOPS)
    d = d[d.headline & d.shown.notna()]
    mode = engaged_modes().set_index("key")["mode"]
    engaged = d.shown.eq("efficacy") & d.subcause.eq("engaged_no_benefit")
    d = d.assign(not_causal=engaged & d.key.map(mode).eq("not_causal"))
    of = frame.query(TARGETS_SQL).merge(g[["ensembl_id", "family", "location"]], on="ensembl_id")
    one = lambda s: s.iat[0] if s.nunique() == 1 else "multiple"
    by = of.groupby("moiety_id").agg(family=("family", one), location=("location", one))
    return d.assign(family=d.moiety_id.map(by.family).fillna("none"),
                    location=d.moiety_id.map(by.location).fillna("none"))[
        ["key", "moiety_id", "mondo_id", "phase", "shown", "not_causal", "family", "location"]]


def diseases(c: pd.DataFrame) -> pd.DataFrame:
    """The Mendelian diseases with their gene found (report.gene_discovery landscape) with their curated genes and
    mechanism. A disease whose class says its gene is found but that has no gene in the curated lists has genes 0."""
    pairs = frame.query(PAIRS_SQL, (list(CLASSES),))
    mech = pairs.merge(frame.query(HGNC_SQL), on="symbol").merge(frame.query(MECHANISM_SQL),
                                                                  on=["ensembl_id", "mondo_id"])
    by = mech.groupby("mondo_id").risk_mechanism.agg(lambda s: disease_mechanism(set(s)))
    d = c[c["class"].isin(GENE_FOUND)]
    return d.assign(genes=d.mondo_id.map(pairs.groupby("mondo_id").symbol.nunique()).fillna(0).astype(int),
                    mechanism=d.mondo_id.map(by).fillna("unknown"))


def g2p_agreement() -> dict:
    """How often the LLM's mechanism of a Mendelian gene-disease pair matches Gene2Phenotype's, over the pairs where
    both state one (G2P_MECHANISMS; G2P downloaded once into .cache/g2p)."""
    if not os.path.exists(G2P):
        os.makedirs(os.path.dirname(G2P), exist_ok=True)
        urllib.request.urlretrieve(G2P_URL, G2P)
    g = pd.read_csv(G2P)
    g = g[g["molecular mechanism"].isin(G2P_MECHANISMS) & g["confidence"].isin(["definitive", "strong", "moderate"])]
    g = g.assign(symbol=g["gene symbol"], mondo_id=g["disease MONDO"],
                 g2p=g["molecular mechanism"].map(G2P_MECHANISMS))[["symbol", "mondo_id", "g2p"]].drop_duplicates()
    pairs = frame.query(PAIRS_SQL, (list(CLASSES),)).merge(frame.query(HGNC_SQL), on="symbol")
    m = pairs.merge(frame.query(MECHANISM_SQL), on=["ensembl_id", "mondo_id"]).merge(g, on=["symbol", "mondo_id"])
    m = m[m.risk_mechanism.isin(list(G2P_MECHANISMS.values()))]
    return {"pairs": len(m), "agree": float(m.risk_mechanism.eq(m.g2p).mean()) if len(m) else None,
            "crosstab": pd.crosstab(m.g2p, m.risk_mechanism).to_dict()}


def case_entries() -> pd.DataFrame:
    """The drugs whose primary target is CASE entering their first trial, per year."""
    t = frame.query(FIRST_TRIAL_SQL, (CASE,))
    year = pd.to_datetime(t.first_trial).dt.year
    return year.value_counts().sort_index().rename_axis("year").rename("drugs").reset_index()


def rows(axis_names: list[tuple[str, dict]]) -> list[tuple[float, str | None, str]]:
    """(y, key or None for a heading, label) down the shared rows of panels a and b."""
    out, y = [], 0.0
    for heading, names in axis_names:
        out.append((y, None, heading))
        y -= 1
        for k, lab in names.items():
            out.append((y, k, lab))
            y -= 1
        y -= 0.4
    return out


def label_rows(ax, layout) -> None:
    ax.set_yticks([y for y, _, _ in layout], [lab for _, _, lab in layout])
    for t, (_, k, _) in zip(ax.get_yticklabels(), layout):
        if k is None:
            t.set_fontweight("bold")
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)


@styled
def figure(g: pd.DataFrame, s: pd.DataFrame, d: pd.DataFrame, case: pd.DataFrame) -> None:
    fig = plt.figure(figsize=(journal.DOUBLE, 150 * journal.MM))
    a = fig.add_axes((0.2, 0.42, 0.33, 0.55))
    b = fig.add_axes((0.62, 0.42, 0.33, 0.55), sharey=a)
    c = fig.add_axes((0.2, 0.06, 0.33, 0.25))
    e = fig.add_axes((0.66, 0.06, 0.32, 0.25))
    for x, y, letter in ((0.005, 0.99, "a"), (0.56, 0.99, "b"), (0.005, 0.34, "c"), (0.58, 0.34, "d")):
        fig.text(x, y, letter, fontsize=journal.PANEL, fontweight="bold", va="top")
    layout = rows([("Protein family", FAMILIES), ("Location", LOCATIONS)])
    values = []

    # (a) share of Mendelian disease genes vs share of trial targets
    groups = [("mendelian", "Genes of Mendelian diseases", journal.BLUE),
              ("target", "Drug-program targets", journal.VERMILION)]
    n = {k: int(g[k].sum()) for k, _, _ in groups}
    for y, k, _ in layout:
        if k is None:
            continue
        col = "family" if k in FAMILIES else "location"
        share = {gk: (g[g[gk]][col] == k).mean() * 100 for gk, _, _ in groups}
        a.plot([share["mendelian"], share["target"]], [y, y], color=journal.NEUTRAL, linewidth=1.0, zorder=1)
        for gk, glab, colour in groups:
            a.scatter(share[gk], y, s=14, color=colour, zorder=2, linewidth=0,
                      label=f"{glab} ({n[gk]:,})" if y == layout[1][0] else None)
            values.append({"panel": "a", "axis": col, "level": k, "group": gk, "share": share[gk] / 100,
                           "genes": int((g[g[gk]][col] == k).sum()), "of": n[gk]})
    a.set_xlim(0, None)
    a.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    a.set_xlabel("Share of the genes")
    a.legend(loc="upper right", fontsize=journal.FLOOR, handletextpad=0.2, borderaxespad=0)
    label_rows(a, layout)

    # (b) share of stops whose target was not causal, by kind of target
    overall = s.not_causal.mean() * 100
    for y, k, _ in layout:
        if k is None:
            continue
        col = "family" if k in FAMILIES else "location"
        x = s[s[col].eq(k)]
        if len(x) == 0:
            continue
        kk = int(x.not_causal.sum())
        lo, hi = wilson(kk, len(x))
        b.plot([lo * 100, hi * 100], [y, y], color=journal.INK, linewidth=0.75)
        b.scatter(kk / len(x) * 100, y, s=14, color=journal.EFFICACY_PARTS["engaged_no_benefit"], zorder=3,
                  linewidth=0)
        b.text(hi * 100 + 1, y, f"{kk}/{len(x):,}", va="center", fontsize=journal.FLOOR)
        values.append({"panel": "b", "axis": col, "level": k, "stops": len(x), "not_causal": kk,
                       "share": kk / len(x), "lo": lo, "hi": hi})
    b.axvline(overall, color=journal.NEUTRAL, linewidth=0.5, linestyle=(0, (2, 2)), zorder=0)
    b.text(overall, layout[0][0] + 0.6, f"All stops {overall:.1f}%", ha="center", va="bottom",
           fontsize=journal.FLOOR)
    b.set_xlim(0, 45)
    b.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    b.set_xlabel("Phase 2 and 3 stops whose target\ndid not cause the disease")
    b.tick_params(axis="y", labelleft=False, length=0)
    b.spines["left"].set_visible(False)
    a.set_ylim(layout[-1][0] - 0.6, layout[0][0] + 1.2)

    # (c) Mendelian diseases of one known gene tried and approved, by mechanism: a disease of many genes is a broader
    # term that programs reach more often whatever its genes do
    d = d[d.genes.eq(1)]
    for i, (k, lab) in enumerate(MECHANISMS.items()):
        x = d[d.mechanism.eq(k)]
        for j, (col, slab, colour) in enumerate([("tried", "Drug program", journal.SKY),
                                                 ("approved", "FDA-approved drug", journal.INK)]):
            kk, nn = int(x[col].sum()), len(x)
            lo, hi = wilson(kk, nn)
            y = -i + 0.2 - 0.4 * j
            c.barh(y, kk / nn * 100, height=0.36, color=colour, linewidth=0, label=slab if i == 0 else None)
            c.plot([lo * 100, hi * 100], [y, y], color=journal.INK, linewidth=0.5)
            c.text(hi * 100 + 0.3, y, f"{kk / nn:.1%}", va="center", fontsize=journal.FLOOR)
            values.append({"panel": "c", "axis": "mechanism", "level": k, "group": col, "diseases": nn,
                           "reached": kk, "share": kk / nn, "lo": lo, "hi": hi})
    c.set_yticks([-i for i in range(len(MECHANISMS))],
                 [f"{lab} (n = {int(d.mechanism.eq(k).sum()):,})" for k, lab in MECHANISMS.items()])
    c.set_xlim(0, 18)
    c.xaxis.set_major_locator(plt.MultipleLocator(2))
    c.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    c.set_xlabel("Share of the Mendelian diseases with one known gene")
    c.legend(loc="upper right", fontsize=journal.FLOOR, handlelength=1.0)
    c.tick_params(axis="y", length=0)
    c.spines["left"].set_visible(False)

    # (d) the case: new drugs against CASE entering trials each year
    years = range(int(case.year.min()), int(case.year.max()) + 1)
    per_year = case.set_index("year").drugs.reindex(years, fill_value=0)
    e.bar(per_year.index, per_year.values, width=0.75, color=journal.INK, linewidth=0)
    for yr, lab in CASE_EVENTS:
        e.axvline(yr, color=journal.VERMILION, linewidth=0.75, linestyle=(0, (2, 2)))
        e.text(yr - 0.3, per_year.max() * 1.02, lab, ha="right", va="top", fontsize=journal.FLOOR,
               color=journal.VERMILION)
    e.set_xlabel("Year of first trial")
    e.set_ylabel(f"New {CASE} drugs in trials")
    values += [{"panel": "d", "axis": "year", "level": int(yr), "drugs": int(n)} for yr, n in per_year.items()]
    journal.save(fig, os.path.join(OUT, "figure"), pd.DataFrame(values))


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    g = genes()
    s = stops(g)
    d = diseases(landscape())
    g.to_csv(os.path.join(OUT, "genes.csv"), index=False)
    s.to_csv(os.path.join(OUT, "stops.csv"), index=False)
    d.to_csv(os.path.join(OUT, "diseases.csv"), index=False)
    n = {"genes": len(g), "mendelian_genes": int(g.mendelian.sum()), "target_genes": int(g.target.sum()),
         "stops": len(s), "not_causal": int(s.not_causal.sum()),
         "stops_by_family": s.family.value_counts().to_dict(), "stops_by_location": s.location.value_counts().to_dict(),
         "diseases": len(d), "no_curated_gene": int(d.genes.eq(0).sum()), "one_gene": int(d.genes.eq(1).sum()),
         "mechanism": d.mechanism.value_counts().to_dict(),
         "one_gene_by_mechanism": d[d.genes.eq(1)].groupby("mechanism").agg(
             diseases=("tried", "size"), tried=("tried", "mean"),
             approved=("approved", "mean")).to_dict(orient="index"),
         "tried_by_genes": {"none": float(d[d.genes.eq(0)].tried.mean()), "one": float(d[d.genes.eq(1)].tried.mean()),
                            "several": float(d[d.genes.gt(1)].tried.mean())}}
    n["g2p"] = g2p_agreement()
    k = case_entries()
    n["case"] = {"gene": CASE, "drugs": int(k.drugs.sum()),
                 "before_2018": int(k[k.year < 2018].drugs.sum()), "from_2018": int(k[k.year >= 2018].drugs.sum())}
    with open(os.path.join(OUT, "numbers.json"), "w") as f:
        json.dump(n, f, indent=1)
    figure(g, s, d, k)
    print(json.dumps(n, indent=1))


if __name__ == "__main__":
    main()
