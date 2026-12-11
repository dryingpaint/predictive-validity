"""From gene discovery to drug: who found the genes of the inherited diseases, and how far drug development has got
with each disease.

    python -m report.gene_discovery     # after pipeline.gene_discovery verify

Unit: a disease of class monogenic or mendelian_heterogeneous with a traced gene (preclin.gene_discovery, pairs traced
themselves, not inherited). A disease with several genes takes the kind of institution and country of its earliest
traced report (its discovery). Its drug development, counting programs on the disease or any MONDO subtype of it:
tried (a drug program, any sponsor: preclin.dev_program), industry (a program with a trial whose lead sponsor
ClinicalTrials.gov classes as industry) and approved (an FDA approval of a program on it:
preclin.dev_program_approval).

Writes report/output/gene_discovery/: figure (PNG, SVG, PDF and values), diseases.csv (one row per disease), funnel.csv (diseases at each stage, by kind of
discovering institution), institutions.csv (the institutions with the most discoveries), countries.csv and
numbers.json.
"""
from __future__ import annotations

import json
import os
import textwrap

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from report import style as journal
from report import frame
from report.figures import styled

OUT = os.path.join(frame.REPO, "report", "output", "gene_discovery")
DISCOVERY_SQL = """SELECT g.mondo_id, t.label AS disease, g.symbol, g.pmid, g.year, g.institution, g.institution_name,
                          g.country, g.institution_type, g.confidence, g.pmid_check, g.gene_named
                   FROM preclin.gene_discovery g
                   JOIN preclin.ontology_term t ON t.ontology = 'MONDO' AND t.term_id = g.mondo_id
                   WHERE g.inherited_from IS NULL"""
SUBTYPES_SQL = """SELECT ancestor_id AS mondo_id, term_id FROM preclin.ontology_ancestor
                  WHERE ontology = 'MONDO' AND ancestor_id = ANY(%s)
                  UNION SELECT unnest(%s::text[]), unnest(%s::text[])"""
PROGRAMS_SQL = """SELECT p.program_id, p.mondo_id,
                         bool_or(s.lead_sponsor_class = 'INDUSTRY') AS industry,
                         bool_or(a.approved = 'yes') AS approved
                  FROM preclin.dev_program p
                  LEFT JOIN preclin.dev_program_trial dt USING (program_id)
                  LEFT JOIN preclin.ctgov_study s USING (nct_id)
                  LEFT JOIN preclin.dev_program_approval a USING (program_id)
                  WHERE p.mondo_id = ANY(%s) GROUP BY 1, 2"""
STAGES = ["diseases", "tried", "industry", "approved"]
CLASS_SQL = """SELECT mondo_id, class FROM preclin.disease_class WHERE class NOT IN ('grouping', 'unclassified')"""
MENDELIAN = ("monogenic", "mendelian_heterogeneous", "mendelian_gene_unknown")
GENE_FOUND = ("monogenic", "mendelian_heterogeneous")


def diseases() -> pd.DataFrame:
    """One row per disease: its earliest traced discovery and how far drugs have got with it or its subtypes."""
    g = frame.query(DISCOVERY_SQL)
    first = g.sort_values(["year", "symbol"]).drop_duplicates("mondo_id")
    ids = list(first.mondo_id)
    sub = frame.query(SUBTYPES_SQL, (ids, ids, ids))
    progs = frame.query(PROGRAMS_SQL, (list(sub.term_id.unique()),))
    reach = sub.merge(progs, left_on="term_id", right_on="mondo_id", suffixes=("", "_program"))
    by = reach.groupby("mondo_id").agg(programs=("program_id", "nunique"), industry=("industry", "any"),
                                       approved=("approved", "any"))
    d = first.set_index("mondo_id").join(by)
    d["programs"] = d.programs.fillna(0).astype(int)
    d["tried"] = d.programs.gt(0)
    d["industry"] = d.industry.fillna(False).astype(bool)
    d["approved"] = d.approved.fillna(False).astype(bool)
    d["genes"] = g.groupby("mondo_id").symbol.nunique()
    return d.reset_index()


def funnel(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for kind, x in [("all", d), *d.groupby("institution_type")]:
        rows.append({"institution_type": kind, "diseases": len(x), "tried": int(x.tried.sum()),
                     "industry": int(x.industry.sum()), "approved": int(x.approved.sum())})
    return pd.DataFrame(rows)

TYPE_NAMES = {"university": "University", "government_institute": "Government institute", "hospital": "Hospital",
              "nonprofit_institute": "Nonprofit institute", "company": "Company", "consortium": "Consortium"}
TYPE_COLORS = {"university": journal.BLUE, "government_institute": journal.VERMILION, "hospital": journal.ORANGE,
               "nonprofit_institute": journal.GREEN, "company": journal.PURPLE, "consortium": journal.NEUTRAL}
TOP = 15  # institutions shown in panel b


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return c - h, c + h


@styled
def figure(g: pd.DataFrame, f: pd.DataFrame, inst: pd.DataFrame) -> None:
    """(a) discoveries by kind of institution; (b) the TOP institutions by discoveries; (c) the share of diseases at
    each stage of drug development, by the kind of institution that found their gene, with Wilson 95% intervals."""
    fig = plt.figure(figsize=(journal.DOUBLE, 215 * journal.MM))
    a = fig.add_axes((0.36, 0.83, 0.5, 0.15))
    b = fig.add_axes((0.36, 0.43, 0.5, 0.34))
    c = fig.add_axes((0.36, 0.05, 0.5, 0.31))
    for y, lab in ((0.995, "a"), (0.79, "b"), (0.385, "c")):
        fig.text(0.005, y, lab, fontsize=journal.PANEL, fontweight="bold", va="top")
    counts = g.institution_type.value_counts()
    order = [t for t in TYPE_NAMES if t in counts.index]
    for i, t in enumerate(order):
        a.barh(-i, counts[t], color=TYPE_COLORS[t], height=0.65, linewidth=0)
        a.text(counts[t] + 80, -i, f"{counts[t]:,} ({counts[t] / len(g):.0%})", va="center", fontsize=journal.FLOOR)
    a.set_yticks([-i for i in range(len(order))], [TYPE_NAMES[t] for t in order])
    a.set_xlim(0, counts.max() * 1.45)
    a.set_xlabel(f"Genes first reported ({len(g):,} gene-disease discoveries)")
    top = inst.sort_values("discoveries", ascending=False).head(TOP)
    for i, r in enumerate(top.itertuples()):
        b.barh(-i, r.discoveries, color=TYPE_COLORS.get(r.institution_type, journal.NEUTRAL), height=0.65,
               linewidth=0)
        b.text(r.discoveries + 2, -i, str(r.discoveries), va="center", fontsize=journal.FLOOR)
    b.set_yticks([-i for i in range(len(top))],
                 [textwrap.shorten(f"{n} ({c})", 70, placeholder="…") for n, c in zip(top.institution_name, top.country)],
                 fontsize=journal.FLOOR)
    b.set_xlim(0, top.discoveries.max() * 1.25)
    b.set_xlabel("Genes first reported")
    stages = [("tried", "Any drug program"), ("industry", "Industry-sponsored program"), ("approved", "FDA-approved drug")]
    rows = [("all", "All diseases")] + [(t, TYPE_NAMES[t]) for t in order if t in set(f.institution_type)]
    ff = f.set_index("institution_type")
    h = 0.8 / len(stages)
    for i, (t, name) in enumerate(rows):
        n = int(ff.loc[t, "diseases"])
        for j, (st, slab) in enumerate(stages):
            k = int(ff.loc[t, st])
            y = -i + 0.4 - h * (j + 0.5)
            lo, hi = wilson(k, n)
            c.barh(y, k / n * 100, height=h * 0.9, color=[journal.SKY, journal.BLUE, journal.INK][j], linewidth=0,
                   label=slab if i == 0 else None)
            c.plot([lo * 100, hi * 100], [y, y], color=journal.INK, linewidth=0.5)
    c.set_yticks([-i for i in range(len(rows))],
                 [f"{name} (n = {int(ff.loc[t, 'diseases']):,})" for t, name in rows])
    c.get_yticklabels()[0].set_fontweight("bold")
    c.set_xlim(0, 25)
    c.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    c.set_xlabel("Share of diseases whose gene it found")
    c.legend(loc="upper right", fontsize=journal.FLOOR, handlelength=1.0)
    for ax in (a, b, c):
        ax.tick_params(axis="y", length=0)
        ax.spines["left"].set_visible(False)
    journal.save(fig, os.path.join(OUT, "figure"), pd.concat([f.assign(panel="c"), top.assign(panel="b")]))


def ribbon(ax, x0: float, y0: tuple[float, float], x1: float, y1: tuple[float, float], color: str) -> None:
    """A band from the span y0 at x0 to the span y1 at x1, eased by a cubic curve."""
    t = np.linspace(0, 1, 60)
    e = 3 * t ** 2 - 2 * t ** 3
    x = x0 + (x1 - x0) * t
    ax.fill_between(x, y0[0] + (y1[0] - y0[0]) * e, y0[1] + (y1[1] - y0[1]) * e, color=color, alpha=0.55,
                    linewidth=0)


def flows(ax, d: pd.DataFrame, columns: list[tuple[str, list[tuple[object, str]]]], scale: float) -> None:
    """A Sankey diagram of the diseases in d: the first column is the kind of institution that found the gene, each
    later column a stage (column, [(value, label)]), and bands carry the institution's colour throughout."""
    kinds = [t for t in TYPE_NAMES if t in set(d.institution_type)]
    cols = [("institution_type", [(t, TYPE_NAMES[t]) for t in kinds])] + columns
    gap, w = 0.025, 0.012
    spans = []  # per column: {node value: [top, bottom]}
    for c, (col, nodes) in enumerate(cols):
        y, span = 1.0, {}
        for v, _ in nodes:
            h = (d[col] == v).sum() / scale
            span[v] = [y, y - h]
            y -= h + gap
        spans.append(span)
    xs = np.linspace(0, 1, len(cols))
    for c in range(len(cols) - 1):
        (a, an), (b, bn) = cols[c], cols[c + 1]
        out = {v: spans[c][v][0] for v, _ in an}
        inn = {v: spans[c + 1][v][0] for v, _ in bn}
        pairs = d.groupby([a, b, "institution_type"]).size()
        for (u, v, t), n in sorted(pairs.items(), key=lambda kv: ([x for x, _ in an].index(kv[0][0]),
                                                                    [x for x, _ in bn].index(kv[0][1]),
                                                                    kinds.index(kv[0][2]))):
            h = n / scale
            ribbon(ax, xs[c] + w, (out[u], out[u] - h), xs[c + 1], (inn[v], inn[v] - h), TYPE_COLORS[t])
            out[u] -= h
            inn[v] -= h
    for c, (col, nodes) in enumerate(cols):
        for v, lab in nodes:
            top, bot = spans[c][v]
            ax.add_patch(plt.Rectangle((xs[c], bot), w, top - bot, color=journal.INK, linewidth=0))
            n = int((d[col] == v).sum())
            last = c == len(cols) - 1
            ax.text(xs[c] + (w + 0.01 if c else -0.01), (top + bot) / 2, f"{lab}  {n:,}",
                    ha="right" if c == 0 else "left", va="center", fontsize=journal.FLOOR,
                    bbox=None if (c == 0 or last) else {"facecolor": "white", "edgecolor": "none", "pad": 0.5})
    ax.set_xlim(-0.02, 1.0 + w)
    ax.set_ylim(min(s[1] for sp in spans for s in sp.values()) - gap, 1.0 + gap)
    ax.axis("off")


@styled
def sankey(d: pd.DataFrame) -> None:
    """(a) every disease, from the kind of institution that found its gene to whether any drug program has tried it;
    (b) the diseases with a drug program, at their own scale: industry sponsorship, then FDA approval."""
    d = d.assign(program=np.where(d.tried, "yes", "no"),
                 sponsor=np.where(d.industry, "industry", "other"),
                 fda=np.where(d.approved, "yes", "no"))
    fig = plt.figure(figsize=(journal.DOUBLE, 170 * journal.MM))
    a = fig.add_axes((0.2, 0.55, 0.55, 0.40))
    b = fig.add_axes((0.2, 0.03, 0.55, 0.40))
    fig.text(0.005, 0.995, "a", fontsize=journal.PANEL, fontweight="bold", va="top")
    fig.text(0.005, 0.475, "b", fontsize=journal.PANEL, fontweight="bold", va="top")
    flows(a, d, [("program", [("yes", "Drug program"), ("no", "No drug program")])], len(d) * 1.15)
    tried = d[d.tried]
    flows(b, tried, [("sponsor", [("industry", "Industry-sponsored"), ("other", "Other sponsors only")]),
                     ("fda", [("yes", "FDA-approved drug"), ("no", "No approval")])], len(tried) * 1.15)
    a.set_title("Diseases by who found the gene, and whether a drug program has tried them", fontsize=journal.BASE,
                loc="left")
    b.set_title("The diseases with a drug program", fontsize=journal.BASE, loc="left")
    journal.save(fig, os.path.join(OUT, "sankey"),
                 d.groupby(["institution_type", "program", "sponsor", "fda"]).size().rename("diseases").reset_index())


def landscape() -> pd.DataFrame:
    """Every MONDO disease but grouping terms: its class, and whether a drug program, and an FDA approval, reaches it
    or any of its subtypes."""
    c = frame.query(CLASS_SQL)
    ids = list(c.mondo_id)
    sub = frame.query(SUBTYPES_SQL, (ids, ids, ids))
    progs = frame.query(PROGRAMS_SQL, (list(sub.term_id.unique()),))
    reach = sub.merge(progs, left_on="term_id", right_on="mondo_id", suffixes=("", "_program")).groupby(
        "mondo_id").approved.any()
    return c.assign(tried=c.mondo_id.isin(reach.index),
                    approved=c.mondo_id.map(reach).fillna(False).astype(bool))


@styled
def attrition(c: pd.DataFrame) -> None:
    """(a) all diseases, then the Mendelian ones, those with their gene found, those a drug program has tried and
    those with an FDA-approved drug, on a log scale with each stage's share of all diseases and of the one above; (b) the share of diseases
    with a drug program and with an approved drug: Mendelian with the gene found, Mendelian with no gene found, and
    every other disease, with Wilson 95% intervals."""
    mend, gene = c["class"].isin(MENDELIAN), c["class"].isin(GENE_FOUND)
    steps = [("All diseases", len(c)), ("Mendelian", int(mend.sum())), ("Gene found", int(gene.sum())),
             ("Drug program", int((gene & c.tried).sum())), ("FDA-approved drug", int((gene & c.approved).sum()))]
    fig = plt.figure(figsize=(journal.DOUBLE, 75 * journal.MM))
    a = fig.add_axes((0.14, 0.2, 0.36, 0.72))
    b = fig.add_axes((0.72, 0.2, 0.26, 0.72))
    fig.text(0.005, 0.99, "a", fontsize=journal.PANEL, fontweight="bold", va="top")
    fig.text(0.56, 0.99, "b", fontsize=journal.PANEL, fontweight="bold", va="top")
    for i, (lab, n) in enumerate(steps):
        a.barh(-i, n, color=journal.BLUE if i < 3 else journal.INK, height=0.65, linewidth=0)
        share = f" ({n / steps[0][1]:.1%} of all, {n / steps[i - 1][1]:.0%} of above)" if i > 1 else \
            f" ({n / steps[0][1]:.0%} of all)" if i else ""
        a.text(n * 1.15, -i, f"{n:,}{share}", va="center", fontsize=journal.FLOOR)
    a.set_xscale("log")
    a.set_xlim(50, 3e6)
    a.set_xticks([100, 1000, 10000, 100000], ["100", "1,000", "10,000", "100,000"])
    a.xaxis.set_minor_locator(plt.NullLocator())
    a.set_yticks([-i for i in range(len(steps))], [s[0] for s in steps])
    a.set_xlabel("Diseases (log scale)")
    groups = [("Mendelian,\ngene found", gene), ("Mendelian,\nno gene found", c["class"].eq("mendelian_gene_unknown")),
              ("Not Mendelian", ~mend)]
    rows = []
    for i, (lab, m) in enumerate(groups):
        x = c[m]
        for j, (col, slab, colour) in enumerate([("tried", "Drug program", journal.SKY),
                                                 ("approved", "FDA-approved drug", journal.INK)]):
            k, n = int(x[col].sum()), len(x)
            lo, hi = wilson(k, n)
            y = -i + 0.2 - 0.4 * j
            b.barh(y, k / n * 100, height=0.36, color=colour, linewidth=0, label=slab if i == 0 else None)
            b.plot([lo * 100, hi * 100], [y, y], color=journal.INK, linewidth=0.5)
            b.text(hi * 100 + 0.8, y, f"{k / n:.1%}", va="center", fontsize=journal.FLOOR)
            rows.append({"group": lab.replace("\n", " "), "stage": col, "diseases": n, "reached": k})
    b.set_yticks([-i for i in range(len(groups))], [f"{g[0]}\n(n = {int(g[1].sum()):,})" for g in groups])
    b.set_xlim(0, 32)
    b.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    b.set_xlabel("Share of diseases")
    b.legend(loc="upper right", fontsize=journal.FLOOR, handlelength=1.0)
    for ax in (a, b):
        ax.tick_params(axis="y", length=0)
        ax.spines["left"].set_visible(False)
    journal.save(fig, os.path.join(OUT, "attrition"),
                 pd.concat([pd.DataFrame(steps, columns=["stage", "diseases"]).assign(panel="a"),
                            pd.DataFrame(rows).assign(panel="b")]))


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    g = frame.query(DISCOVERY_SQL)
    d = diseases()
    d.to_csv(os.path.join(OUT, "diseases.csv"), index=False)
    f = funnel(d)
    f.to_csv(os.path.join(OUT, "funnel.csv"), index=False)
    inst = g.groupby(["institution_name", "country"]).agg(
        discoveries=("symbol", "size"), institution_type=("institution_type", lambda t: t.mode().iat[0])).reset_index()
    inst.sort_values("discoveries", ascending=False).to_csv(os.path.join(OUT, "institutions.csv"), index=False)
    g.country.value_counts().rename("discoveries").rename_axis("country").reset_index().to_csv(
        os.path.join(OUT, "countries.csv"), index=False)
    n = {"pairs": len(g), "genes": int(g.symbol.nunique()), "diseases": len(d),
         "institution_type": g.institution_type.value_counts().to_dict(),
         "pmid_check": g.pmid_check.value_counts().to_dict(),
         "gene_named": g.gene_named.value_counts(dropna=False).rename(str).to_dict(),
         "confidence": g.confidence.value_counts().to_dict(),
         "decade": {int(k): int(v) for k, v in (g.year // 10 * 10).value_counts().sort_index().items()},
         "funnel": f.set_index("institution_type").to_dict(orient="index")}
    with open(os.path.join(OUT, "numbers.json"), "w") as fh:
        json.dump(n, fh, indent=1)
    figure(g, f, inst)
    sankey(d)
    attrition(landscape())
    print(f.to_string(index=False))


if __name__ == "__main__":
    main()
