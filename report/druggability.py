"""Which proteins get drugged, whether their kind predicts a wrong-target failure, and which Mendelian diseases are
tried.

    python -m report.druggability

Reads preclin.protein_class (pipeline.protein_class), gnomAD constraint (public.gene_constraint),
preclin.gene_disease_mechanism (pipeline.targets mechanism), the primary targets of every program
(preclin.moiety_target), the Phase 2 cohort of report/output/section1 phase_cohort_rows.csv, the traced stops of
report/output/stop_causes programs.csv with their failure modes (report.engaged_modes), and the disease landscape of
report.gene_discovery. Writes report/output/druggability/: genes.csv (each protein-coding gene's family, location and
LOEUF band, and whether it causes a Mendelian disease or is a trial target), programs.csv (each Phase 2 program's
fate and target), diseases.csv, numbers.json and the figure (PNG, SVG, PDF, values).

(a) The share of each protein family, location and LOEUF band among the genes of the Mendelian diseases with their
gene found, against the share among the proteins that drug programs target. (b) What became of every program that
entered Phase 2 in the Section 1 window (approved, stopped by cause, or still running), for all programs and by the
kind of target. (c) The share of the Mendelian diseases with one known gene that a drug program has tried, and that
have an FDA-approved drug, by how the gene's variants act. (d) The drugs against KRAS entering their first trial each
year, with the year its drug pocket was found and the year of the first approval. Family and location are read from
UniProt alone, and LOEUF from population variation, never from whether a drug exists.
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
from pipeline.stops import keys
from report.engaged_modes import engaged_modes
from report.figures import styled
from report.gene_discovery import GENE_FOUND, landscape, wilson

OUT = os.path.join(frame.REPO, "report", "output", "druggability")
STOPS = os.path.join(frame.REPO, "report", "output", "stop_causes", "programs.csv")
COHORT = os.path.join(frame.REPO, "report", "output", "section1", "phase_cohort_rows.csv")
CLASS_SQL = "SELECT symbol, ensembl_id, family, location FROM preclin.protein_class"
# gnomAD v4.1 LOEUF of each gene: how far it tolerates damaging (loss-of-function) variants in people
CONSTRAINT_SQL = """SELECT t.ensembl_id, min(g.loeuf) AS loeuf FROM public.gene_constraint g
                    JOIN public.targets t ON t.id = g.target_id
                    WHERE t.ensembl_id IS NOT NULL AND g.loeuf IS NOT NULL GROUP BY 1"""
PROGRAM_SQL = "SELECT program_id, mondo_id FROM preclin.dev_program"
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
# LOEUF bands, most to least constrained: (upper bound, key, label); 0.6 is gnomAD's threshold for intolerance
CONSTRAINT_BANDS = [(0.35, "strong", "Strongly constrained\n(LOEUF < 0.35)"), (0.6, "constrained", "Constrained (0.35-0.6)"),
                    (1.0, "weak", "Weakly constrained (0.6-1)"), (float("inf"), "tolerant", "Tolerant (1 or more)")]
CONSTRAINTS = {k: lab for _, k, lab in CONSTRAINT_BANDS}
# The attributes of a target shown down panels a and b: (heading, column, levels)
AXES = [("Protein family", "family", FAMILIES), ("Location", "location", LOCATIONS),
        ("Mutation tolerance", "constraint", CONSTRAINTS)]
# What became of a program that entered Phase 2, in the order and colours of panel b; a stop's cause as Fig. 1 shows it
FATES = {"approved": ("Approved", journal.GREEN),
         "not_causal": ("Stopped: target did not cause the disease", journal.VERMILION),
         "efficacy": ("Stopped: other efficacy", journal.EFFICACY_PARTS["trial_design"]),
         "safety": ("Stopped: safety", journal.PURPLE),
         "business": ("Stopped: sponsor decision", journal.BLUE),
         "operational": ("Stopped: operational, unknown", journal.SKY),
         "running": ("Still running or unresolved", journal.LIGHT)}
SHOWN_FATE = {"efficacy": "efficacy", "safety": "safety", "sponsor_decision": "business",
              "positive_not_advanced": "business", "operational": "operational", "unknown": "operational"}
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


def band(loeuf: float) -> str:
    return "unknown" if pd.isna(loeuf) else next(k for top, k, _ in CONSTRAINT_BANDS if loeuf < top)


def genes() -> pd.DataFrame:
    """Every protein-coding gene with its family, location, LOEUF and its band (unknown without one), whether it
    causes a Mendelian disease with its gene found, and whether it is a primary target of a drug program."""
    g = frame.query(CLASS_SQL).merge(frame.query(CONSTRAINT_SQL), on="ensembl_id", how="left")
    causal = set(frame.query(PAIRS_SQL, (list(CLASSES),)).symbol)
    targets = frame.query(TARGETS_SQL)
    targets = targets[targets.moiety_id.isin(frame.query(PROGRAM_MOIETIES_SQL).moiety_id)]
    return g.assign(constraint=g.loeuf.map(band), mendelian=g.symbol.isin(causal),
                    target=g.ensembl_id.isin(targets.ensembl_id))


def programs(g: pd.DataFrame) -> pd.DataFrame:
    """Every program of a disease that entered Phase 2 in the Section 1 window (report.section1 phase_cohort_rows) with
    what became of it (FATES): approved for the disease; else stopped in Phase 3, or in Phase 2, with the cause Fig. 1
    shows (report.stop_causes; an engaged-without-benefit efficacy stop whose target turned out not to cause the
    disease is not_causal, report.engaged_modes); else still running or unresolved. Each carries the family, location
    and constraint band of its drug's primary targets: the one they share, multiple when they differ, none when the
    drug has no human protein target."""
    r = pd.read_csv(COHORT)
    r = r.merge(frame.query(PROGRAM_SQL), on="program_id")
    p2 = r[r.phase.eq(2) & r.mondo_id.notna()]
    st = pd.read_csv(STOPS)
    st = st[st.shown.notna()]
    mode = engaged_modes().set_index("key")["mode"]
    not_causal = st.shown.eq("efficacy") & st.subcause.eq("engaged_no_benefit") & st.key.map(mode).eq("not_causal")
    cause = pd.Series([("not_causal" if nc else SHOWN_FATE[c]) for c, nc in zip(st.shown, not_causal)],
                      index=st.key)
    k2 = keys(p2.assign(phase=2))
    k3 = keys(p2.assign(phase=3))
    fate = []
    for approved, event2, key2, key3 in zip(p2.approval_date.notna(), p2.event, k2, k3):
        if approved:
            fate.append("approved")
        elif key3 in cause.index:
            fate.append(cause[key3])
        elif event2 == "suspended" and key2 in cause.index:
            fate.append(cause[key2])
        else:
            fate.append("running")
    p2 = p2.assign(fate=fate)
    of = frame.query(TARGETS_SQL).merge(g[["ensembl_id", "family", "location", "constraint"]], on="ensembl_id")
    one = lambda s: s.iat[0] if s.nunique() == 1 else "multiple"
    by = of.groupby("moiety_id").agg(family=("family", one), location=("location", one),
                                     constraint=("constraint", one))
    for col in ("family", "location", "constraint"):
        p2[col] = p2.moiety_id.map(by[col]).fillna("none")
    return p2[["program_id", "moiety_id", "mondo_id", "entry", "fate", "family", "location", "constraint"]]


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


def rows() -> list[tuple[float, str | None, str | None, str]]:
    """(y, column, level, label) down the shared rows of panels a and b: every program first (column None, level
    "all"), then each of AXES under its heading (level None)."""
    out, y = [(0.0, None, "all", "All programs")], -1.4
    for heading, col, names in AXES:
        out.append((y, col, None, heading))
        y -= 1
        for k, lab in names.items():
            out.append((y, col, k, lab))
            y -= 1
        y -= 0.4
    return out


def label_rows(ax, layout) -> None:
    ax.set_yticks([y for y, _, _, _ in layout], [lab for _, _, _, lab in layout])
    for t, (_, _, k, _) in zip(ax.get_yticklabels(), layout):
        if k in (None, "all"):
            t.set_fontweight("bold")
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)


@styled
def figure(g: pd.DataFrame, s: pd.DataFrame, d: pd.DataFrame, case: pd.DataFrame) -> None:
    fig = plt.figure(figsize=(journal.DOUBLE, 200 * journal.MM))
    a = fig.add_axes((0.2, 0.4, 0.3, 0.58))
    b = fig.add_axes((0.54, 0.4, 0.38, 0.58), sharey=a)
    c = fig.add_axes((0.2, 0.05, 0.33, 0.19))
    e = fig.add_axes((0.66, 0.05, 0.32, 0.19))
    for x, y, letter in ((0.005, 0.995, "a"), (0.52, 0.995, "b"), (0.005, 0.27, "c"), (0.58, 0.27, "d")):
        fig.text(x, y, letter, fontsize=journal.PANEL, fontweight="bold", va="top")
    layout = rows()
    values = []

    # (a) share of Mendelian disease genes vs share of trial targets
    groups = [("mendelian", "Genes of Mendelian diseases", journal.BLUE),
              ("target", "Drug-program targets", journal.VERMILION)]
    n = {k: int(g[k].sum()) for k, _, _ in groups}
    first = True
    for y, col, k, _ in layout:
        if col is None or k is None:
            continue
        # a share among the genes with a level on this axis (a gene without a LOEUF has no band)
        share = {gk: (x[col] == k).mean() * 100 for gk, x in
                 ((gk, g[g[gk] & g[col].ne("unknown")]) for gk, _, _ in groups)}
        a.plot([share["mendelian"], share["target"]], [y, y], color=journal.NEUTRAL, linewidth=1.0, zorder=1)
        for gk, glab, colour in groups:
            a.scatter(share[gk], y, s=14, color=colour, zorder=2, linewidth=0,
                      label=f"{glab} ({n[gk]:,})" if first else None)
            values.append({"panel": "a", "axis": col, "level": k, "group": gk, "share": share[gk] / 100,
                           "genes": int((g[g[gk]][col] == k).sum()), "of": n[gk]})
        first = False
    a.set_xlim(0, None)
    a.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    a.set_xlabel("Share of the genes")
    a.legend(loc="upper right", fontsize=journal.FLOOR, handletextpad=0.2, borderaxespad=0)
    a.set_xlim(0, 80)
    label_rows(a, layout)

    # (b) what became of every program that entered Phase 2, by the kind of its target
    for y, col, k, _ in layout:
        if k is None:
            continue
        x = s if col is None else s[s[col].eq(k)]
        left = 0.0
        for f, (flab, colour) in FATES.items():
            w = x.fate.eq(f).mean() * 100
            b.barh(y, w, left=left, height=0.7, color=colour, linewidth=0, label=flab if col is None else None)
            if w >= 7 and f in ("approved", "not_causal"):
                b.text(left + w / 2, y, f"{w:.0f}", ha="center", va="center", fontsize=journal.FLOOR,
                       color="white")
            values.append({"panel": "b", "axis": col or "all", "level": k, "group": f, "programs": len(x),
                           "n": int(x.fate.eq(f).sum()), "share": w / 100})
            left += w
        b.text(101, y, f"{len(x):,}", va="center", fontsize=journal.FLOOR)
    b.set_xlim(0, 100)
    b.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    b.set_xlabel("Programs that entered Phase 2 in 2008-2019 (programs at right)")
    b.legend(loc="upper left", bbox_to_anchor=(-0.02, -0.06), ncols=2, columnspacing=0.8, fontsize=journal.FLOOR, handlelength=1.0)
    b.tick_params(axis="y", labelleft=False, length=0)
    b.spines["left"].set_visible(False)
    a.set_ylim(layout[-1][0] - 0.6, layout[0][0] + 0.6)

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
    s = programs(g)
    d = diseases(landscape())
    g.to_csv(os.path.join(OUT, "genes.csv"), index=False)
    s.to_csv(os.path.join(OUT, "programs.csv"), index=False)
    d.to_csv(os.path.join(OUT, "diseases.csv"), index=False)
    n = {"genes": len(g), "mendelian_genes": int(g.mendelian.sum()), "target_genes": int(g.target.sum()),
         "programs": len(s), "fate": s.fate.value_counts().to_dict(),
         "fate_by": {col: pd.crosstab(s[col], s.fate, normalize="index").round(4).to_dict(orient="index")
                     for _, col, _ in AXES},
         "programs_by": {col: s[col].value_counts().to_dict() for _, col, _ in AXES},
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
