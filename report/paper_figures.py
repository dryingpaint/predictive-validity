"""The paper's six main figures, each drawn at Nature's final size from the report outputs.

    python -m report.paper_figures

Reads report/output/<step>/ (no database access) and writes fig1 to fig6 as PNG, SVG, PDF and the plotted values as
CSV to report/output/figures/paper/. Each panel sits in its own subfigure, lettered at the subfigure's top left.
"""
from __future__ import annotations

import json
import os
import textwrap

import matplotlib
matplotlib.use("Agg")
import matplotlib.patches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from statsmodels.stats.proportion import proportion_confint

from report import figures
from report import style as journal
from report.figures import OUT, styled

PAPER = os.path.join(figures.FIG, "paper")


def letter(sub, text: str) -> None:
    sub.text(0, 1, text, fontsize=journal.PANEL, fontweight="bold", ha="left", va="top", color=journal.INK)


def panels(fig, layout: list[list[str]], **kw) -> dict:
    """Subfigures laid out as `layout` (rows of panel letters, a letter repeated across columns to span them),
    each lettered, keyed by letter."""
    rows, cols = len(layout), len(layout[0])
    grid = fig.add_gridspec(rows, cols, **kw)
    out = {}
    for name in dict.fromkeys(x for row in layout for x in row):
        cells = [(i, j) for i, row in enumerate(layout) for j, x in enumerate(row) if x == name]
        r0, r1 = min(i for i, _ in cells), max(i for i, _ in cells) + 1
        c0, c1 = min(j for _, j in cells), max(j for _, j in cells) + 1
        sub = fig.add_subfigure(grid[r0:r1, c0:c1])
        letter(sub, name)
        out[name] = sub
    return out


def new(height_mm: float):
    return plt.figure(figsize=(journal.DOUBLE, height_mm * journal.MM), layout="constrained")


def bare_y(ax) -> None:
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)


def save(fig, n: int, parts: dict[str, pd.DataFrame]) -> None:
    journal.save(fig, os.path.join(PAPER, f"fig{n}"),
                 pd.concat([v.assign(panel=k) for k, v in parts.items()], ignore_index=True))


# Fig. 1 ------------------------------------------------------------------------------------------------------------

PHASES = [("ph1", "Phase 1 to Phase 2"), ("ph2", "Phase 2 to Phase 3"), ("ph3", "Phase 3 to approval")]


def phase_panel(ax) -> pd.DataFrame:
    """The share of all programs that advance from each phase and the likelihood of approval from Phase 1, with the
    cluster-bootstrap 95% intervals of report.section1 (loa_overall.csv, all programs)."""
    r = pd.read_csv(os.path.join(OUT, "section1", "loa_overall.csv")).set_index("label").loc["all programs"]
    rows = [(label, r[f"{k}_rate"], r[f"{k}_lo"], r[f"{k}_hi"], journal.NEUTRAL) for k, label in PHASES]
    rows.append(("Phase 1 to approval", r.loa, r.loa_lo, r.loa_hi, journal.BLUE))
    for i, (label, v, lo, hi, color) in enumerate(rows):
        y = -i - (0.4 if i == len(rows) - 1 else 0)
        ax.barh(y, v * 100, height=0.6, color=color, linewidth=0)
        ax.plot([lo * 100, hi * 100], [y, y], color=journal.INK, linewidth=0.75)
        ax.text(hi * 100 + 1.5, y, f"{v:.1%}", va="center", fontsize=journal.FLOOR)
    ax.set_yticks([-i - (0.4 if i == len(rows) - 1 else 0) for i in range(len(rows))], [x[0] for x in rows])
    ax.set_xlim(0, 75)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel("Programs advancing from each phase")
    bare_y(ax)
    return pd.DataFrame([{"row": label, "share": v, "lo": lo, "hi": hi} for label, v, lo, hi, _ in rows])


def scientific_causes_panel(ax) -> pd.DataFrame:
    """The scientific causes of Phase 2-3 stops as shares of all stops (report.stop_causes drilldown), with Wilson
    95% intervals: a not-causal target, a causal target that failed for another reason, a drug that never engaged its
    target, safety, and the efficacy stops whose engagement or causality was not resolved."""
    n = json.load(open(os.path.join(OUT, "stop_causes", "numbers.json")))["drilldown"]
    stops, eff, eng = n["stops"], n["shown"]["efficacy"]["n"], n["engaged_groups"]
    known = eng["not_causal"]["n"] + eng["causal"]["n"] + n["efficacy"]["not_engaged"]["n"]
    rows = [("Engaged a target not causal for the disease", eng["not_causal"]["n"], journal.BLUE),
            ("Never engaged its target", n["efficacy"]["not_engaged"]["n"], figures.DRILL_GREYS[0]),
            ("Stopped for safety", n["shown"]["safety"]["n"], figures.DRILL_GREYS[0]),
            ("Causal target, failed for another reason", eng["causal"]["n"], figures.DRILL_GREYS[0]),
            ("Efficacy stop, engagement or cause unresolved", eff - known, journal.NEUTRAL)]
    values = []
    for i, (label, k, color) in enumerate(rows):
        lo, hi = proportion_confint(k, stops, method="wilson")
        y = -i - (0.4 if i == len(rows) - 1 else 0)
        ax.barh(y, k / stops * 100, height=0.6, color=color, linewidth=0)
        ax.plot([lo * 100, hi * 100], [y, y], color=journal.INK, linewidth=0.75)
        ax.text(hi * 100 + 0.8, y, f"{k / stops:.1%} ({k:,})", va="center", fontsize=journal.FLOOR)
        values.append({"row": label, "stops": k, "of": stops, "share": k / stops, "lo": lo, "hi": hi})
    ax.set_yticks([-i - (0.4 if i == len(rows) - 1 else 0) for i in range(len(rows))], [r[0] for r in rows])
    ax.set_xlim(0, 38)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel(f"Share of all Phase 2 and 3 stops ({stops:,})")
    bare_y(ax)
    return pd.DataFrame(values)


@styled
def fig1():
    """Why programs fail: (a) advancing through each phase, (b) the scientific causes of stops as shares of all stops,
    (c) the stop drill-down (figures.drill_panel)."""
    fig = new(150)
    p = panels(fig, [["a", "b"], ["c", "c"]], height_ratios=[0.62, 1], width_ratios=[0.8, 1])
    parts = {"a": phase_panel(p["a"].subplots()), "b": scientific_causes_panel(p["b"].subplots()),
             "c": figures.drill_panel(p["c"].subplots())}
    save(fig, 1, parts)


# Fig. 2 ------------------------------------------------------------------------------------------------------------

def six_year_panel(ax) -> pd.DataFrame:
    """For each origin with at least figures.TREND_MIN_TARGETS targets new to a disease in 2008-2019, the share that
    led to an approved drug for it within the trend's years, with the Wilson 95% interval and the counts
    (report.target_origin origin_trend.csv, period all)."""
    t = pd.read_csv(os.path.join(OUT, "target_origin", "origin_trend.csv"))
    years = json.load(open(os.path.join(OUT, "target_origin", "numbers.json")))["trend"]["years"]
    pts = t[t.period.eq("all") & t.targets.ge(figures.TREND_MIN_TARGETS)].sort_values("approved_share")
    for i, r in enumerate(pts.itertuples()):
        color = figures.origin_okabe(r.origin)
        ax.barh(i, r.approved_share * 100, height=0.6, color=color, linewidth=0)
        ax.plot([r.lo * 100, r.hi * 100], [i, i], color=journal.INK if color != journal.BLACK else journal.NEUTRAL,
                linewidth=0.75)
        ax.text(r.hi * 100 + 0.6, i, f"{int(r.approved)} of {int(r.targets)}", va="center", fontsize=journal.FLOOR)
    ax.set_yticks(range(len(pts)), [figures.SHORT_NAMES.get(o, o) for o in pts.origin])
    ax.set_xlim(0, pts.hi.max() * 100 * 1.3)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel(f"Targets new to a disease with an approved drug for it within {years} years")
    bare_y(ax)
    return pts[["origin", "targets", "approved", "approved_share", "lo", "hi"]]


def entries_by_year_panel(sub) -> pd.DataFrame:
    """Per year of first entry, the targets new to a disease that entered Phase 2 or 3, stacked by the heading their
    origin sits under in origin_share_panel (figures.origin_blocks; the genetics heading at the base), with human
    genetics' share of the year's targets at the ends; beneath, on its own axis, the year's targets that led to an
    approved drug for the disease within the trend's years (report.target_origin origin_trend_by_year.csv)."""
    t = pd.read_csv(os.path.join(OUT, "target_origin", "origin_trend_by_year.csv"))
    years = json.load(open(os.path.join(OUT, "target_origin", "numbers.json")))["trend"]["years"]
    blocks = figures.origin_blocks()
    heading = {key: title for title, members in blocks for _, key, _ in members}
    heading["human_genetics"] = "Human genetics"
    rest = "Tumour genetics or curated pathway"
    heading.update({key: rest for _, key, _ in blocks[0][1] if key != "human_genetics"})
    t["heading"] = t.origin.map(heading).fillna("Not evidence about the target")
    colors = {title: figures.origin_okabe(members[0][1]) for title, members in blocks}
    colors.update({"Human genetics": journal.BLACK, rest: figures.DRILL_GREYS[1]})
    order = [x for x in ["Human genetics", rest, *(title for title, _ in blocks[1:])] if x in set(t.heading)]
    by = t.pivot_table(index="year", columns="heading", values="targets", aggfunc="sum").reindex(columns=order)
    approved = t.groupby("year").approved.sum()
    top, bottom = sub.subplots(2, 1, sharex=True, height_ratios=[2.3, 1])
    base = np.zeros(len(by))
    for title in order:
        top.bar(by.index, by[title], bottom=base, width=0.72, color=colors[title], linewidth=0, label=title)
        base += by[title].to_numpy()
    genetics = t[t.origin.eq("human_genetics")].set_index("year").targets.reindex(by.index)
    for year in (by.index[0], by.index[-1]):
        top.text(year, base[list(by.index).index(year)] + 4, f"{genetics[year] / base[list(by.index).index(year)]:.0%}",
                 ha="center", va="bottom", fontsize=journal.FLOOR)
    top.set_ylabel("New targets")
    top.set_ylim(0, base.max() * 1.6)
    top.legend(loc="upper left", fontsize=journal.FLOOR, handlelength=1.0, ncols=2, columnspacing=0.8)
    bottom.bar(approved.index, approved, width=0.72, color=journal.BLUE, linewidth=0)
    for year, k in approved.items():
        bottom.text(year, k + 0.8, str(int(k)), ha="center", va="bottom", fontsize=journal.FLOOR)
    bottom.set_ylim(0, approved.max() * 1.35)
    bottom.set_ylabel(f"Approved\nwithin {years} years")
    bottom.set_xticks(list(by.index)[::2], [str(y) for y in list(by.index)[::2]])
    bottom.set_xlabel("Year of first Phase 2 or 3 entry")
    out = by.reset_index().melt(id_vars="year", var_name="heading", value_name="targets")
    return pd.concat([out, approved.rename("approved").reset_index().assign(heading="approved within window")])


@styled
def fig2():
    """Where targets came from and how they fared: (a) origin counts (figures.origin_share_panel), (b) approval by
    origin (figures.origin_ratio_panel), (c) targets new to a disease approved within six years (six_year_panel),
    (d) new targets and validated targets by year (entries_by_year_panel)."""
    fig = new(205)
    p = panels(fig, [["a", "b"], ["c", "d"]], height_ratios=[1, 0.55], width_ratios=[1.05, 1])
    parts = {"a": figures.origin_share_panel(p["a"].subplots()), "b": figures.origin_ratio_panel(p["b"].subplots()),
             "c": six_year_panel(p["c"].subplots()), "d": entries_by_year_panel(p["d"])}
    save(fig, 2, parts)


# Fig. 3 ------------------------------------------------------------------------------------------------------------

# Evidence at clinical entry (report.evidence_analysis lines.csv column), grouped as the origins are in Fig. 2b
ENTRY_GROUPS = [
    ("Tests causation in people", [("g3", "Human genetics, any"), ("tier_rare_only", "Rare variants only"),
                                   ("tier_common_only", "Common variants only (GWAS)"), ("somatic", "Tumour driver gene (cancer)"),
                                   ("validated_at_entry", "Drug approved for this or a close disease")]),
    ("Shows association in patients", [("observational_biomarker", "Blood or imaging marker"),
                                       ("expression", "RNA change in diseased tissue")]),
    ("Perturbs the target outside the patient", [("primary_cell_perturbation", "Primary human cells")]),
    ("Tests it in another species", [("mouse_genetics", "Mouse genetics with the disease"),
                                     ("lit_animal_disease", "Drug improved an animal model"),
                                     ("lit_animal_healthy", "Exposure measured in healthy animals")]),
    ("The drug itself", [("area_measured", "Binding measured before entry"), ("drug_like", "Drug-like chemistry"),
                         ("approved_unrelated_only", "Drug approved only for unrelated diseases")]),
]
ENTRY_LIM = (0.5, 4)


def entry_evidence_panel(ax) -> pd.DataFrame:
    """Relative likelihood of approval for programs with each kind of evidence in the year before entry against
    programs without it, with 95% intervals from resampling sets of primary targets (report.evidence_analysis
    lines.csv rs_rs). Evidence found by the literature screens is drawn as an open square at its estimate corrected
    for the screens' recall and precision (rs_corr), the descriptive reading the text reports."""
    t = pd.read_csv(os.path.join(OUT, "evidence_analysis", "lines.csv")).drop_duplicates("column").set_index("column")
    lim = np.log2(ENTRY_LIM)
    y, ticks, labels, bold, values = 0.0, [], [], [], []
    for title, rows in ENTRY_GROUPS:
        ticks.append(y)
        labels.append(title)
        bold.append(True)
        y -= 1
        for column, label in rows:
            r = t.loc[column]
            desc = pd.notna(r.rs_corr)
            v, lo, hi = (r.rs_corr, r.rs_corr_lo, r.rs_corr_hi) if desc else (r.rs_rs, r.rs_rs_lo, r.rs_rs_hi)
            clear = lo > 1 or hi < 1
            color = journal.BLUE if lo > 1 else journal.VERMILION if hi < 1 else journal.INK
            ax.plot([np.log2(lo), np.log2(hi)], [y, y], color=color, linewidth=1.0)
            ax.plot(np.log2(v), y, "s" if desc else "o", markersize=3.5, color=color,
                    markerfacecolor="white" if desc or not clear else color, markeredgewidth=0.8)
            ax.text(lim[1] + 0.1, y, f"{v:.2f} ({lo:.2f}–{hi:.2f})", va="center", fontsize=journal.FLOOR)
            ticks.append(y)
            labels.append(label)
            bold.append(False)
            values.append({"column": column, "label": label, "rr": v, "lo": lo, "hi": hi,
                           "programs_with": int(r.exposed), "descriptive": desc})
            y -= 1
        y -= 0.3
    ax.set_yticks(ticks, labels)
    for tick, b_ in zip(ax.get_yticklabels(), bold):
        tick.set_fontweight("bold" if b_ else "normal")
    bare_y(ax)
    ax.axvline(0, color=journal.INK, linewidth=0.5)
    xt = [0.5, 1, 2, 4]
    ax.set_xticks(np.log2(xt), [f"{x:g}×" for x in xt])
    ax.set_xlim(*lim)
    ax.set_ylim(y + 0.6, 0.6)
    ax.set_xlabel("Approval, programs with the evidence against those without")
    return pd.DataFrame(values)


@styled
def fig3():
    """Evidence at clinical entry and model-system predictions rank the same way: (a) entry_evidence_panel, (b) the
    share of positive model predictions that held, by kind (figures.atlas_kind_panel), (c) the atlas efficacy
    headlines (figures.atlas_headline_panel)."""
    fig = new(200)
    p = panels(fig, [["a", "b"], ["c", "c"]], height_ratios=[1, 0.6], width_ratios=[1.15, 1])
    parts = {"a": entry_evidence_panel(p["a"].subplots()), "b": figures.atlas_kind_panel(p["b"].subplots()),
             "c": figures.atlas_headline_panel(p["c"].subplots())}
    save(fig, 3, parts)


# Fig. 4 ------------------------------------------------------------------------------------------------------------

# The three conditions a target must meet, what tests or assumes each, the case studies that show it (name, outcome)
# and the study's number on it. Outcomes: held, failed, or split (one route failed, another held).
CONDITIONS = [
    ("1  Causal for the disease in people",
     "Human genetics; clinical observation; patient cells carrying the causal variant",
     "Change in diseased tissue; blood or imaging marker; induced animal injury; transgenic model",
     [("CFTR correctors, cystic fibrosis", "held"), ("NGF, interstitial cystitis", "failed"),
      ("BACE1, Alzheimer's disease", "failed"), ("LOXL2, pulmonary fibrosis", "failed")],
     "Missing in 61% of stops where the drug engaged its target without benefit"),
    ("2  Matters in the patients enrolled",
     "A marker that selects patients; genotype-matched patients; patient-derived cells",
     "Evidence from an unselected population",
     [("IL-5, eosinophilic asthma", "held"), ("Nav1.7, inherited erythromelalgia", "held"),
      ("Nav1.7, common pain", "failed")],
     "Different patients need different targets in 8 of 9 testable diseases"),
    ("3  Moved the right way, by enough",
     "Direction of the genetic effect; exposure and occupancy measured in people",
     "An effect at any dose or site in an animal",
     [("PCSK9, hypercholesterolaemia", "held"), ("Huntingtin lowering, Huntington's disease", "split"),
      ("TrkA, osteoarthritis pain", "split")],
     "The drug never engaged its target in 10% of efficacy stops"),
]
OUTCOME_MARKS = {"held": ("o", journal.BLUE, journal.BLUE), "failed": ("X", journal.VERMILION, journal.VERMILION),
                 "split": ("D", journal.ORANGE, "white")}
OUTCOME_NAMES = {"held": "Succeeded", "failed": "Failed", "split": "One route failed, another succeeded"}


@styled
def fig4():
    """What predictive evidence tests: the three CONDITIONS as columns, each with the evidence that tests or assumes
    it, the case studies that show it (OUTCOME_MARKS: shape and colour both carry the outcome) and the number from
    the study that bears on it."""
    fig = plt.figure(figsize=(journal.DOUBLE, 92 * journal.MM))
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, 183)
    ax.set_ylim(0, 92)
    ax.axis("off")
    ax.text(91.5, 88, "Evidence claim: acting on this target will change this disease", ha="center", va="center",
            fontsize=journal.BASE, fontstyle="italic")
    ax.plot([4, 179], [84.5, 84.5], color=journal.NEUTRAL, linewidth=0.5)
    width, gap, x0, top = 56.5, 3, 4, 81
    for i, (title, tests, assumes, cases, stat) in enumerate(CONDITIONS):
        x = x0 + i * (width + gap)
        ax.add_patch(matplotlib.patches.FancyBboxPatch((x, 6), width, top - 6, boxstyle="round,pad=0,rounding_size=1.5",
                                                       facecolor="white", edgecolor=journal.NEUTRAL, linewidth=0.5))
        ax.text(x + 3, top - 4, title, fontsize=journal.BASE, fontweight="bold", va="center")
        ax.text(x + 3, top - 10, "TESTS IT", fontsize=journal.FLOOR, fontweight="bold", va="center")
        ax.text(x + 3, top - 13, textwrap.fill(tests, 48), fontsize=journal.FLOOR, va="top", linespacing=1.3)
        ax.text(x + 3, top - 25, "ASSUMES IT", fontsize=journal.FLOOR, fontweight="bold", va="center")
        ax.text(x + 3, top - 28, textwrap.fill(assumes, 48), fontsize=journal.FLOOR, va="top", linespacing=1.3)
        for j, (name, outcome) in enumerate(cases):
            yy = top - 42 - j * 5.2
            mark, edge, face = OUTCOME_MARKS[outcome]
            ax.plot(x + 4.5, yy, mark, markersize=4, color=edge, markerfacecolor=face, markeredgewidth=0.8)
            ax.text(x + 8, yy, name, fontsize=journal.FLOOR, va="center")
        ax.plot([x + 3, x + width - 3], [19, 19], color=journal.NEUTRAL, linewidth=0.5)
        ax.text(x + 3, 16, textwrap.fill(stat, 50), fontsize=journal.FLOOR, va="top", color=journal.BLUE, linespacing=1.3)
    handles = [plt.Line2D([], [], marker=m, linestyle="none", markersize=4, color=e, markerfacecolor=f,
                          markeredgewidth=0.8, label=OUTCOME_NAMES[k]) for k, (m, e, f) in OUTCOME_MARKS.items()]
    ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0), ncols=3, fontsize=journal.FLOOR,
              handletextpad=0.4, columnspacing=1.5)
    rows = [{"condition": c[0], "case": name, "outcome": o} for c in CONDITIONS for name, o in c[3]]
    save(fig, 4, {"a": pd.DataFrame(rows)})


# Fig. 5 ------------------------------------------------------------------------------------------------------------

# The four groups of disease classes by the step that limits progress: (name, colour, classes of figures.DIRECTIONS)
BOTTLENECKS = [
    ("The cause is unknown", journal.GREEN, ("mendelian_gene_unknown",)),
    ("Target known, the drug is the limit", journal.ORANGE, ("monogenic", "mendelian_heterogeneous", "chromosomal")),
    ("Choosing the target is the limit", journal.VERMILION, ("complex_with_monogenic_forms", "complex", "acquired")),
    ("Target in a tumour or pathogen, resistance is the limit", journal.PURPLE, ("cancer", "infectious")),
]


def bottleneck_share_panel(ax) -> pd.DataFrame:
    """For each group of BOTTLENECKS, its share of distinct human diseases (report.disease_landscape terms.csv,
    distinct) and of the DALYs placed on them (report.disease_burden status.csv), as paired bars."""
    t = pd.read_csv(os.path.join(OUT, "disease_landscape", "terms.csv"))
    t = t[t.distinct]
    st = pd.read_csv(os.path.join(OUT, "disease_burden", "status.csv"))
    classes = [g for *_, gs in BOTTLENECKS for g in gs]
    n_all, d_all = int(t.genetics.isin(classes).sum()), float(st[st.genetics.isin(classes)].dalys.sum())
    values = []
    for i, (name, color, gs) in enumerate(BOTTLENECKS):
        n, d = int(t.genetics.isin(gs).sum()), float(st[st.genetics.isin(gs)].dalys.sum())
        for dy, share, fill, text in ((0.19, n / n_all, "white", f"{n / n_all:.0%} of diseases ({n:,})"),
                                      (-0.19, d / d_all, color, f"{d / d_all:.0%} of DALYs ({d / 1e6:,.0f} M)")):
            ax.barh(-i + dy, share * 100, height=0.34, color=fill, edgecolor=color, linewidth=0.75)
            ax.text(share * 100 + 1, -i + dy, text, va="center", fontsize=journal.FLOOR)
        values.append({"group": name, "diseases": n, "disease_share": n / n_all, "dalys": d, "daly_share": d / d_all})
    ax.set_yticks([-i for i in range(len(BOTTLENECKS))], ["\n".join(textwrap.wrap(b[0], 40))
                                                          for b in BOTTLENECKS])
    ax.set_xlim(0, 90)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel(f"Share of {n_all:,} distinct diseases (open) and of {d_all / 1e6:,.0f} million DALYs (filled)")
    bare_y(ax)
    return pd.DataFrame(values)


def bottleneck_status_panel(ax) -> pd.DataFrame:
    """The DALYs of all groups together, then of each group of BOTTLENECKS, as shares by how far drugs have got
    (figures.MAP_STATUS, report.disease_burden status.csv), with the total at right."""
    st = pd.read_csv(os.path.join(OUT, "disease_burden", "status.csv"))
    classes = [g for *_, gs in BOTTLENECKS for g in gs]
    bars = [("All diseases", st[st.genetics.isin(classes)], 0.0)]
    bars += [(name, st[st.genetics.isin(gs)], -1.4 - i) for i, (name, _, gs) in enumerate(BOTTLENECKS)]
    values = []
    for label, x, y in bars:
        by = x.groupby("family_status").dalys.sum()
        total, left = float(by.sum()), 0.0
        for status, statuses, color in figures.MAP_STATUS:
            w = float(by.reindex(list(statuses)).fillna(0).sum()) / total
            ax.barh(y, w, left=left, height=0.62, color=color, linewidth=0)
            if w >= 0.06:
                ax.text(left + w / 2, y, f"{w:.0%}", ha="center", va="center", fontsize=journal.FLOOR,
                        color="white" if color == journal.BLUE else journal.INK)
            values.append({"group": label, "status": status, "share": w, "dalys": w * total})
            left += w
        ax.text(1.01, y, f"{total / 1e6:,.0f}", va="center", fontsize=journal.FLOOR)
    ax.set_yticks([y for *_, y in bars], ["\n".join(textwrap.wrap(b[0], 40)) for b in bars])
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.axhline(-0.7, color=journal.NEUTRAL, linewidth=0.5)
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
    ax.set_xlabel("Share of DALYs by how far drugs have got (millions at right, 2021)")
    ax.legend(handles=[matplotlib.patches.Patch(color=c, label=lab) for lab, _, c in figures.MAP_STATUS],
              loc="upper left", bbox_to_anchor=(0, -0.28), ncols=4, fontsize=journal.FLOOR, handlelength=1.0)
    bare_y(ax)
    return pd.DataFrame(values)


@styled
def fig5():
    """What remains, by what limits it: (a) bottleneck_share_panel, (b) bottleneck_status_panel."""
    fig = new(120)
    p = panels(fig, [["a"], ["b"]], height_ratios=[1, 1.1])
    parts = {"a": bottleneck_share_panel(p["a"].subplots()), "b": bottleneck_status_panel(p["b"].subplots())}
    save(fig, 5, parts)


# Fig. 6 ------------------------------------------------------------------------------------------------------------

@styled
def fig6():
    """What each group needs: (a) what drug programs act on (figures.target_role_panel), (b) the burden each route
    of target selection reached (figures.burden_route_panel), (c) diseases treated but not solved
    (figures.not_one_drug_panel)."""
    fig = new(200)
    p = panels(fig, [["a"], ["b"], ["c"]], height_ratios=[0.85, 1, 1])
    parts = {"a": figures.target_role_panel(p["a"].subplots()), "b": figures.burden_route_panel(p["b"].subplots()),
             "c": figures.not_one_drug_panel(p["c"].subplots())}
    save(fig, 6, parts)


def main():
    for draw in (fig1, fig2, fig3, fig4, fig5, fig6):
        draw()


if __name__ == "__main__":
    main()
