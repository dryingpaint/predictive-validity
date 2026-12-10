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
DISCOVERY_SQL = """SELECT mondo_id, symbol, pmid, year, institution, institution_name, country, institution_type,
                          confidence,
                          pmid_check, gene_named
                   FROM preclin.gene_discovery WHERE inherited_from IS NULL"""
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
    print(f.to_string(index=False))


if __name__ == "__main__":
    main()
