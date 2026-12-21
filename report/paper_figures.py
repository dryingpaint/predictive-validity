"""The paper's three main figures and its Extended Data figures, each drawn at Nature's final size from the report outputs.

    python -m report.paper_figures

Reads report/output/<step>/ (no database access) and writes fig1 to fig3 as PNG, SVG, PDF and the plotted values as
CSV to report/output/figures/paper/, the Extended Data figures as extended_data_fig1 to extended_data_fig10, and
Supplementary Tables 5, 6 and 9 as CSV and Markdown. A figure fits one page with its legend: a main figure is at most
MAIN_DEPTH mm deep, an Extended Data figure at most EXTENDED_DEPTH. Extended Data Table 1 is extended_data_table1.html beside them, drawn to PNG with

    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --hide-scrollbars \
        --force-device-scale-factor=1.25 --window-size=1760,1197 --screenshot=extended_data_table1.png \
        extended_data_table1.html
"""
from __future__ import annotations

import importlib.util
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.lines
import matplotlib.patches
import matplotlib.pyplot as plt
import matplotlib.transforms
import numpy as np
import pandas as pd

from pipeline.single_target import SOLVED_AT
from report import druggability, figures, frame, render, target_origin
from report import style as journal
from report.figures import OUT, styled

PAPER = os.path.join(figures.FIG, "paper")


def panels(fig, layout: list[list[str]], **kw) -> dict:
    """Subfigures laid out as `layout` (rows of panel letters, a letter repeated across columns to span them),
    keyed by letter for journal.letters."""
    rows, cols = len(layout), len(layout[0])
    grid = fig.add_gridspec(rows, cols, **kw)
    out = {}
    for name in dict.fromkeys(x for row in layout for x in row):
        cells = [(i, j) for i, row in enumerate(layout) for j, x in enumerate(row) if x == name]
        r0, r1 = min(i for i, _ in cells), max(i for i, _ in cells) + 1
        c0, c1 = min(j for _, j in cells), max(j for _, j in cells) + 1
        out[name] = fig.add_subfigure(grid[r0:r1, c0:c1])
    return out


def new(height_mm: float):
    return plt.figure(figsize=(journal.DOUBLE, height_mm * journal.MM), layout="constrained")


MAIN_DEPTH = 170  # mm: the deepest a main figure can be and share its page with its legend


def main_figure(depth_mm: float):
    """A double-column main figure depth_mm deep, its axes placed by hand (place); refused over MAIN_DEPTH."""
    if depth_mm > MAIN_DEPTH:
        raise ValueError(f"a main figure {depth_mm:g} mm deep, over {MAIN_DEPTH} mm")
    return plt.figure(figsize=(journal.DOUBLE, depth_mm * journal.MM))


def place(fig, left: float, top: float, width: float, height: float, **kw):
    """Axes in the box of the figure given in mm from its top left corner."""
    w, h = fig.get_size_inches() / journal.MM
    return fig.add_axes((left / w, 1 - (top + height) / h, width / w, height / h), **kw)


def bare_y(ax) -> None:
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)


def save(fig, n: int, parts: dict[str, pd.DataFrame], stem: str = "fig") -> None:
    journal.save(fig, os.path.join(PAPER, f"{stem}{n}"),
                 pd.concat([v.assign(panel=k) for k, v in parts.items()], ignore_index=True))


def legend_below(ax, mm: float) -> None:
    """Move the legend of ax to start mm below its axis line, at the axes' left edge, whatever the axes' height."""
    down = matplotlib.transforms.ScaledTranslation(0, -mm * journal.MM, ax.get_figure(root=True).dpi_scale_trans)
    legend = ax.get_legend()
    legend.set_loc("upper left")
    legend.set_bbox_to_anchor((0, 0), transform=ax.transAxes + down)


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


# Every stop as one segment, scientific failures first (shades of the efficacy hue, then safety), business in blues,
# operational grey: (label, colour, hatched). FAMILIES label them over the top bar: (name, first, last segment).
FAILURE_SEGMENTS = [("Target never validated in the disease", journal.EFFICACY[0], False),
                    ("Drug never reached its target or fell short", journal.EFFICACY[1], False),
                    ("Wrong patients or wrong time", journal.EFFICACY[2], False),
                    ("Efficacy, reason not resolved", journal.EFFICACY[3], True),
                    ("Safety", journal.CAUSES["safety"], False),
                    ("Sponsor decision", journal.CAUSES["sponsor_decision"], False),
                    ("Positive result, not taken forward", journal.CAUSES["positive_not_advanced"], False),
                    ("Operational", journal.CAUSES["operational"], False),
                    ("Unknown", journal.CAUSES["unknown"], True)]
FAMILIES = [("Efficacy", 0, 3), ("Safety", 4, 4), ("Business", 5, 6), ("Operational", 7, 7)]
DARK_SEGMENTS = (journal.EFFICACY[0], journal.EFFICACY[1], journal.BLUE, journal.MID)


def failure_counts(cause: dict, engagement: dict, mode: dict) -> list[int]:
    """Stops per FAILURE_SEGMENTS from the counts by cause, by engagement (efficacy stops) and by failure mode
    (engaged without benefit) of report.stop_causes drilldown; they sum to the stops."""
    drug = engagement["not_engaged"] + mode["drug_fell_short"]
    timing = mode["wrong_patients_or_time"]
    rest = cause["efficacy"] - mode["not_causal"] - drug - timing
    return [mode["not_causal"], drug, timing, rest, cause["safety"], cause["sponsor_decision"],
            cause["positive_not_advanced"], cause["operational"], cause["unknown"]]


AREA_MIN_STOPS = 50  # disease areas drawn in the stops-by-area figure, as figures.CLASS_ROWS for classes


def stratum_rows(by: str, t: pd.DataFrame) -> dict[str, str]:
    """The strata stops_panel draws for `by`, keyed to their names: figures.CLASS_ROWS for classes; for areas, every
    area but other with at least AREA_MIN_STOPS stops, most stops first."""
    if by == "class":
        return figures.CLASS_ROWS
    stops = t.groupby("area").stops.first().drop("other", errors="ignore").sort_values(ascending=False)
    return {a: figures.stratum_name(a) for a in stops[stops >= AREA_MIN_STOPS].index}


def stops_panel(ax, by: str = "class", legend_beside: bool = False) -> pd.DataFrame:
    """Every Phase 2 and 3 stop, then the stops of each disease class or area (stratum_rows), as one 100% bar split by
    FAILURE_SEGMENTS (report.stop_causes numbers.json drilldown and by_<by>.csv), families labelled over the top bar
    and stops at right. The legend is three columns under the axis, or one column right of the stops when
    legend_beside."""
    d = json.load(open(os.path.join(OUT, "stop_causes", "numbers.json")))["drilldown"]
    t = pd.read_csv(os.path.join(OUT, "stop_causes", f"by_{by}.csv"))
    n_of = lambda part: {k: v["n"] for k, v in part.items() if isinstance(v, dict) and "n" in v}
    rows = [(f"All {'classes' if by == 'class' else 'areas'}", d["stops"],
             failure_counts(n_of(d["shown"]), n_of(d["efficacy"]), n_of(d["engaged"])))]
    for c, name in stratum_rows(by, t).items():
        x = t[t[by].eq(c)]
        part = {bar: x[x.bar.eq(bar)].set_index("level").n for bar in ("cause", "engagement", "mode")}
        rows.append((name, int(x.stops.iloc[0]), failure_counts(part["cause"], part["engagement"], part["mode"])))
    ys = [0.0] + [-i - 0.35 for i in range(1, len(rows))]
    values = []
    for (name, n, ks), y in zip(rows, ys):
        left = 0.0
        for (label, color, hatched), k in zip(FAILURE_SEGMENTS, ks):
            w = k / n * 100
            ax.barh(y, w, left=left, height=0.68, color=color, hatch="////" if hatched else None,
                    edgecolor="white", linewidth=0.4)
            if w >= 6:
                ax.text(left + w / 2, y, f"{w:.0f}", ha="center", va="center", fontsize=journal.FLOOR,
                        color="white" if color in DARK_SEGMENTS else journal.INK)
            values.append({by: name, "segment": label, "stops": int(k), "share": k / n})
            left += w
        ax.text(101, y, f"{n:,}", va="center", fontsize=journal.FLOOR)
    edges = np.cumsum([0] + [k / rows[0][1] * 100 for k in rows[0][2]])
    for name, first, last in FAMILIES:
        x0, x1 = edges[first] + 0.3, edges[last + 1] - 0.3
        ax.plot([x0, x0, x1, x1], [0.42, 0.5, 0.5, 0.42], color=journal.INK, linewidth=0.5, clip_on=False)
        ax.text((x0 + x1) / 2, 0.56, name, ha="center", va="bottom", fontsize=journal.FLOOR, clip_on=False)
    ax.set_yticks(ys, [r[0] for r in rows])
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.set_xlim(0, 100)
    ax.set_ylim(ys[-1] - 0.5, 0.5)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel(f"Share of the {by}'s Phase 2 and 3 stops (stops at right)")
    patch = lambda label, color, hatched: matplotlib.patches.Patch(
        facecolor=color, hatch="////" if hatched else None, edgecolor="white", label=label)
    blank = matplotlib.patches.Patch(color="none", label="")
    columns = [FAILURE_SEGMENTS[0:4], [FAILURE_SEGMENTS[4], *FAILURE_SEGMENTS[7:9]], FAILURE_SEGMENTS[5:7]]
    if legend_beside:
        right = matplotlib.transforms.ScaledTranslation(10 * journal.MM, 0, ax.get_figure(root=True).dpi_scale_trans)
        ax.legend(handles=[patch(*seg) for seg in FAILURE_SEGMENTS], loc="center left", bbox_to_anchor=(1, 0.5),
                  bbox_transform=ax.transAxes + right, fontsize=journal.FLOOR, handlelength=1.0, borderaxespad=0)
    else:
        ax.legend(handles=[patch(*seg) if seg else blank for col in columns for seg in col + [None] * (4 - len(col))],
                  loc="upper left", bbox_to_anchor=(0, -0.22), ncols=3, fontsize=journal.FLOOR, handlelength=1.0)
    bare_y(ax)
    return pd.DataFrame(values)


def stop_counts() -> tuple[int, dict, dict, dict]:
    """The Phase 2 and 3 stops and their counts by cause, by engagement (efficacy stops) and by failure mode (engaged
    without benefit), from report.stop_causes numbers.json drilldown."""
    d = json.load(open(os.path.join(OUT, "stop_causes", "numbers.json")))["drilldown"]
    n_of = lambda part: {k: v["n"] for k, v in part.items() if isinstance(v, dict) and "n" in v}
    return d["stops"], n_of(d["shown"]), n_of(d["efficacy"]), n_of(d["engaged"])


def column(ax, mm: float, y: float, text: str, **kw) -> None:
    """Text ending mm right of the axes' right edge at data height y, for a column of numbers beside the bars."""
    right = matplotlib.transforms.ScaledTranslation(mm * journal.MM, 0, ax.get_figure(root=True).dpi_scale_trans)
    ax.text(1, y, text, transform=ax.get_yaxis_transform() + right, ha="right", va="center", fontsize=journal.FLOOR,
            **kw)


def rows_panel(ax, blocks: list[tuple[str, int, list[tuple[str, int, str, bool]]]], xmax: float,
               xlabel: str) -> pd.DataFrame:
    """Blocks of rows under bold headings: (heading, total, [(label, stops, colour, hatched)]). Each row is a bar of
    its share of the block's total, with the share and the stops written in two columns at right."""
    ys, names, values, y = [], [], [], 0.0
    column(ax, 9, 0.95, "Share", fontweight="bold")
    column(ax, 18, 0.95, "Stops", fontweight="bold")
    for heading, total, rows in blocks:
        ys.append(y)
        names.append(heading)
        y -= 1
        for label, k, color, hatched in rows:
            ax.barh(y, k / total * 100, height=0.66, color=color, hatch="////" if hatched else None,
                    edgecolor="white" if hatched else color, linewidth=0)
            column(ax, 9, y, f"{k / total:.1%}")
            column(ax, 18, y, f"{k:,}")
            values.append({"block": heading, "row": label, "stops": int(k), "of": int(total), "share": k / total})
            ys.append(y)
            names.append(label)
            y -= 1
        y -= 0.45
    ax.set_yticks(ys, names)
    for tick, name in zip(ax.get_yticklabels(), names):
        if name in {b[0] for b in blocks}:
            tick.set_fontweight("bold")
    ax.set_ylim(ys[-1] - 0.6, 1.3)
    ax.set_xlim(0, xmax)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel(xlabel)
    bare_y(ax)
    return pd.DataFrame(values)


# Fig. 1a: FAILURE_SEGMENTS in two blocks, the stops whose scientific cause is resolved and the rest
RESOLVED = (0, 1, 2, 4)


def reasons_panel(ax) -> pd.DataFrame:
    """Every Phase 2 and 3 stop under one of FAILURE_SEGMENTS, the stops with a resolved scientific cause (RESOLVED)
    apart from the rest, each block largest first (rows_panel)."""
    stops, cause, engagement, mode = stop_counts()
    rows = [(label, k, color, hatched)
            for (label, color, hatched), k in zip(FAILURE_SEGMENTS, failure_counts(cause, engagement, mode))]
    largest = lambda block: sorted(block, key=lambda r: -r[1])
    blocks = [("Resolved scientific failures", stops, largest(rows[i] for i in RESOLVED)),
              ("Unresolved efficacy and other stops", stops,
               largest(r for i, r in enumerate(rows) if i not in RESOLVED))]
    return rows_panel(ax, blocks, 25, "Share of Phase 2 and 3 stops")


def engagement_panel(ax) -> pd.DataFrame:
    """The efficacy stops by what is known of target engagement, then the stops that engaged the target without
    benefit by reason, each as its share of its own heading's stops (rows_panel). Efficacy stops whose trial could
    not answer or that were not examined count with those whose engagement was never reported; engaged stops whose
    trial could not answer count with those left unclear."""
    _, cause, engagement, mode = stop_counts()
    engaged = engagement["engaged_no_benefit"]
    no_data = cause["efficacy"] - engaged - engagement["not_engaged"]
    unclear = engaged - mode["not_causal"] - mode["drug_fell_short"] - mode["wrong_patients_or_time"]
    blocks = [(f"Stopped for efficacy ({cause['efficacy']:,})", cause["efficacy"],
               [("Engaged the target, no benefit", engaged, journal.EFFICACY[0], False),
                ("Never engaged the target", engagement["not_engaged"], journal.EFFICACY[1], False),
                ("No usable engagement data", no_data, journal.EFFICACY[3], True)]),
              (f"Engaged the target, no benefit ({engaged:,})", engaged,
               [(FAILURE_SEGMENTS[0][0], mode["not_causal"], journal.EFFICACY[0], False),
                ("Validated target, wrong patients or time", mode["wrong_patients_or_time"], journal.EFFICACY[2],
                 False),
                ("Validated target, drug fell short", mode["drug_fell_short"], journal.EFFICACY[1], False),
                ("Reason not resolved", unclear, journal.EFFICACY[3], True)])]
    return rows_panel(ax, blocks, 80, "Share of the heading's stops")


def class_panel(ax) -> pd.DataFrame:
    """For all Phase 2 and 3 stops and those of each disease class (figures.CLASS_ROWS), the share with each resolved
    scientific cause (RESOLVED) stacked, their sum and the class's stops at right; the dashed line is the share of all
    stops on a target never validated in the disease (report.stop_causes numbers.json drilldown and by_class.csv)."""
    stops, cause, engagement, mode = stop_counts()
    t = pd.read_csv(os.path.join(OUT, "stop_causes", "by_class.csv"))
    rows = [("All classes", stops, failure_counts(cause, engagement, mode))]
    for c, name in figures.CLASS_ROWS.items():
        x = t[t["class"].eq(c)]
        part = {bar: x[x.bar.eq(bar)].set_index("level").n for bar in ("cause", "engagement", "mode")}
        rows.append((name, int(x.stops.iloc[0]), failure_counts(part["cause"], part["engagement"], part["mode"])))
    ys = [0.0] + [-i - 0.35 for i in range(1, len(rows))]
    column(ax, 9, 0.95, "Sum", fontweight="bold")
    column(ax, 18, 0.95, "Stops", fontweight="bold")
    values = []
    for (name, n, ks), y in zip(rows, ys):
        left = 0.0
        for i in RESOLVED:
            label, color, _ = FAILURE_SEGMENTS[i]
            w = ks[i] / n * 100
            ax.barh(y, w, left=left, height=0.68, color=color, edgecolor="white", linewidth=0.4)
            if w >= 3.5:
                ax.text(left + w / 2, y, f"{w:.0f}", ha="center", va="center", fontsize=journal.FLOOR,
                        color="white" if color in DARK_SEGMENTS else journal.INK)
            values.append({"class": name, "segment": label, "stops": int(ks[i]), "of": n, "share": ks[i] / n})
            left += w
        column(ax, 9, y, f"{left:.1f}%")
        column(ax, 18, y, f"{n:,}")
    ax.axvline(rows[0][2][0] / stops * 100, color=journal.INK, linewidth=0.5, linestyle=(0, (3, 2)), zorder=0)
    ax.set_yticks(ys, [r[0] for r in rows])
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.set_xlim(0, 40)
    ax.set_ylim(ys[-1] - 0.5, 1.0)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel("Share of the class's Phase 2 and 3 stops")
    right = matplotlib.transforms.ScaledTranslation(24 * journal.MM, 0, ax.get_figure(root=True).dpi_scale_trans)
    ax.legend(handles=[matplotlib.patches.Patch(facecolor=FAILURE_SEGMENTS[i][1], edgecolor="white",
                                                label=FAILURE_SEGMENTS[i][0]) for i in RESOLVED],
              loc="center left", bbox_to_anchor=(1, 0.5), bbox_transform=ax.transAxes + right, fontsize=journal.FLOOR,
              handlelength=1.0, borderaxespad=0)
    bare_y(ax)
    return pd.DataFrame(values)


@styled
def fig1():
    """Why programs fail: (a) every Phase 2 and 3 stop by reason, resolved scientific failures apart from the rest
    (reasons_panel); (b) the efficacy stops by target engagement, then the engaged stops by reason (engagement_panel);
    (c) the resolved scientific failures of each disease class (class_panel)."""
    fig = main_figure(114)
    a = place(fig, 47, 5, 30, 52)
    b = place(fig, 144, 5, 20, 43)
    c = place(fig, 47, 70, 68, 32)
    parts = {"a": reasons_panel(a), "b": engagement_panel(b), "c": class_panel(c)}
    journal.letters(fig, {"a": a, "b": b, "c": c})
    save(fig, 1, parts)


# Fig. 2 ------------------------------------------------------------------------------------------------------------

# The rows of Fig. 2a-b, top to bottom: the origins of figures.FRAMEWORK_GROUPS under their headings, then the origin
# that is no evidence about the target
ORIGIN_ROWS = [*figures.FRAMEWORK_GROUPS, ("No target hypothesis", ("phenotypic_screen",))]
GROUP_COLORS = {**figures.GROUP_COLORS, "No target hypothesis": journal.NEUTRAL}
ROW_NAMES = {**figures.SHORT_NAMES, "phenotypic_screen": "Molecule found first"}


def origin_rows(keep=None) -> list[tuple[float, str | None, str]]:
    """(y, origin or None for a heading, label) for each line of Fig. 2a-b, or only for the origins in keep (and the
    headings over them) when given."""
    rows, y = [], 0.0
    for title, origins in ORIGIN_ROWS:
        if keep is not None:
            origins = tuple(o for o in origins if o in keep)
            if not origins:
                continue
        rows.append((y, None, title))
        y -= 1
        for origin in origins:
            rows.append((y, origin, ROW_NAMES.get(origin, origin)))
            y -= 1
        y -= 0.35
    return rows


def ratio_mark(ax, y, v, lo, hi, color) -> None:
    """A ratio on a log2 axis with its 95% interval: filled when the interval excludes 1."""
    clear = lo > 1 or hi < 1
    ax.plot([np.log2(max(lo, figures.ROUTE_LIM[0])), np.log2(min(hi, figures.ROUTE_LIM[1]))], [y, y], color=color,
            linewidth=0.9)
    ax.plot(np.log2(v), y, "o", markersize=4, color=color, markerfacecolor=color if clear else "white",
            markeredgewidth=0.8)


def ratio_axis(ax, label: str) -> None:
    ax.axvline(0, color=journal.INK, linewidth=0.5)
    xt = [0.25, 0.5, 1, 2, 4]
    ax.set_xticks(np.log2(xt), ["0.25", "0.5", "1", "2", "4"])
    ax.set_xlim(*np.log2(figures.ROUTE_LIM))
    ax.set_xlabel(label)


def route_file(name: str) -> str:
    """A route table of report.target_origin as the paper uses it: fitted on every Phase 2 and 3 entry, developed in
    the US or not (target_origin.ALL_PROGRAMS), the programs its counts of targets are drawn from."""
    return os.path.join(OUT, "target_origin", f"{name}{target_origin.ALL_PROGRAMS}.csv")


def origin_columns(a, b) -> pd.DataFrame:
    """One row per origin across two aligned columns: (a) settled targets first proposed by it (report.target_origin
    origin_counts); (b) the unadjusted risk ratio of approval against targets chosen any other way, among every Phase 2
    and 3 entry, developed in the US or not, as the targets of (a) are counted (route_file)."""
    counts = pd.read_csv(os.path.join(OUT, "target_origin", "origin_counts.csv")).set_index("origin")
    settled = json.load(open(os.path.join(OUT, "target_origin", "numbers.json")))["origins"]["settled"]
    rr = pd.read_csv(route_file("route_contrasts"))
    rr = rr[rr.outcome.eq("approved")].set_index("route")
    rows = origin_rows()
    values = []
    for ax in (a, b):
        for y, origin, _ in rows:
            if origin is None and y != 0:
                ax.axhline(y + 0.68, color=journal.LIGHT, linewidth=0.5, zorder=0)
    group = None
    for y, origin, label in rows:
        if origin is None:
            group = label
            a.text(-0.04, y, label, transform=a.get_yaxis_transform(), ha="right", va="center", fontweight="bold")
            continue
        color = GROUP_COLORS[group]
        a.text(-0.04, y, label, transform=a.get_yaxis_transform(), ha="right", va="center")
        k = int(counts.targets.get(origin, 0))
        a.barh(y, k, height=0.6, color=color, linewidth=0)
        a.text(k + 12, y, str(k), va="center", fontsize=journal.FLOOR)
        row = {"origin": origin, "targets": k, "share": k / settled}
        if origin in rr.index:
            r = rr.loc[origin]
            ratio_mark(b, y, r.rr, r.lo, r.hi, color)
            row.update(origin_rr=r.rr, origin_lo=r.lo, origin_hi=r.hi)
        values.append(row)
    ylim = (rows[-1][0] - 0.7, 0.7)
    a.set_xlim(0, counts.targets.drop(["unclear", "not_reached", "disputed"], errors="ignore").max() * 1.35)
    a.set_xticks([0, 300, 600])
    a.set_xlabel("Targets first proposed")
    ratio_axis(b, "When it first proposed the target\n(approval ratio)")
    for ax in (a, b):
        ax.set_ylim(*ylim)
        ax.set_yticks([])
        ax.spines["left"].set_visible(False)
    return pd.DataFrame(values)


def six_year_column(ax) -> pd.DataFrame:
    """On the rows of Fig. 2 (origin_rows), the share of targets new to a disease that led to an approved drug for it
    within the trend's years, with its Wilson 95% interval and counts (report.target_origin origin_trend, period all)."""
    trend = pd.read_csv(os.path.join(OUT, "target_origin", "origin_trend.csv"))
    trend = trend[trend.period.eq("all")].set_index("origin")
    years = json.load(open(os.path.join(OUT, "target_origin", "numbers.json")))["trend"]["years"]
    rows = origin_rows()
    values, group = [], None
    for y, origin, label in rows:
        if origin is None:
            group = label
            if y != 0:
                ax.axhline(y + 0.68, color=journal.LIGHT, linewidth=0.5, zorder=0)
            ax.text(-0.04, y, label, transform=ax.get_yaxis_transform(), ha="right", va="center", fontweight="bold")
            continue
        ax.text(-0.04, y, label, transform=ax.get_yaxis_transform(), ha="right", va="center")
        if origin not in trend.index:
            continue
        r = trend.loc[origin]
        color = GROUP_COLORS[group]
        ax.plot([r.lo * 100, r.hi * 100], [y, y], color=color, linewidth=0.9)
        ax.plot(r.approved_share * 100, y, "o", markersize=4, color=color, markeredgewidth=0.8)
        ax.text(41, y, f"{int(r.approved)} of {int(r.targets)}", va="center", fontsize=journal.FLOOR)
        values.append({"origin": origin, "targets": int(r.targets), "approved": int(r.approved),
                       "share": r.approved_share, "lo": r.lo, "hi": r.hi})
    ax.set_ylim(rows[-1][0] - 0.7, 0.7)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.set_xlim(0, 40)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel(f"Targets new to a disease with an approved drug for it within {years} years")
    return pd.DataFrame(values)


def cumulative_panel(ax) -> pd.DataFrame:
    """Targets new to a disease that entered Phase 2 or 3, summed from 2008 to each year of first entry, one line per
    heading of ORIGIN_ROWS in its colour, human genetics drawn apart from the rest of its heading, each line labelled
    at its end with its total (report.target_origin origin_trend_by_year.csv)."""
    t = pd.read_csv(os.path.join(OUT, "target_origin", "origin_trend_by_year.csv"))
    t = t[t.origin.ne("curated_pathway")]  # left out of Fig. 2a-b too
    heading = {o: title for title, origins in ORIGIN_ROWS for o in origins}
    causal = ORIGIN_ROWS[0][0]
    others = "Tumour genetics or clinical observation"
    t["heading"] = t.origin.map(heading).fillna(ORIGIN_ROWS[-1][0]).replace({causal: others})
    t.loc[t.origin.eq("human_genetics"), "heading"] = "Human genetics"
    styles = {**{title: (GROUP_COLORS[title], "-") for title, _ in ORIGIN_ROWS},
              "Human genetics": (journal.BLACK, "-"), others: (journal.BLACK, (0, (3, 1.5)))}
    by = t.pivot_table(index="year", columns="heading", values="targets", aggfunc="sum").fillna(0).cumsum()
    order = ["Human genetics", others, *(title for title, _ in ORIGIN_ROWS[1:])]
    ends = []
    for title in order:
        color, dash = styles[title]
        ax.plot(by.index, by[title], color=color, linestyle=dash, linewidth=1.2 if title == "Human genetics" else 1.0)
        ends.append([float(by[title].iloc[-1]), title, color])
    # labels at the right end, nudged apart so none overlap
    ends.sort()
    gap = by.to_numpy().max() * 0.055
    for k in range(1, len(ends)):
        ends[k][0] = max(ends[k][0], ends[k - 1][0] + gap)
    last = by.index[-1]
    for (y, title, color), total in zip(ends, [by[e[1]].iloc[-1] for e in ends]):
        ax.text(last + 0.25, y, f"{title} ({int(total)})", va="center", fontsize=journal.FLOOR, color=journal.INK)
        ax.plot([last + 0.05, last + 0.2], [by[title].iloc[-1], y], color=color, linewidth=0.5)
    ax.set_xlim(by.index[0] - 0.3, last + 0.2)
    ax.set_ylim(0, max(e[0] for e in ends) * 1.05)
    ax.set_xticks(list(by.index)[::2], [str(y) for y in list(by.index)[::2]])
    ax.set_xlabel("Year of first Phase 2 or 3 entry")
    ax.set_ylabel("New targets, cumulative")
    return by.reset_index().melt(id_vars="year", var_name="heading", value_name="cumulative_targets")


@styled
def fig2():
    """Where targets came from and how they fared: (a, b) one row per origin across aligned columns (origin_columns),
    (c) cumulative new targets by year (cumulative_panel)."""
    fig = main_figure(143)
    a, b = (place(fig, left, 4, width, 63) for left, width in ((49, 49), (113, 60)))
    c = place(fig, 15, 85, 106, 48)
    parts = {"a-b": origin_columns(a, b), "c": cumulative_panel(c)}
    journal.letters(fig, {"a": a, "b": b, "c": c})
    save(fig, 2, parts)


# Fig. 3 ------------------------------------------------------------------------------------------------------------

# Evidence at clinical entry (report.evidence_analysis lines.csv column), grouped as the origins are in Fig. 2a
ENTRY_GROUPS = [
    ("Tests causation in people", [("g3", "Human genetics, any"), ("tier_rare_only", "Rare variants only"),
                                   ("tier_common_only", "Common variants only (GWAS)"), ("somatic", "Tumour driver gene (cancer)"),
                                   ("clinical_observation", "Clinical observation, such as a side effect"),
                                   ("validated_at_entry", "Drug approved for this or a close disease")]),
    ("Shows association in patients", [("observational_biomarker", "Blood or imaging marker"),
                                       ("tl_protein", "Protein changed in diseased tissue"),
                                       ("expression", "RNA change in diseased tissue"),
                                       ("expression_up", "RNA higher in disease"),
                                       ("expression_down", "RNA lower in disease only")]),
    ("Perturbs the target outside the patient", [("primary_cell_perturbation", "Primary human cells"),
                                                 ("tl_cell_line", "Established cell lines"),
                                                 ("cell_dependency", "Cancer cell lines depend on it (cancer)")]),
    ("Tests it in another species", [("mouse_genetics", "Mouse genetics with the disease"),
                                     ("tl_genetic_model", "Knockout or transgene alters a disease model"),
                                     ("tl_pharmacology_other", "Another agent improved an animal model"),
                                     ("lit_animal_disease", "Drug improved an animal model"),
                                     ("lit_animal_healthy", "Exposure measured in healthy animals")]),
    ("The drug itself", [("area_measured", "Binding measured before entry"),
                         ("potent_100nm", "Binds its target at 100 nM or better"),
                         ("potent_10nm", "Binds its target at 10 nM or better"),
                         ("selective", "At least 10-fold selective (small molecules)"),
                         ("drug_like", "Drug-like chemistry"),
                         ("approved_unrelated_only", "Drug approved only for unrelated diseases")]),
    ("Target safety risk", [("liability", "Any standard safety flag"),
                            ("constrained", "Intolerant of loss of function (today)"),
                            ("ko_lethal", "Knockout mouse dies before weaning (today)")]),
]
ENTRY_LIM = (0.4, 4)


def entry_evidence_panel(ax) -> pd.DataFrame:
    """Relative likelihood of approval for programs with each kind of evidence in the year before entry against
    programs without it, with 95% intervals from resampling sets of primary targets (report.evidence_analysis
    lines.csv rs_rs), in its group's colour (GROUP_COLORS; the drug's own properties neutral), filled where the
    interval excludes 1 as in Fig. 2b. Evidence found by the literature screens is drawn as an open square at its
    estimate corrected for the screens' recall and precision (rs_corr), the descriptive reading the text reports."""
    t = pd.read_csv(os.path.join(OUT, "evidence_analysis", "lines.csv")).drop_duplicates("column").set_index("column")
    lim = np.log2(ENTRY_LIM)
    y, ticks, labels, bold, values = 0.0, [], [], [], []
    for title, rows in ENTRY_GROUPS:
        if ticks:
            ax.axhline(y + 0.65, color=journal.LIGHT, linewidth=0.5, zorder=0)
        ticks.append(y)
        labels.append(title)
        bold.append(True)
        y -= 1
        for column, label in rows:
            r = t.loc[column]
            desc = pd.notna(r.rs_corr)
            v, lo, hi = (r.rs_corr, r.rs_corr_lo, r.rs_corr_hi) if desc else (r.rs_rs, r.rs_rs_lo, r.rs_rs_hi)
            clear = lo > 1 or hi < 1
            color = GROUP_COLORS.get(title, journal.MID)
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


def atlas_module(name: str):
    """A module of analyses/model-system-atlas/lessons, which is not a package."""
    spec = importlib.util.spec_from_file_location(f"atlas_{name}", os.path.join(figures.ATLAS, f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def family_names() -> dict[str, str]:
    """Each atlas model family's short name (analyses/model-system-atlas/lessons/families.py FAMILIES)."""
    return {f: names[1] for f, names in atlas_module("families").FAMILIES.items()}


# Plain names for the model families whose atlas short names are jargon
FAMILY_LABELS = {"cell_line_viral": "Viral replicon or infected culture", "cell_line_cancer": "Cancer cell line",
                 "target_lof_genetics": "People lacking a working copy of the target",
                 "pharmacogenetic_stratification": "Patients grouped by genotype",
                 "cross_indication": "The drug's effect in another disease",
                 "pharmacological_challenge_human": "Drug challenge in people",
                 "organ_pharmacology_animal": "Evoked organ response in animals",
                 "gemm_tumour": "Engineered mouse tumour",
                 "infected_or_chimeric_liver": "Infected or human-liver animal",
                 "biochemical_assay": "Biochemical or binding assay"}


def held_rate(g: pd.DataFrame, rng) -> tuple[int, int, float, float]:
    """Predictions that held and compared in g (columns slug, held), with a 95% interval from resampling
    disease-mechanism pairs (slugs), as figures.kind_rates does."""
    by = g.groupby("slug").held.agg(["sum", "size"])
    draws = rng.integers(0, len(by), size=(figures.ATLAS_BOOT, len(by)))
    share = by["sum"].to_numpy()[draws].sum(axis=1) / by["size"].to_numpy()[draws].sum(axis=1)
    return int(g.held.sum()), len(g), float(np.quantile(share, 0.025)), float(np.quantile(share, 0.975))


def efficacy_tracks() -> pd.DataFrame:
    """Compared atlas efficacy predictions that the drug would work (lessons families.csv), one row per model, with its
    kind (figures.ATLAS_KIND) and whether it held."""
    f = pd.read_csv(os.path.join(figures.ATLAS, "families.csv"))
    f = f[f.question.eq("efficacy") & f.final.isin(["same", "contra"]) & f.pred.eq("yes")]
    return f.assign(kind=f.family.map(figures.ATLAS_KIND), held=f.final.eq("same"))


def fig3_predictions() -> pd.DataFrame:
    """The predictions Fig. 3 draws: efficacy_tracks in the kinds of Fig. 2 with at least figures.MIN_KIND_TRACKS of
    them, with the disease area of the atlas tile (glance.csv area)."""
    kinds = figures.kind_rates()
    shown = set(kinds[kinds.n.ge(figures.MIN_KIND_TRACKS)].index) & {o for _, origins in ORIGIN_ROWS for o in origins}
    f = efficacy_tracks()
    area = pd.read_csv(figures.GLANCE)[["slug", "area"]].drop_duplicates()
    return f[f.kind.isin(shown)].merge(area, on="slug", how="left")


# Each atlas model's disease content and endpoint match (report.model_fidelity, by the pre-specified rubric
# report/audits/model_fidelity_rubric.md), and the headings Fig. 3a groups the predictions under, in order
FIDELITY_LABELS = os.path.join(frame.REPO, "report", "audits", "model_fidelity_labels.csv")
# Fig. 3's rows: (title, examples, disease_content levels of the rubric pooled into it, bar shade, subgroups), each
# subgroup (title, examples, levels); a group with subgroups lists its model families under each subgroup. The
# rubric's induced-disease and healthy-system levels pool as one group; report.model_fidelity keeps all four
FIG3_GROUPS = [("Driven by the disease's cause", "", ("patients_disease", "engineered_cause"), journal.MID,
                [("The patients' own disease", "patient cells and tumours, people with the disease",
                  ("patients_disease",)),
                 ("The cause put into a model", "tumour driver mutations, human disease mutations, viral replicons or infections",
                  ("engineered_cause",))]),
               ("Driven by another trigger", "collagen, bleomycin, high-fat diet, allergen, scopolamine",
                ("provoked_disease", "healthy_system_symptom"), journal.NEUTRAL, [])]
FIG3_UNDRAWN_FAMILIES = {"target_knockout"}  # counted in their group's total, not drawn as a row
# The atlas cell-line family split for Fig. 3 by what the cells carry, by model_id (the rest stay "cell_line_assay")
CELL_LINE_ROWS = {**{m: "cell_line_viral" for m in (
                      "hcv-replicon-huh7", "hcv-gt1-replicon", "hiv-insti-resistant-mutant-phenotype",
                      "hiv-gag-polymorph-cell-panel", "hiv-nrti-cell-culture-panel")},
                  **{m: "cell_line_cancer" for m in (
                      "breast-cell-line-panel", "breast-line-panel-pik3ca-genotype",
                      "double-pik3ca-cis-mutant-isogenic-cells", "gastric-cell-lines-atm-low",
                      "cell-line-panel-ras-genotype", "r1507-nsclc-cell-line-panel",
                      "her2-ex20-mutant-cells-dacomitinib", "bb2121-bcma-density-cell-panel",
                      "hrr-gene-panel-cell-screen")}}
KIND_LEGEND = {"Tests causation in people": "In people", "Perturbs the target outside the patient": "In cells",
               "Tests it in another species": "In animals"}
CARRIES = ("patients_disease", "engineered_cause")  # the levels whose model holds the disease or its cause
# extended_model_fidelity's strata: the broad groups of Fig. 2's kinds and the disease areas of the atlas glance (area of each tile),
# the areas not named pooled as the rest
FIG3_KINDS = [("People", ("human_genetics", "clinical_observation")),
              ("Cells", ("human_cell_perturbation", "cell_line_perturbation")),
              ("Animals", ("mouse_genetics", "animal_model_pharmacology"))]
FIG3_AREAS = [("Oncology", ("oncology",)),
              ("Immunology and inflammation", ("autoimmune", "respiratory", "allergy", "gastroenterology")),
              ("Neuroscience", ("neurology", "psychiatry")),
              ("Every other area", None)]
MIN_FIG3_DOT = 8  # predictions each dot of an extended_model_fidelity row needs for the row to be drawn
MIN_FAMILY_ROW = 8  # predictions a model family needs under a heading of Fig. 3 for a row of its own


def fidelity_predictions() -> pd.DataFrame:
    """fig3_predictions with each model's final disease_content."""
    lab = pd.read_csv(FIDELITY_LABELS)[["slug", "model_id", "disease_content", "endpoint_match"]]
    f = fig3_predictions().merge(lab, on=["slug", "model_id"], how="left", validate="many_to_one")
    if f.disease_content.isna().any():
        raise ValueError("a Fig. 3 prediction's model has no fidelity label")
    return f


def axis_share(ax, label: str = "Positive efficacy predictions that held in patients") -> None:
    ax.set_xlim(0, 100)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel(label)
    bare_y(ax)


def carries_dumbbells(ax) -> pd.DataFrame:
    """Within each broad kind (FIG3_KINDS) and disease area (FIG3_AREAS), the share held for models that carry the
    disease or its cause (CARRIES, filled) against provoked or healthy-system models (open), joined by a line; a dot
    with fewer than MIN_FIG3_DOT predictions leaves its row out, recorded in the values as not drawn."""
    f = fidelity_predictions()
    f = f.assign(carries=f.disease_content.isin(CARRIES))
    named = {a for _, areas in FIG3_AREAS if areas for a in areas}
    strata = [("By kind of evidence", [(t, f.kind.isin(kinds)) for t, kinds in FIG3_KINDS]),
              ("By disease area", [(t, f.area.isin(areas) if areas else ~f.area.isin(named))
                                   for t, areas in FIG3_AREAS])]
    values, ticks, labels, y = [], [], [], 0.0
    for heading, rows in strata:
        ax.text(-0.02, y, heading, transform=ax.get_yaxis_transform(), ha="right", va="center", fontweight="bold")
        y -= 1
        for title, mask in rows:
            g = f[mask]
            dots, text = {}, []
            for carries, name in ((True, "driven by the disease's cause"), (False, "driven by another trigger")):
                h = g[g.carries.eq(carries)]
                k, n = int(h.held.sum()), len(h)
                shown = n >= MIN_FIG3_DOT
                if shown:
                    dots[carries] = k / n * 100
                text.append(f"{k} of {n}" if shown else "–")
                values.append({"stratum": heading, "row": title, "group": name, "held": k, "predictions": n,
                               "share": k / n if n else float("nan"), "drawn": shown})
            if len(dots) < 2:  # a row with one dot compares nothing; its counts stay in the values as not drawn
                for v in values[-2:]:
                    v["drawn"] = False
                continue
            ax.plot([dots[True], dots[False]], [y, y], color=journal.MID, linewidth=0.75, zorder=1)
            for carries, x in dots.items():
                ax.plot(x, y, "o", markersize=4, color=journal.INK, markeredgewidth=0.8,
                        markerfacecolor=journal.INK if carries else "white", zorder=3, clip_on=False)
            ax.text(103, y, " vs ".join(text), va="center", fontsize=journal.FLOOR, clip_on=False)
            ticks.append(y)
            labels.append(title)
            y -= 1
        y -= 0.4
    ax.set_yticks(ticks, labels)
    ax.set_ylim(y + 0.6, 0.6)
    axis_share(ax)
    handles = [matplotlib.lines.Line2D([], [], marker="o", linestyle="", color=journal.INK, markersize=4,
                                       markerfacecolor=fill, markeredgewidth=0.8, label=label)
               for fill, label in ((journal.INK, "Driven by the disease's cause"),
                                   ("white", "Driven by another trigger"))]
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=journal.FLOOR,
              handletextpad=0.2, borderaxespad=0.2)
    return pd.DataFrame(values)


def content_family_panel(ax) -> pd.DataFrame:
    """Each group of FIG3_GROUPS as a bar of the share of Fig. 3's positive predictions that held, with its subgroups
    as narrower bars beneath it, and under each subgroup (or the group, where it has none) each model family with at
    least MIN_FAMILY_ROW of its predictions as a dot in its kind's colour of Fig. 2, highest share first; the
    cell-line family split by CELL_LINE_ROWS, FIG3_UNDRAWN_FAMILIES left out. 95% intervals from resampling
    disease-mechanism pairs (held_rate)."""
    f = fidelity_predictions()
    f = f.assign(row=[CELL_LINE_ROWS.get(m, fam) if fam == "cell_line_assay" else fam
                      for fam, m in zip(f.family, f.model_id)])
    rng = np.random.default_rng(figures.ATLAS_SEED)
    names = {**family_names(), **FAMILY_LABELS}
    group_of = {o: title for title, origins in ORIGIN_ROWS for o in origins}
    values, labels, y = [], [], 0.0

    def bar(title, examples, levels, shade, height, indent):
        nonlocal y
        g = f[f.disease_content.isin(levels)]
        k, n, lo, hi = held_rate(g, rng)
        ax.barh(y, k / n * 100, height=height, color=shade, linewidth=0)
        ax.errorbar(k / n * 100, y, xerr=[[(k / n - lo) * 100], [(hi - k / n) * 100]], fmt="none",
                    ecolor=journal.INK, elinewidth=0.4, capsize=1.5, capthick=0.4)
        ax.text(103, y, f"{k} of {n}", va="center", fontsize=journal.FLOOR, clip_on=False)
        size = journal.BASE if not indent else journal.FLOOR + 0.5
        labels.append((y + (0.18 if examples else 0), title, -0.02 - indent, size, "bold", "normal"))
        if examples:
            labels.append((y - 0.3, examples, -0.02 - indent, journal.FLOOR, "normal", "italic"))
        values.append({"level": "subgroup" if indent else "group", "group": title,
                       "disease_content": "+".join(levels), "family": "", "kind_group": "", "held": k,
                       "predictions": n, "lo": lo, "hi": hi})
        y -= 1.2 if examples else 1
        return g

    def families(g, group, indent):
        nonlocal y
        fams = [(h.held.mean(), len(h), fam, h) for fam, h in g.groupby("row")
                if len(h) >= MIN_FAMILY_ROW and fam not in FIG3_UNDRAWN_FAMILIES]
        for _, _, fam, h in sorted(fams, key=lambda x: (-x[0], -x[1])):
            k, n, lo, hi = held_rate(h, rng)
            kind = group_of[h.kind.iloc[0]]
            ax.plot([lo * 100, hi * 100], [y, y], color=GROUP_COLORS[kind], linewidth=0.75)
            ax.plot(k / n * 100, y, "o", markersize=3.5, color=GROUP_COLORS[kind], zorder=3, clip_on=False)
            ax.text(103, y, f"{k} of {n}", va="center", fontsize=journal.FLOOR, clip_on=False)
            labels.append((y, names.get(fam, fam), -0.07 - indent, journal.FLOOR, "normal", "normal"))
            values.append({"level": "family", "group": group, "disease_content": "", "family": fam,
                           "kind_group": kind, "held": k, "predictions": n, "lo": lo, "hi": hi})
            y -= 1

    for i, (title, examples, levels, shade, subgroups) in enumerate(FIG3_GROUPS):
        if i:
            ax.axhline(y + 0.55, color=journal.LIGHT, linewidth=0.5, zorder=0)
            y -= 0.2
        g = bar(title, examples, levels, shade, 0.75, 0)
        for sub, sub_examples, sub_levels in subgroups:
            y -= 0.35
            families(bar(sub, sub_examples, sub_levels, shade, 0.4, 0.06), sub, 0.06)
            y -= 0.3
        if not subgroups:
            families(g, title, 0)
        y -= 0.3
    for yy, text, x, size, weight, slant in labels:
        ax.text(x, yy, text, transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=size,
                fontweight=weight, fontstyle=slant)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.set_ylim(y + 0.6, 0.6)
    ax.set_xlim(0, 100)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_xlabel("Positive efficacy predictions that held in patients")
    shown = {v["kind_group"] for v in values}
    handles = [matplotlib.patches.Patch(color=journal.MID, linewidth=0, label="Group total")]
    handles += [matplotlib.lines.Line2D([], [], marker="o", linestyle="", color=GROUP_COLORS[t], markersize=3.5,
                                        label=KIND_LEGEND[t]) for t, _ in ORIGIN_ROWS if t in shown]
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=4, fontsize=journal.FLOOR,
              handletextpad=0.3, borderaxespad=0.2)
    return pd.DataFrame(values)


@styled
def fig3():
    """What model systems predicted: the share of positive efficacy predictions that held by how much of the
    patients' disease the model contains, each group's model families beneath it (content_family_panel)."""
    fig = main_figure(125)
    ax = fig.add_axes((0.46, 0.09, 0.44, 0.80))
    journal.save(fig, os.path.join(PAPER, "fig3"), content_family_panel(ax))


# The disease landscape and what approved drugs reach (Extended Data Figs 7c, 9a and 10) ---------------------------

# The four groups of disease classes by the step that limits progress: (name, colour, classes of figures.CLASS_NAMES)
BOTTLENECKS = [
    ("Inherited, gene not yet found", journal.GREEN, ("mendelian_gene_unknown",)),
    ("Target known", journal.ORANGE, ("monogenic", "mendelian_heterogeneous", "chromosomal")),
    ("Choosing the target is the limit", journal.VERMILION, ("complex_with_monogenic_forms", "complex", "acquired")),
    ("Target in a tumour or pathogen: resistance (cancer) or access (infection)", journal.PURPLE, ("cancer", "infectious")),
]


# Short names of the limiting steps for headings; every class's row label is its figures.CLASS_NAMES name
STEP_NAMES = {"Inherited, gene not yet found": "The cause", "Target known": "Target known",
              "Choosing the target is the limit": "Choosing the target",
              "Target in a tumour or pathogen: resistance (cancer) or access (infection)": "Target in a tumour or pathogen"}


def landscape_status() -> pd.DataFrame:
    """Distinct diseases (report.disease_landscape terms.csv) and DALYs (report.disease_burden status.csv) of every
    class and status."""
    t = pd.read_csv(os.path.join(OUT, "disease_landscape", "terms.csv"))
    counts = t[t.distinct].groupby(["genetics", "family_status"]).size().rename("diseases").reset_index()
    st = pd.read_csv(os.path.join(OUT, "disease_burden", "status.csv")).drop(columns="diseases")
    return st.merge(counts, on=["genetics", "family_status"], how="outer").fillna(0)


def tried_label(by: pd.DataFrame) -> str:
    """The share of a class's distinct diseases ever tested, to one decimal below 10%, so that classes whose bars are
    all but wholly untested still differ in print."""
    share = 1 - by.diseases.get("never_tried", 0) / by.diseases.sum()
    return f" · {share:.1%} tried" if share < 0.1 else f" · {share:.0%} tried"


def remaining_panel(a, b) -> pd.DataFrame:
    """Every class of disease as a row under the BOTTLENECKS group that limits it, groups and the classes within them
    in order of burden: its distinct human diseases (a) and the DALYs placed on them (b), each bar split by how far
    drugs have got (figures.MAP_STATUS), with the total at right and, for diseases, the share ever tested
    (landscape_status)."""
    st = landscape_status()
    burden = st.groupby("genetics").dalys.sum()
    groups = sorted(BOTTLENECKS, key=lambda g: -burden.reindex(list(g[2])).sum())
    values, ticks, labels, y = [], [], [], 0.0
    for name, _, gs in groups:
        a.text(-0.02, y, STEP_NAMES[name], transform=a.get_yaxis_transform(), ha="right", va="center",
               fontweight="bold")
        y -= 1
        for g in sorted(gs, key=lambda g: -burden.get(g, 0)):
            by = st[st.genetics.eq(g)].groupby("family_status")[["diseases", "dalys"]].sum()
            for ax, col, scale, floor, pad in ((a, "diseases", 1, 400, 70), (b, "dalys", 1e6, 60, 12)):
                total, left = float(by[col].sum()) / scale, 0.0
                for label, statuses, color in figures.MAP_STATUS:
                    w = float(by.reindex(list(statuses))[col].fillna(0).sum()) / scale
                    ax.barh(y, w, left=left, height=0.7, color=color, linewidth=0)
                    if w >= floor and w / total >= 0.15:
                        ax.text(left + w / 2, y, f"{w / total:.0%}", ha="center", va="center", fontsize=journal.FLOOR,
                                color="white" if color == journal.BLUE else journal.INK)
                    values.append({"group": STEP_NAMES[name], "class": g, "measure": col, "status": label, "value": w})
                    left += w
                ax.text(left + pad, y, f"{total:,.0f}" + (tried_label(by) if col == "diseases" else ""), va="center",
                        fontsize=journal.FLOOR)
            ticks.append(y)
            labels.append(figures.CLASS_NAMES[g])
            y -= 1
        y -= 0.4
    a.set_yticks(ticks, labels)
    a.set_ylim(y + 0.6, 0.7)
    a.set_xlim(0, 7600)
    b.set_xlim(0, 860)
    a.set_xlabel("Distinct diseases")
    journal.counts(a.xaxis)
    b.set_xlabel("Disease burden, million DALYs (2023)")
    for ax in (a, b):
        bare_y(ax)
    a.legend(handles=[matplotlib.patches.Patch(color=c, label=lab) for lab, _, c in figures.MAP_STATUS],
             loc="upper left", bbox_to_anchor=(0, -0.1), ncols=4, fontsize=journal.FLOOR, handlelength=1.0)
    return pd.DataFrame(values)


def table1() -> None:
    """Table 1: every group of BOTTLENECKS and each of its classes, by distinct diseases, the share ever tested, DALYs and
    their share of all burden, and the shares of the group's burden never tested and with an approved drug (the
    sources of remaining_panel), written as source data."""
    st = landscape_status()
    total = st.dalys.sum()
    rows = []
    for name, _, gs in BOTTLENECKS:
        for label, classes in ((name, gs), *((g, (g,)) for g in gs if len(gs) > 1)):
            by = st[st.genetics.isin(classes)].groupby("family_status")[["diseases", "dalys"]].sum()
            d, y = by.diseases.sum(), by.dalys.sum()
            rows.append({"group": name, "row": label, "diseases": int(d),
                         "tested": int(d - by.diseases.get("never_tried", 0)),
                         "dalys_million": y / 1e6, "share_of_burden": y / total,
                         "burden_never_tested": by.dalys.get("never_tried", 0) / y,
                         "burden_with_approved_drug": (by.dalys.get("approved", 0) + by.dalys.get("solved", 0)) / y})
    pd.DataFrame(rows).to_csv(os.path.join(PAPER, "table1.values.csv"), index=False)


# Therapy types shown in Extended Data Fig. 8d-e, with at least this many programs started 2008-2019
MIN_THERAPY_PROGRAMS = 10
PHASE_SHADES = [("Phase 1", journal.LIGHT), ("Phase 2", journal.NEUTRAL), ("Phase 3", journal.SKY),
                ("Approved", journal.BLUE)]


# Extended Data Fig. 7c: burden bands of a distinct disease (report.druggability burden.csv dalys), upper edges
NEED_BANDS = [(1e3, "Under\n1,000"), (1e4, "1,000–\n10,000"), (1e5, "10,000–\n100,000"), (1e6, "100,000–\n1 million"),
              (np.inf, "1 million\nor more")]


def share_label(p: float) -> str:
    return f"{p:.0%}" if p >= 0.1 else f"{p:.1%}"


def tried_bar(ax, x: float, d: pd.DataFrame, color, width: float, label: str | None = None) -> dict:
    """One bar of the share of diseases d ever tried at x, with its Wilson 95% interval and its share above."""
    from report.gene_discovery import wilson
    k, n = int(d.tried.sum()), len(d)
    lo, hi = wilson(k, n)
    ax.bar(x, k / n * 100, width=width, color=color, linewidth=0, label=label)
    ax.plot([x, x], [lo * 100, hi * 100], color=journal.INK, linewidth=0.5)
    ax.text(x, hi * 100 + 1.5, share_label(k / n), ha="center", fontsize=journal.FLOOR)
    return {"diseases": n, "tried": k}


def burden_tried_panel(ax) -> pd.DataFrame:
    """Every distinct disease with a burden placed (report/output/druggability burden.csv) by burden band
    (NEED_BANDS): the share ever tried in each band, with its Wilson 95% interval."""
    a = pd.read_csv(os.path.join(OUT, "druggability", "burden.csv"))
    a["band"] = pd.cut(a.dalys, [-np.inf] + [b for b, _ in NEED_BANDS], labels=False)
    rows, ticks = [], []
    for i, (_, name) in enumerate(NEED_BANDS):
        d = a[a.band.eq(i)]
        rows.append({"band": name.replace("\n", " "), **tried_bar(ax, i, d, journal.SKY, 0.7)})
        ticks.append(f"{name}\n({len(d):,})")
    ax.set_xticks(range(len(NEED_BANDS)), ticks)
    ax.tick_params(axis="x", length=0)
    ax.set_ylim(0, 100)
    ax.set_yticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.set_ylabel("Diseases ever tried")
    ax.set_xlabel("Disease burden per disease (DALYs, 2023; diseases)")
    return pd.DataFrame(rows)


# Extended Data Fig. 10b: the colour of a disease by its report.single_target outcome_50, or by why_not_one_drug where no drug reaches
# the goal: (keys, legend label, colour)
GOAL_COLORS = [(("solved_by_one_drug",), "One drug reaches the goal", journal.BLUE),
               (("solved_by_stacking",), "Only a combination reaches the goal", journal.SKY),
               (("different_patients",), "Different patients need different targets", journal.ORANGE),
               (("several_targets",), "Each patient needs several targets", journal.PURPLE),
               (("cant_tell", "not_assessed"), "Reason not established", journal.MID)]
# Disease names too long for a row of Extended Data Fig. 10b
GOAL_NAMES = {"anti-neutrophil cytoplasmic antibody-associated vasculitis": "ANCA-associated vasculitis",
              "mature T-cell and NK-cell non-Hodgkin lymphoma": "Mature T-cell and NK-cell lymphoma",
              "chronic lymphocytic leukemia/small lymphocytic lymphoma": "Chronic lymphocytic leukemia"}


# The areas whose drugs act on a tumour or a pathogen: the last columns of Extended Data Fig. 10b, after every other
GOAL_INVADER_AREAS = ("oncology", "infectious_disease")
GOAL_COLUMNS = 3  # columns of disease rows in Extended Data Fig. 10b
# Extended Data Fig. 10a: the outcomes of report.single_target outcome_50, (key, legend label, colour)
SOLVED_FILLS = (("solved_by_one_drug", "One drug reaches the goal", journal.BLUE),
                ("solved_by_stacking", "Only a combination does", journal.SKY),
                ("unsolved_with_drugs", "No drug or combination does", journal.LIGHT))
AREA_NAMES = {"oncology": "Cancer"}


def area_name(area: str) -> str:
    return AREA_NAMES.get(area, area.replace("_", " ").capitalize())


def solved_by_area_panel(ax) -> pd.DataFrame:
    """Every disease judged solved or not (report.single_target universe.csv outcome_50), all together and then per
    disease area, split by whether one drug reaches the goal, only a combination does, or neither (SOLVED_FILLS), as
    shares of the row's diseases with the count solved written at right, the area with the largest share solved
    first."""
    u = pd.read_csv(os.path.join(OUT, "single_target", "universe.csv")).drop_duplicates("mondo_id")
    u = u[u.outcome_50.isin(figures.SUPPLY_OUTCOMES)]
    n = pd.crosstab(u.area, u.outcome_50).reindex(columns=[k for k, _, _ in SOLVED_FILLS], fill_value=0)
    n["total"] = n.sum(axis=1)
    n["solved"] = n.solved_by_one_drug + n.solved_by_stacking
    n = n.assign(share=n.solved / n.total).sort_values(["share", "total"], ascending=False).drop(columns="share")
    n = pd.concat([n.sum().to_frame("all").T, n])
    ys = [0.0] + [-i - 0.5 for i in range(1, len(n))]  # the areas sit apart from the total they divide
    left = np.zeros(len(n))
    for key, label, c in SOLVED_FILLS:
        w = (n[key] / n.total).to_numpy(dtype=float)
        ax.barh(ys, w, left=left, height=0.7, color=c, linewidth=0, label=label)
        if w[0] >= 0.15:
            ax.text(left[0] + w[0] / 2, 0, f"{w[0]:.0%}", ha="center", va="center", fontsize=journal.FLOOR,
                    color="white" if c == journal.BLUE else journal.INK)
        left += w
    for y, r in zip(ys, n.itertuples()):
        ax.text(1.03, y, f"{r.solved} of {r.total}", va="center", fontsize=journal.FLOOR)
    ax.set_yticks(ys, ["All judged diseases"] + [area_name(a) for a in n.index[1:]], fontsize=journal.FLOOR)
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.set_xlim(0, 1)
    ax.set_xticks([0, 0.5, 1], ["0%", "50%", "100%"])
    ax.set_ylim(min(ys) - 0.6, 0.6)
    ax.set_xlabel("Share of diseases")
    bare_y(ax)
    ax.legend(loc="lower left", bbox_to_anchor=(-0.02, 1.0), ncols=1, fontsize=journal.FLOOR, handlelength=1.2,
              handletextpad=0.5, borderaxespad=0.2)
    return n.rename_axis("area").reset_index()


def goal_rows(invader: bool) -> pd.DataFrame:
    """The diseases judged solved or not (report.single_target universe.csv outcome_50) that have approved drugs on
    three or more pathways and an estimate to draw: each with its best single drug among those labelled for it and
    that drug's effect (best_labelled_drug; the best single drug of any label where only that one reaches the goal)
    and, where a combination goes further than that drug, the combination's effect and drugs; areas with most
    diseases first, the unclassified last, and within an area the disease brought furthest first. Two diseases of an
    area read from the same result (the same drug and effect: a disease and a broader name for it) are one row, under
    the name with more drug programs. With invader the diseases of GOAL_INVADER_AREAS, otherwise those of every other
    area."""
    u = pd.read_csv(os.path.join(OUT, "single_target", "universe.csv"))
    u = u[u.outcome_50.isin(figures.SUPPLY_OUTCOMES) & u.tier.eq("three_or_more")].copy()
    e = pd.read_csv(os.path.join(OUT, "single_target", "estimates.csv")).drop_duplicates(["mondo_id", "regimen"])
    e = e.rename(columns={"regimen": "best_one_drug"})[["mondo_id", "best_one_drug", "drugs"]]
    u = u.merge(e, on=["mondo_id", "best_one_drug"], how="left")
    any_label = [" + ".join(json.loads(d.replace("'", '"'))) if isinstance(d, str) else "" for d in u.drugs]
    other = u.outcome_50.eq("solved_by_one_drug") & ~(u.best_labelled_effect >= SOLVED_AT)  # reached by a drug of another label
    u["single"] = u.best_one_drug_effect.where(other, u.best_labelled_effect)
    u["drug"] = pd.Series(any_label, index=u.index).where(other, u.best_labelled_drug.fillna(""))
    u["combination"] = u.stack_effect.where(u.stack_effect > u.single.fillna(0))
    several = u.stack_drugs.fillna("").str.split(" + ", regex=False)  # a combination of more than two is cut short
    u["drug"] = u.drug.where(u.single.notna(), [" + ".join(d) if len(d) <= 2 else f"{d[0]} + {len(d) - 1} others"
                                                for d in several])
    u = u[u.single.notna() | u.combination.notna()]
    u["key"] = u.why_not_one_drug.where(u.outcome_50.eq("unsolved_with_drugs"), u.outcome_50)
    u["furthest"] = u[["single", "combination"]].max(axis=1)
    u = u.sort_values("programs", ascending=False).drop_duplicates(["area", "drug", "single"])
    size = u.groupby("area").size()
    u["order"] = [(a == "other", -size[a], a) for a in u.area]
    u = u[u.area.isin(GOAL_INVADER_AREAS) == invader]
    return u.sort_values(["order", "furthest"], ascending=[True, False])


def goal_columns(t: pd.DataFrame, room: list[int]) -> list[list[tuple]]:
    """The diseases of t (goal_rows) as rows under a heading per area, (heading or None, disease or None), dealt in
    order into columns that hold room[i] rows each. An area is never cut: one that does not fit under the last starts
    the next column."""
    columns, i = [[] for _ in room], 0
    for area, g in t.groupby("area", sort=False):
        block = [(area_name(area), None), *((None, r) for r in g.itertuples())]
        while len(columns[i]) + len(block) > room[i]:
            i += 1
            if i == len(room):
                raise ValueError(f"no column has room for the {len(block)} rows of {area}")
        columns[i] += block
    return columns


def goal_panel(axes, room: list[int]) -> pd.DataFrame:
    """Every disease of goal_rows as a row under its area over the columns of rows axes (goal_columns, room[i] rows in
    axes[i]), the areas of GOAL_INVADER_AREAS in the last column and the others in the columns before it: how far its
    best single drug brings patients (filled dot) and, where a combination goes further, how far that goes (open dot),
    against the goal at SOLVED_AT, coloured by GOAL_COLORS. The drug or combination of each row is in the returned
    values, not drawn."""
    others, invaders = goal_rows(invader=False), goal_rows(invader=True)
    t = pd.concat([others, invaders], ignore_index=True)
    parts = goal_columns(others, room[:-1]) + goal_columns(invaders, room[-1:])
    color = {k: c for keys, _, c in GOAL_COLORS for k in keys}
    depth = max(room)
    for ax, part, rows in zip(axes, parts, room):
        ticks, labels = [], []
        first = depth - len(part)  # every column ends level with the others, whatever room it has left
        for y, (head, r) in enumerate(part, start=first):
            ticks.append(-y)
            labels.append(head or GOAL_NAMES.get(r.disease, r.disease[0].upper() + r.disease[1:]))
            if head:
                continue
            c = color[r.key]
            if not pd.isna(r.combination):
                ax.plot([r.single, r.combination], [-y, -y], color=c, linewidth=0.8, zorder=2)
                ax.plot(r.combination, -y, "o", markersize=3.2, markerfacecolor="white", markeredgecolor=c,
                        markeredgewidth=0.8, zorder=3, clip_on=False)
            if not pd.isna(r.single):
                ax.plot(r.single, -y, "o", markersize=3.4, color=c, markeredgewidth=0, zorder=4, clip_on=False)
        ax.set_yticks(ticks, labels, fontsize=journal.FLOOR)
        for tick, (head, _) in zip(ax.get_yticklabels(), part):
            tick.set_fontweight("bold" if head else "normal")
        ax.plot([SOLVED_AT] * 2, [-depth + 0.4, -first + 0.6], color=journal.INK, linewidth=0.5,
                linestyle=(0, (3, 2)), zorder=1)
        ax.set_xlim(0, 1)
        ax.set_xticks([0, 0.5, 1], ["0%", "50%", "100%"])
        ax.set_ylim(-depth + 0.4, -(depth - rows) + 0.6)
        bare_y(ax)
    return t[["area", "disease", "outcome_50", "why_not_one_drug", "drug", "single", "combination"]]


def goal_handles() -> list:
    """The legend entries of goal_panel: a filled dot per GOAL_COLORS colour, then the open dot of a combination."""
    handles = [matplotlib.lines.Line2D([], [], marker="o", linestyle="", markersize=3.4, color=c, markeredgewidth=0,
                                       label=label) for _, label, c in GOAL_COLORS]
    handles.append(matplotlib.lines.Line2D([], [], marker="o", linestyle="", markersize=3.2, markerfacecolor="white",
                                           markeredgecolor=journal.INK, markeredgewidth=0.8,
                                           label="Best combination, where it goes further than the best single drug"))
    return handles


# Extended Data ------------------------------------------------------------------------------------------------------

EXTENDED = "extended_data_fig"
EXTENDED_DEPTH = 175  # mm: the deepest an Extended Data figure can be and share its page with its legend


def therapy_panels(a, b) -> pd.DataFrame:
    """In inherited disease, (a) the share of industry programs started 2008-2019 that reached FDA approval, by
    therapy type, with Wilson 95% intervals, and (b) programs started from 2020 by the furthest phase reached
    (report.therapy_types by_type.csv), on the same rows; b shares a's y axis."""
    t = pd.read_csv(os.path.join(OUT, "therapy_types", "by_type.csv"))
    old = t[t.period.eq("2008-2019") & t.programs.ge(MIN_THERAPY_PROGRAMS) & t.therapy.ne("Other")]
    old = old.sort_values("approved_share", ascending=False)
    new_ = t[t.period.eq("2020-2026")].set_index("therapy")
    values = []
    for i, r in enumerate(old.itertuples()):
        a.plot([r.lo, r.hi], [-i, -i], color=journal.INK, linewidth=0.9)
        a.plot(r.approved_share, -i, "o", color=journal.INK, markersize=4)
        a.text(1.02, -i, f"{r.approved} of {r.programs}", va="center", fontsize=journal.FLOOR,
               transform=a.get_yaxis_transform())
        n = new_.loc[r.therapy] if r.therapy in new_.index else None
        counts = [0, 0, 0, 0] if n is None else [n.phase1, n.phase2, n.phase3 - n.approved, n.approved]
        left = 0
        for (label, color), c in zip(PHASE_SHADES, counts):
            b.barh(-i, c, left=left, height=0.62, color=color, linewidth=0)
            left += c
        b.text(left + 2, -i, f"{left:,.0f}", va="center", fontsize=journal.FLOOR)
        values.append({"therapy": r.therapy, "programs_2008_2019": r.programs, "approved": r.approved,
                       "share": r.approved_share, "lo": r.lo, "hi": r.hi, "programs_since_2020": left,
                       **{f"since_2020_{lab.lower().replace(' ', '_')}": c for (lab, _), c in zip(PHASE_SHADES, counts)}})
    a.set_yticks([-i for i in range(len(old))], list(old.therapy))
    a.set_xlim(0, 1)
    a.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
    a.set_xlabel("Programs started 2008–2019 that reached\nFDA approval (95% interval)")
    b.set_xlabel("Programs started since 2020,\nby furthest phase reached")
    for ax in (a, b):
        bare_y(ax)
    b.tick_params(axis="y", labelleft=False)
    b.set_xlim(0, max(values, key=lambda v: v["programs_since_2020"])["programs_since_2020"] * 1.15)
    b.legend(handles=[matplotlib.patches.Patch(color=c, label=lab) for lab, c in PHASE_SHADES], loc="upper left",
             ncols=4, fontsize=journal.FLOOR, handlelength=1.0, frameon=False)
    legend_below(b, 12)
    return pd.DataFrame(values)


# Extended Data Fig. 3b: the route whose entries are set against every other settled route's, the covariates of
# report.target_origin route_composition.csv under their headings (a covariate with one level named shows that level
# alone), and the share of either group's entries a disease area or modality needs for a row
COMPOSITION_ROUTE = "human_genetics"
COMPOSITION_ROWS = [("Disease area", "bio_area", None), ("Modality", "modality", None), ("Entry period", "era", None),
                    ("Phase", "phase", {"3": "Entered at Phase 3"}),
                    ("Drug", "novel", {"True": "Not yet FDA-approved at entry"})]
COMPOSITION_MIN_SHARE = 0.08


def composition_panel(ax) -> pd.DataFrame:
    """The share of the Phase 2 and 3 entries of COMPOSITION_ROUTE (filled) and of every other settled route (open) in
    each level of COMPOSITION_ROWS, joined by a line, both shares at right. Disease areas and modalities are those
    holding at least COMPOSITION_MIN_SHARE of either group, the area other left out, largest first."""
    t = pd.read_csv(route_file("route_composition"), dtype={"level": str})
    t = t[t.route.eq(COMPOSITION_ROUTE)]
    entries = t[t.covariate.eq("phase")].groupby("group").entries.sum()
    values, ticks, labels, y = [], [], [], 0.0
    for heading, covariate, named in COMPOSITION_ROWS:
        c = t[t.covariate.eq(covariate)].pivot(index="level", columns="group", values="share").fillna(0)
        if named:
            levels = list(named)
        elif covariate == "era":
            levels = sorted(c.index)
        else:
            c = c[c.max(axis=1).ge(COMPOSITION_MIN_SHARE)].drop("other", errors="ignore")
            levels = list(c.sum(axis=1).sort_values(ascending=False).index)
        ax.text(-0.02, y, heading, transform=ax.get_yaxis_transform(), ha="right", va="center", fontweight="bold")
        y -= 1
        for level in levels:
            route, others = c.loc[level, "route"] * 100, c.loc[level, "others"] * 100
            ax.plot([route, others], [y, y], color=journal.MID, linewidth=0.75, zorder=1)
            for x, fill in ((others, "white"), (route, journal.INK)):
                ax.plot(x, y, "o", markersize=4, color=journal.INK, markeredgewidth=0.8, markerfacecolor=fill,
                        zorder=3, clip_on=False)
            ax.text(103, y, f"{route:.0f}% vs {others:.0f}%", va="center", fontsize=journal.FLOOR, clip_on=False)
            ticks.append(y)
            labels.append((named or {}).get(level) or render.LEVEL_NAMES.get((covariate, level))
                          or (level if covariate == "era" else figures.stratum_name(level)))
            values += [{"covariate": covariate, "level": level, "group": g, "share": c.loc[level, g]}
                       for g in ("route", "others")]
            y -= 1
        y -= 0.4
    ax.set_yticks(ticks, labels)
    ax.set_ylim(y + 0.6, 0.6)
    axis_share(ax, "Share of Phase 2 and 3 entries")
    handles = [matplotlib.lines.Line2D([], [], marker="o", linestyle="", color=journal.INK, markersize=4,
                                       markerfacecolor=fill, markeredgewidth=0.8, label=label)
               for fill, label in ((journal.INK, f"Target first proposed from human genetics "
                                                 f"({int(entries['route']):,} entries)"),
                                   ("white", f"Every other settled route ({int(entries['others']):,})"))]
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=journal.FLOOR,
              handletextpad=0.2, borderaxespad=0.2)
    return pd.DataFrame(values)


@styled
def extended_data_fig1():
    """Likelihood of approval: (a) the share of programs advancing from each phase (phase_panel); the likelihood of
    approval from Phase 1 by (b) disease area, (c) modality and (d) disease class (figures.loa_panel)."""
    fig = new(128)
    columns = panels(fig, [["left", "right"]])
    a, b = columns["left"].subplots(2, 1, height_ratios=[5.5, 16])
    c, d = columns["right"].subplots(2, 1, height_ratios=[15, 8])
    parts = {"a": phase_panel(a), "b": figures.loa_panel(b, "area"), "c": figures.loa_panel(c, "modality"),
             "d": figures.loa_panel(d, "class")}
    journal.letters(fig, {"a": a, "b": b, "c": c, "d": d})
    save(fig, 1, parts, EXTENDED)


@styled
def extended_data_fig2():
    """Stop causes: (a) as registered and after tracing, per phase (figures.registered_vs_traced_panel); (b) every
    Phase 2 and 3 stop of each disease area by failure mode, in the segments of Fig. 1a (stops_panel)."""
    fig = new(170)
    a, b = fig.subplots(2, 1, height_ratios=[8, 15])
    parts = {"a": figures.registered_vs_traced_panel(a), "b": stops_panel(b, "area")}
    legend_below(a, 9)
    legend_below(b, 9)
    journal.letters(fig, {"a": a, "b": b})
    save(fig, 2, parts, EXTENDED)


@styled
def extended_data_fig3():
    """Origins: (a) six-year approval of targets new to a disease, by origin (six_year_column); (b) what the entries
    of human-genetics targets and of every other settled route are made of (composition_panel)."""
    fig = new(172)
    a, b = fig.subplots(2, 1, height_ratios=[19, 21])
    parts = {"a": six_year_column(a), "b": composition_panel(b)}
    journal.letters(fig, {"a": a, "b": b})
    save(fig, 3, parts, EXTENDED)


@styled
def extended_data_fig4():
    """Every kind of evidence at clinical entry (entry_evidence_panel)."""
    fig, ax = journal.figure("double", EXTENDED_DEPTH * journal.MM)
    save(fig, 4, {"a": entry_evidence_panel(ax)}, EXTENDED)


@styled
def extended_data_fig5():
    """The model-system atlas: (a) the efficacy headline of every disease-mechanism pair (figures.atlas_headline_panel,
    all pairs only); (b) models driven by the disease's cause against models driven by another trigger, within each
    kind of evidence and disease area where both have enough predictions (carries_dumbbells)."""
    fig = plt.figure(figsize=(journal.DOUBLE, 118 * journal.MM))
    a = fig.add_axes((0.12, 0.85, 0.78, 0.09))
    b = fig.add_axes((0.34, 0.10, 0.52, 0.42))
    parts = {"a": figures.atlas_headline_panel(a, by_outcome=False), "b": carries_dumbbells(b)}
    legend_below(a, 9)
    journal.letters(fig, {"a": a, "b": b})
    save(fig, 5, parts, EXTENDED)


@styled
def extended_data_fig6():
    """Engagement and safety predictions of the model-system atlas (analyses/model-system-atlas/lessons
    lessons_figure.py): (a) pairs whose engagement prediction held, by what became of efficacy (engagement_panel);
    (b) safety predictions that failed, by class of harm (safety_panel); (c) the share of safety predictions that
    held, by family of model system (forest)."""
    draw, lessons = atlas_module("lessons_figure"), atlas_module("lessons")
    misses = pd.read_csv(lessons.OUT["safety_misses"])
    harms = lessons.unique_harm_rows(misses)
    rates = pd.read_csv(lessons.OUT["family_rates"])
    fig = new(EXTENDED_DEPTH)
    p = panels(fig, [["a", "a"], ["b", "c"]], height_ratios=[19, 27], width_ratios=[1, 1.25])
    a, b, c = (p[k].subplots() for k in "abc")
    parts = {"a": draw.engagement_panel(a, pd.read_csv(lessons.OUT["engagement_summary"]),
                                        len(figures.efficacy_headlines())),
             "b": draw.safety_panel(b, harms, harms.model_id.nunique(), int(misses.type.ne("no_comparison").sum())),
             "c": draw.forest(c, rates[rates.q.eq("safety")], "Safety predictions that held in patients", gap=0.08)}
    c.tick_params(axis="y", pad=6)  # an open dot at 0% stays clear of its family's name
    legend_below(a, 9)
    b.set_xlabel(b.get_xlabel().replace(": ", ":\n"))
    journal.letters(fig, p)
    save(fig, 6, parts, EXTENDED)


def saved(step: str, name: str) -> pd.DataFrame:
    return pd.read_csv(os.path.join(OUT, step, name), low_memory=False)


# Extended Data Fig. 7a-b: the kinds of gene of report.druggability AXES drawn; disorder, expression level and breadth,
# and mutation tolerance are in the report's figure only
PAGE_AXES = ("family", "location", "pocket", "burden", "mechanism")


@styled
def extended_data_fig7():
    """Which targets and diseases programs pick: (a) the kinds of target drug programs pick and (b) what became of
    them (report.druggability panels, from its saved genes and programs), for the kinds of gene in PAGE_AXES so that
    the figure fits its page; (c) diseases tried by burden (burden_tried_panel)."""
    fig = plt.figure(figsize=(journal.DOUBLE, EXTENDED_DEPTH * journal.MM))  # axes placed by hand
    a = place(fig, 41, 2, 50, 106)
    b = place(fig, 99, 2, 68, 106, sharey=a)
    c = place(fig, 17, 131, 62, 28)
    ab = druggability.panels(a, b, saved("druggability", "genes.csv"), saved("druggability", "programs.csv"),
                             axes=[x for x in druggability.AXES if x[1] in PAGE_AXES])
    legend_below(b, 11)
    burden = burden_tried_panel(c)
    journal.letters(fig, {"a": a, "b": b, "c": c})
    journal.save(fig, os.path.join(PAPER, f"{EXTENDED}7"), pd.concat([ab, burden.assign(panel="c")], ignore_index=True))


@styled
def extended_data_fig8():
    """Modalities: (a-c) the modalities that reach each kind of target and how they changed
    (report.druggability modality_panels, from its saved drugs); (d, e) therapy types in inherited disease
    (therapy_panels)."""
    fig = plt.figure(figsize=(journal.DOUBLE, EXTENDED_DEPTH * journal.MM))
    a = fig.add_axes((0.22, 0.49, 0.27, 0.495))
    b = fig.add_axes((0.6, 0.77, 0.22, 0.215))
    c = fig.add_axes((0.6, 0.49, 0.22, 0.2))
    d = fig.add_axes((0.2, 0.115, 0.3, 0.2))
    e = fig.add_axes((0.6, 0.115, 0.3, 0.2), sharey=d)
    modalities = druggability.modality_panels(a, b, c, saved("druggability", "drugs.csv"))
    therapies = therapy_panels(d, e)
    journal.letters(fig, {"a": a, "b": b, "c": c, "d": d, "e": e})
    values = pd.concat([modalities, therapies.assign(panel="d-e")], ignore_index=True)
    journal.save(fig, os.path.join(PAPER, f"{EXTENDED}8"), values)


@styled
def extended_data_fig9():
    """The disease landscape: (a) every class of disease under the step that limits it, by distinct diseases and by
    burden, split by how far drugs have got (remaining_panel); (b) the share of each class's burden by how far drugs
    have got (figures.burden_status_panel); (c) the burden each route of target selection was tried in and led to
    approvals in (figures.burden_route_panel, without the evidence-available bars); (d) what the drug programs of each
    class act on (figures.target_role_panel)."""
    fig = new(EXTENDED_DEPTH)
    grid = fig.add_gridspec(4, 2, height_ratios=[14, 9.8, 8.6, 6.8], width_ratios=[73, 55])
    a1 = fig.add_subplot(grid[0, 0])
    a2 = fig.add_subplot(grid[0, 1], sharey=a1)
    b, c, d = (fig.add_subplot(grid[i, :]) for i in (1, 2, 3))
    parts = {"a": remaining_panel(a1, a2), "b": figures.burden_status_panel(b),
             "c": figures.burden_route_panel(c, available=False), "d": figures.target_role_panel(d)}
    legend_below(a1, 8)
    a2.tick_params(axis="y", labelleft=False)  # the rows are named once, left of a's first half
    legend_below(d, 9)
    journal.letters(fig, {"a": [a1, a2], "b": b, "c": c, "d": d})
    save(fig, 9, parts, EXTENDED)


@styled
def extended_data_fig10():
    """What approved drugs reach: (a) the diseases judged solved or not, all together and by disease area
    (solved_by_area_panel); (b) how far the best single drug and the best combination bring each disease that has
    drugs on three or more pathways, in every area (goal_panel)."""
    depth, foot, pitch, lefts = 170, 15, 2.16, (44, 105, 166)  # mm; pitch is a row of b, foot its axis and legend
    fig = plt.figure(figsize=(journal.DOUBLE, depth * journal.MM))  # axes placed by hand
    full = int((depth - foot) / pitch)
    room = [full - 26, full, full]  # the first column starts below a
    a = place(fig, 27, 10.5, 20, 38)
    axes = [place(fig, x, depth - foot - n * pitch, 13, n * pitch) for x, n in zip(lefts, room)]
    parts = {"a": solved_by_area_panel(a), "b": goal_panel(axes, room)}
    axes[1].set_xlabel("Patients brought to the treatment goal beyond the control arm, or events prevented")
    fig.legend(handles=goal_handles(), loc="lower center", bbox_to_anchor=(0.5, 0), ncols=3,  # under b's axis
               fontsize=journal.FLOOR, handletextpad=0.2, columnspacing=1.5, borderaxespad=0.2)
    journal.letters(fig, {"a": a, "b": axes[0]})
    save(fig, 10, parts, EXTENDED)


# Supplementary Tables 5 and 6: the routes of report.target_origin ROUTES and its outcomes by their names in the paper
ROUTE_NAMES = {"genetics": "Genetics, human or tumour", **figures.SHORT_NAMES}
OUTCOME_NAMES = {"approved": "FDA approval", "mode_not_causal": "Stop, target never validated in the disease"}
STRATA = (("route_contrasts_by_class", "Disease class"), ("route_contrasts_by_area", "Disease area"))


def route_rows(t: pd.DataFrame, adjusted: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The route ratios of t (report.target_origin route_contrasts columns) with an estimable or countable comparison,
    as the numbers (first) and as the cells of a table (second): events of entries on each side, the unadjusted risk
    ratio with its 95% range and, when adjusted, the adjusted ratio beside it, each with its p value."""
    t = t[t.exposed_entries.notna()]
    t = t.assign(route=t.route.map(ROUTE_NAMES), outcome=t.outcome.map(OUTCOME_NAMES))
    estimates = ["rr", "lo", "hi", "p"] + (["adj_rr", "adj_lo", "adj_hi", "adj_p"] if adjusted else [])
    counts = ["exposed_events", "exposed_entries", "reference_events", "reference_entries"]
    numbers = t[["outcome", "route", *counts, *estimates]].astype({c: int for c in counts})
    ratio = lambda r, k: (f"{r[k]:.2f} ({r[k.replace('rr', 'lo')]:.2f}–{r[k.replace('rr', 'hi')]:.2f})"
                          if pd.notna(r[k]) else "not estimated")
    cells = pd.DataFrame({
        "Outcome": numbers.outcome, "Route": numbers.route,
        "Route: events of entries": [f"{k:,} of {n:,}" for k, n in zip(numbers.exposed_events, numbers.exposed_entries)],
        "Other routes: events of entries": [f"{k:,} of {n:,}" for k, n in zip(numbers.reference_events,
                                                                            numbers.reference_entries)],
        "Unadjusted ratio (95% CI)": [ratio(r, "rr") for _, r in numbers.iterrows()],
        "P": [render.p_value(v) if pd.notna(v) else "" for v in numbers.p]})
    if adjusted:
        cells["Adjusted ratio (95% CI)"] = [ratio(r, "adj_rr") for _, r in numbers.iterrows()]
        cells["Adjusted P"] = [render.p_value(v) if pd.notna(v) else "" for v in numbers.adj_p]
    return numbers, cells


def write_table(name: str, title: str, numbers: pd.DataFrame, cells: pd.DataFrame) -> None:
    numbers.to_csv(os.path.join(PAPER, f"{name}.csv"), index=False)
    with open(os.path.join(PAPER, f"{name}.md"), "w") as f:
        f.write(f"{title}\n\n{render.table(cells)}\n")


def supplementary_table5() -> None:
    """Supplementary Table 5: each route's unadjusted and adjusted risk ratio of approval and of a stop on a target
    never validated in the disease, against every other settled route (route_file)."""
    t = pd.read_csv(route_file("route_contrasts"))
    t = t.assign(order=t.outcome.map(list(OUTCOME_NAMES).index)).sort_values("order", kind="stable")
    numbers, cells = route_rows(t, adjusted=True)
    write_table("supplementary_table5", "**Supplementary Table 5 | Route ratios, unadjusted and adjusted.** Risk "
                "ratios for Phase 2 and 3 entries whose target was first proposed by each route against entries of "
                "every other settled route, unadjusted (as in Fig. 2b) and adjusted for disease area, modality, entry "
                "period, phase and whether the drug was new.", numbers, cells)


def supplementary_table6() -> None:
    """Supplementary Table 6: each route's unadjusted risk ratio within each disease class and each disease area
    (route_file of route_contrasts_by_class and route_contrasts_by_area), classes in figures.CLASS_NAMES order and the
    other strata by entries."""
    numbers, cells = [], []
    for name, kind in STRATA:
        t = pd.read_csv(route_file(name))
        for stratum, g in sorted(t.groupby("stratum"), key=figures.stratum_order):
            g = g.assign(order=g.outcome.map(list(OUTCOME_NAMES).index)).sort_values("order", kind="stable")
            n, c = route_rows(g, adjusted=False)
            where = {"By": kind, "Stratum": figures.stratum_name(stratum),
                     "Entries in stratum": int(g.stratum_entries.iloc[0])}
            numbers.append(n.assign(by=kind, stratum=stratum, stratum_entries=where["Entries in stratum"]))
            for at, (column, value) in enumerate(where.items()):
                c.insert(at, column, f"{value:,}" if isinstance(value, int) else value)
            cells.append(c)
    numbers = pd.concat(numbers, ignore_index=True)
    lead = ["by", "stratum", "stratum_entries"]
    write_table("supplementary_table6", "**Supplementary Table 6 | Every origin, by disease class and disease area.** "
                "Unadjusted risk ratios for Phase 2 and 3 entries whose target was first proposed by each route "
                "against entries of every other settled route, within each disease class and each disease area; "
                "a ratio is not estimated where too few targets came from the route.",
                numbers[[*lead, *numbers.columns.drop(lead)]], pd.concat(cells, ignore_index=True))


# Supplementary Table 9: the disease classes pooled into each of its broad rows, and its column for an origin in no
# figures.FRAMEWORK_GROUPS group
BROAD_CLASSES = (("Monogenic and Mendelian", ("chromosomal", "mendelian_gene_unknown", "monogenic",
                                              "mendelian_heterogeneous")),
                 ("Complex and acquired", ("complex_with_monogenic_forms", "complex", "acquired")),
                 ("Cancer", ("cancer",)), ("Infectious disease", ("infectious",)),
                 (figures.STRATUM_NAMES["grouping"], ("grouping",)), ("Not classed", (target_origin.UNCLASSED,)))
OTHER_ORIGIN = "Other"


def supplementary_table9() -> None:
    """Supplementary Table 9: the targets first tested in Phase 2 or 3 in the window whose first evidence was found
    (report.target_origin origin_by_class.csv), by disease class and by what that evidence tests
    (figures.FRAMEWORK_GROUPS); each broad row of BROAD_CLASSES pools the classes listed under it, and a row
    with no targets is left out."""
    t = pd.read_csv(os.path.join(OUT, "target_origin", "origin_by_class.csv"))
    kind = {o: title for title, origins in figures.FRAMEWORK_GROUPS for o in origins}
    kinds = [title for title, _ in figures.FRAMEWORK_GROUPS] + [OTHER_ORIGIN]
    c = t.assign(kind=t.origin.map(kind).fillna(OTHER_ORIGIN)).pivot_table(
        index="genetics", columns="kind", values="targets", aggfunc="sum", fill_value=0).reindex(columns=kinds,
                                                                                               fill_value=0)
    rows = [("All diseases", list(c.index))]
    for broad, classes in BROAD_CLASSES:
        held = [g for g in classes if g in c.index]
        if held:
            rows.append((broad, held))
        if len(classes) > 1:
            rows += [(f"\u2003{figures.CLASS_NAMES[g]}", [g]) for g in held]
    numbers, cells = [], []
    for name, classes in rows:
        k = c.loc[classes].sum()
        n = int(k.sum())
        numbers += [{"disease_class": name.strip(), "evidence": title, "targets": int(k[title]), "class_targets": n,
                     "share": k[title] / n} for title in kinds]
        cells.append({"Disease class": name, "Targets": f"{n:,}",
                      **{title: f"{int(k[title]):,} ({k[title] / n:.0%})" for title in kinds}})
    write_table("supplementary_table9", "**Supplementary Table 9 | What first proposed each target, by disease "
                "class.** Targets first tested in a disease in a Phase 2 or 3 trial from 2008 to 2019 whose first "
                "evidence was found, by the class of the disease and by what that evidence tests about the link "
                "between target and disease, grouped as in Fig. 2. Cells give the number of targets and, in "
                "parentheses, their share of the row. Indented rows are the classes pooled in the row above them.",
                pd.DataFrame(numbers), pd.DataFrame(cells))


# How Supplementary Data 1 names an origin that is not settled (report.target_origin UNSETTLED)
UNSETTLED_NAMES = {"unclear": "Unclear", "disputed": "Unclear (the check of the source was disputed)",
                   "not_reached": "Unclear (the source could not be retrieved)"}


def supplementary_data1() -> None:
    """Supplementary Data 1: every traced pair of a target gene and a disease (report.target_origin pairs.csv), one
    row each under reader-facing headings, origins named as in Fig. 2."""
    p = pd.read_csv(os.path.join(OUT, "target_origin", "pairs.csv"))
    names = {**ROW_NAMES, "curated_pathway": "Pathway database", **UNSETTLED_NAMES}
    years = json.load(open(os.path.join(OUT, "target_origin", "numbers.json")))["trend"]["years"]
    yes_no = {True: "yes", False: "no", "True": "yes", "False": "no"}
    pd.DataFrame({
        "Gene": p.symbol, "Ensembl gene": p.ensembl_id, "Disease": p.disease, "MONDO disease": p.mondo_id,
        "First entry into Phase 2 or 3": p.first_entry,
        "First entered in 2008 to 2019 (the study's pairs)": p.in_window.map(yes_no),
        "Evidence that first proposed the target for the disease": p.origin.map(names),
        "Year of that evidence": p.origin_year.astype("Int64"),
        "How the source states it": p.grade, "Sources": p.sources, "Supporting quote": p.quote,
        "Drug on the target already approved for the disease at entry": p.validated_at_entry.map(yes_no),
        f"Drug on the target approved for the disease within {years} years of entry": p.approved_within_years.map(yes_no),
        "Drug group": p.group,
    }).to_csv(os.path.join(PAPER, "supplementary_data1.csv"), index=False)


def main():
    for draw in (fig1, fig2, fig3, table1, extended_data_fig1, extended_data_fig2, extended_data_fig3,
                 extended_data_fig4, extended_data_fig5, extended_data_fig6, extended_data_fig7, extended_data_fig8,
                 extended_data_fig9, extended_data_fig10, supplementary_table5, supplementary_table6,
                 supplementary_table9, supplementary_data1):
        draw()


if __name__ == "__main__":
    main()
