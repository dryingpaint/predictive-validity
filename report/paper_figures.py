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


# The stop-drilldown segments whose share of all stops Fig. 1b carries: the scientific causes of an efficacy stop
OF_ALL = frozenset({("engaged_groups", "not_causal"), ("engaged_groups", "causal"), ("efficacy", "not_engaged")})


@styled
def fig1():
    """Why programs fail: (a) advancing through each phase, (b) the stop drill-down (figures.drill_panel), its
    scientific causes also given as shares of all stops (OF_ALL)."""
    fig = new(140)
    p = panels(fig, [["a"], ["b"]], height_ratios=[0.42, 1])
    parts = {"a": phase_panel(p["a"].subplots()), "b": figures.drill_panel(p["b"].subplots(), OF_ALL)}
    save(fig, 1, parts)


# Fig. 2 ------------------------------------------------------------------------------------------------------------

# The rows of Fig. 2a-c, top to bottom: the origins of figures.FRAMEWORK_GROUPS under their headings, then the origin
# that is no evidence about the target
ORIGIN_ROWS = [*figures.FRAMEWORK_GROUPS, ("No target hypothesis", ("phenotypic_screen",))]
GROUP_COLORS = dict(zip([title for title, _ in ORIGIN_ROWS], [journal.BLACK, journal.ORANGE, journal.SKY,
                                                               journal.GREEN, journal.PURPLE, journal.NEUTRAL]))
ROW_NAMES = {**figures.SHORT_NAMES, "phenotypic_screen": "Molecule found first"}


def origin_rows() -> list[tuple[float, str | None, str]]:
    """(y, origin or None for a heading, label) for each line of Fig. 2a-c."""
    rows, y = [], 0.0
    for title, origins in ORIGIN_ROWS:
        rows.append((y, None, title))
        y -= 1
        for origin in origins:
            rows.append((y, origin, ROW_NAMES.get(origin, origin)))
            y -= 1
        y -= 0.35
    return rows


def origin_columns(a, b, c) -> pd.DataFrame:
    """One row per origin across three aligned columns: (a) settled targets first proposed by it (report.target_origin
    origin_counts), (b) the adjusted risk ratio of approval against targets chosen any other way (route_contrasts),
    (c) the share of targets new to a disease that led to an approved drug for it within the trend's years, with its
    Wilson 95% interval (origin_trend, period all)."""
    counts = pd.read_csv(os.path.join(OUT, "target_origin", "origin_counts.csv")).set_index("origin")
    settled = json.load(open(os.path.join(OUT, "target_origin", "numbers.json")))["origins"]["settled"]
    rr = pd.read_csv(os.path.join(OUT, "target_origin", "route_contrasts.csv"))
    rr = rr[rr.outcome.eq("approved")].set_index("route")
    trend = pd.read_csv(os.path.join(OUT, "target_origin", "origin_trend.csv"))
    trend = trend[trend.period.eq("all")].set_index("origin")
    rows = origin_rows()
    lim = np.log2(figures.ROUTE_LIM)
    values = []
    for ax in (a, b, c):
        for y, origin, _ in rows:
            if origin is None and y != 0:
                ax.axhline(y + 0.68, color=journal.LIGHT, linewidth=0.5, zorder=0)
    group = None
    for y, origin, label in rows:
        if origin is None:
            group = label
            a.text(-0.03, y, label, transform=a.get_yaxis_transform(), ha="right", va="center", fontweight="bold")
            continue
        a.text(-0.03, y, label, transform=a.get_yaxis_transform(), ha="right", va="center")
        k = int(counts.targets.get(origin, 0))
        color = GROUP_COLORS[group]
        a.barh(y, k, height=0.6, color=color, linewidth=0)
        a.text(k + 12, y, f"{k}  ({k / settled:.0%})", va="center", fontsize=journal.FLOOR)
        row = {"origin": origin, "targets": k, "share": k / settled}
        if origin in rr.index:
            r = rr.loc[origin]
            clear = r.lo > 1 or r.hi < 1
            b.plot([np.log2(r.lo), np.log2(min(r.hi, figures.ROUTE_LIM[1]))], [y, y], color=color, linewidth=0.9)
            b.plot(np.log2(r.rr), y, "o", markersize=4, color=color, markerfacecolor=color if clear else "white",
                   markeredgewidth=0.8)
            row.update(rr=r.rr, rr_lo=r.lo, rr_hi=r.hi)
        if origin in trend.index:
            r = trend.loc[origin]
            c.plot([r.lo * 100, r.hi * 100], [y, y], color=color, linewidth=0.9)
            c.plot(r.approved_share * 100, y, "o", markersize=4, color=color, markeredgewidth=0.8)
            c.text(50, y, f"{int(r.approved)} of {int(r.targets)}", va="center", ha="right", fontsize=journal.FLOOR)
            row.update(new_targets=int(r.targets), approved=int(r.approved), approved_share=r.approved_share,
                       approved_lo=r.lo, approved_hi=r.hi)
        values.append(row)
    ylim = (rows[-1][0] - 0.7, 0.7)
    a.set_xlim(0, counts.targets.drop(["unclear", "not_reached", "disputed"], errors="ignore").max() * 1.45)
    a.set_xticks([0, 250, 500])
    a.set_xlabel("Targets first proposed")
    b.axvline(0, color=journal.INK, linewidth=0.5)
    xt = [0.25, 0.5, 1, 2, 4]
    b.set_xticks(np.log2(xt), [f"{x:g}" for x in xt])
    b.set_xlim(*lim)
    b.set_xlabel("Approval against any other origin (ratio)")
    c.set_xlim(0, 51)
    c.set_xticks([0, 10, 20, 30], ["0%", "10%", "20%", "30%"])
    c.set_xlabel("New targets approved within 6 years")
    for ax in (a, b, c):
        ax.set_ylim(*ylim)
        ax.set_yticks([])
        ax.spines["left"].set_visible(False)
    return pd.DataFrame(values)


def entries_by_year_panel(top, bottom) -> pd.DataFrame:
    """Per year of first entry, the targets new to a disease that entered Phase 2 or 3, stacked by the heading their
    origin sits under in origin_share_panel (figures.origin_blocks; the genetics heading at the base), with human
    genetics' share of the year's targets at the ends; beneath, on its own axis, the year's targets that led to an
    approved drug for the disease within the trend's years (report.target_origin origin_trend_by_year.csv)."""
    t = pd.read_csv(os.path.join(OUT, "target_origin", "origin_trend_by_year.csv"))
    years = json.load(open(os.path.join(OUT, "target_origin", "numbers.json")))["trend"]["years"]
    heading = {o: title for title, origins in ORIGIN_ROWS for o in origins}
    causal = ORIGIN_ROWS[0][0]
    others = f"{causal[0]}{causal[1:]}: tumour genetics or clinical observation"
    t["heading"] = t.origin.map(heading).fillna(ORIGIN_ROWS[-1][0]).replace({causal: others})
    t.loc[t.origin.eq("human_genetics"), "heading"] = "Human genetics"
    colors = {**GROUP_COLORS, "Human genetics": journal.BLACK, others: figures.DRILL_GREYS[1]}
    order = ["Human genetics", others, *(title for title, _ in ORIGIN_ROWS[1:])]
    by = t.pivot_table(index="year", columns="heading", values="targets", aggfunc="sum").reindex(columns=order)
    approved = t.groupby("year").approved.sum()
    base = np.zeros(len(by))
    for title in order:
        top.bar(by.index, by[title].fillna(0), bottom=base, width=0.72, color=colors[title], linewidth=0,
                label=title)
        base += by[title].fillna(0).to_numpy()
    genetics = t[t.origin.eq("human_genetics")].set_index("year").targets.reindex(by.index)
    for year in (by.index[0], by.index[-1]):
        top.text(year, base[list(by.index).index(year)] + 4, f"{genetics[year] / base[list(by.index).index(year)]:.0%}",
                 ha="center", va="bottom", fontsize=journal.FLOOR)
    top.set_ylabel("New targets")
    top.tick_params(axis="x", labelbottom=False)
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
    """Where targets came from and how they fared: (a-c) one row per origin across aligned columns (origin_columns),
    (d) new targets and validated targets by year (entries_by_year_panel)."""
    fig = plt.figure(figsize=(journal.DOUBLE, 190 * journal.MM))
    top, h = 0.955, 0.56
    a = fig.add_axes((0.27, top - h, 0.2, h))
    b = fig.add_axes((0.50, top - h, 0.22, h))
    c = fig.add_axes((0.76, top - h, 0.22, h))
    d_top = fig.add_axes((0.08, 0.135, 0.9, 0.17))
    d_bottom = fig.add_axes((0.08, 0.045, 0.9, 0.075), sharex=d_top)
    for ax, text in ((a, "a"), (b, "b"), (c, "c")):
        fig.text(ax.get_position().x0 - 0.01, 0.995, text, fontsize=journal.PANEL, fontweight="bold", va="top")
    fig.text(0.005, 0.335, "d", fontsize=journal.PANEL, fontweight="bold", va="top")
    save(fig, 2, {"abc": origin_columns(a, b, c), "d": entries_by_year_panel(d_top, d_bottom)})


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

# The three conditions a target must meet for a drug acting on it to succeed (the column heads of Fig. 4)
CONDITIONS = ["Causal for the\ndisease in people", "Matters in the\npatients enrolled", "Moved the right\nway, by enough"]
# For each origin of Fig. 2b, how far that kind of evidence tests each condition: 2 tests it, 1 tests it in part (in
# another species or another disease, or only for the patients the evidence itself defines), 0 does not. These encode
# Section 2's argument.
TESTS = [("human_genetics", (2, 1, 2)), ("tumour_genetics", (2, 1, 2)), ("clinical_observation", (2, 0, 2)),
         ("observational_biomarker", (0, 1, 0)),
         ("diseased_tissue", (0, 0, 0)), ("human_cell_perturbation", (0, 1, 0)), ("cell_line_perturbation", (0, 0, 0)),
         ("mouse_genetics", (1, 0, 1)), ("animal_model_pharmacology", (0, 0, 0)),
         ("earlier_drug_other_disease", (0, 0, 1))]
# The case studies of Section 2: (drug or target and disease, the evidence behind it, the condition that decided the
# outcome as a column of CONDITIONS, outcome, what happened)
CASES = [("CFTR correctors, cystic fibrosis", "Patient cells carrying F508del", 0, "held", "Improved lung function"),
         ("Anti-NGF, interstitial cystitis", "Chemically inflamed rodent bladder", 0, "failed",
          "Larger trial stopped for futility"),
         ("BACE1 inhibitors, Alzheimer's disease", "Transgenic APP mice; protective APP variant", 0, "failed",
          "Amyloid fell, cognition worsened"),
         ("LOXL2, pulmonary fibrosis", "Raised in scarred lung", 0, "failed", "Failed"),
         ("Anti-IL-5, asthma", "Blood eosinophil count selects patients", 1, "held",
          "Failed unselected; succeeded once selected"),
         ("Nav1.7 blockers, inherited erythromelalgia", "SCN9A gain-of-function carriers", 1, "held", "Eased pain"),
         ("Nav1.7 blockers, common pain", "No causal variant in these patients", 1, "failed", "Failed"),
         ("PCSK9 inhibitors, hypercholesterolaemia", "Loss-of-function variants lower LDL and risk", 2, "held",
          "Approved"),
         ("Huntingtin lowering, Huntington's disease", "Mouse models of the disease", 2, "split",
          "Spinal antisense failed; striatal gene therapy slowed decline"),
         ("TrkA inhibition, osteoarthritis pain", "Rat pain models; people lacking NTRK1", 2, "split",
          "Systemic drug failed; drug given into the joint met its endpoint")]
OUTCOME_MARKS = {"held": ("o", journal.BLUE, journal.BLUE), "failed": ("X", journal.VERMILION, journal.VERMILION),
                 "split": ("D", journal.ORANGE, "white")}
OUTCOME_NAMES = {"held": "Succeeded", "failed": "Failed", "split": "One route failed, another succeeded"}
TEST_NAMES = {2: "Tests it", 1: "Tests it in part", 0: "Does not test it"}


def condition_grid(ax, ys, xs) -> None:
    for x in xs:
        ax.plot([x, x], [min(ys) - 0.5, max(ys) + 0.5], color=journal.LIGHT, linewidth=0.5, zorder=0)


def tests_panel(ax) -> pd.DataFrame:
    """For each origin of Fig. 2b (TESTS), whether that kind of evidence tests each of the three CONDITIONS, as a full,
    half or empty circle, beside the origin's adjusted risk ratio of approval (report.target_origin route_contrasts)."""
    t = pd.read_csv(os.path.join(OUT, "target_origin", "route_contrasts.csv"))
    t = t[t.outcome.eq("approved")].set_index("route")
    xs = [0, 1, 2]
    ys = [-i for i in range(len(TESTS))]
    condition_grid(ax, ys, xs)
    values = []
    for y, (origin, marks) in zip(ys, TESTS):
        for x, m in zip(xs, marks):
            ax.plot(x, y, "o", markersize=6, color=journal.INK, markeredgewidth=0.8,
                    fillstyle={2: "full", 1: "left", 0: "none"}[m], markerfacecoloralt="white")
        r = t.loc[origin]
        clear = r.lo > 1 or r.hi < 1
        ax.text(3.0, y, f"{r.rr:.2f} ({r.lo:.2f}–{r.hi:.2f})", va="center", fontsize=journal.FLOOR,
                fontweight="bold" if clear else "normal")
        values.append({"origin": origin, **{f"condition_{k + 1}": m for k, m in enumerate(marks)}, "rr": r.rr,
                       "lo": r.lo, "hi": r.hi})
    for y, (origin, _) in zip(ys, TESTS):
        ax.text(-0.75, y, figures.SHORT_NAMES.get(origin, origin), ha="right", va="center", fontsize=journal.BASE)
    ax.set_yticks([])
    ax.set_xticks(xs + [3.45], CONDITIONS + ["Approval ratio when it\nfirst proposed the target"])
    ax.xaxis.tick_top()
    ax.tick_params(axis="x", length=0, pad=4)
    ax.set_xlim(-0.6, 4.1)
    ax.set_ylim(min(ys) - 0.6, 0.6)
    for side in ("bottom", "left"):
        ax.spines[side].set_visible(False)
    ax.legend(handles=[plt.Line2D([], [], marker="o", linestyle="none", markersize=6, color=journal.INK,
                                  markeredgewidth=0.8, fillstyle={2: "full", 1: "left", 0: "none"}[k],
                                  markerfacecoloralt="white", label=TEST_NAMES[k]) for k in (2, 1, 0)],
              loc="upper left", bbox_to_anchor=(0, -0.02), ncols=3, fontsize=journal.FLOOR, handletextpad=0.3)
    return pd.DataFrame(values)


def cases_panel(ax) -> pd.DataFrame:
    """The case studies (CASES), each marked by its outcome in the column of the condition that decided it, with the
    evidence behind it under its name and what happened at right."""
    xs = [0, 1, 2]
    ys = [-i for i in range(len(CASES))]
    condition_grid(ax, ys, xs)
    for y, (name, evidence, col, outcome, what) in zip(ys, CASES):
        mark, edge, face = OUTCOME_MARKS[outcome]
        ax.plot(xs[col], y, mark, markersize=5, color=edge, markerfacecolor=face, markeredgewidth=0.9)
        ax.text(-0.75, y + 0.13, name, ha="right", va="center", fontsize=journal.BASE)
        ax.text(-0.75, y - 0.22, evidence, ha="right", va="center", fontsize=journal.FLOOR, color="#595959")
        ax.text(2.6, y, textwrap.fill(what, 34), va="center", fontsize=journal.FLOOR, linespacing=1.1)
    ax.set_yticks([])
    ax.set_xticks([])
    ax.set_xlim(-0.6, 4.1)
    ax.set_ylim(min(ys) - 0.6, 0.6)
    for side in ("bottom", "left"):
        ax.spines[side].set_visible(False)
    ax.legend(handles=[plt.Line2D([], [], marker=m, linestyle="none", markersize=5, color=e, markerfacecolor=f,
                                  markeredgewidth=0.9, label=OUTCOME_NAMES[k]) for k, (m, e, f) in OUTCOME_MARKS.items()],
              loc="upper left", bbox_to_anchor=(0, -0.0), ncols=3, fontsize=journal.FLOOR, handletextpad=0.3)
    return pd.DataFrame([{"case": c[0], "evidence": c[1], "condition": c[2] + 1, "outcome": c[3], "what": c[4]}
                         for c in CASES])


@styled
def fig4():
    """What predictive evidence tests: (a) tests_panel, (b) cases_panel, the two sharing the three CONDITIONS as
    columns."""
    fig = plt.figure(figsize=(journal.DOUBLE, 190 * journal.MM))
    a = fig.add_axes((0.31, 0.565, 0.68, 0.38))
    b = fig.add_axes((0.31, 0.045, 0.68, 0.415))
    for y, text in ((0.995, "a"), (0.49, "b")):
        fig.text(0.005, y, text, fontsize=journal.PANEL, fontweight="bold", va="top")
    save(fig, 4, {"a": tests_panel(a), "b": cases_panel(b)})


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
