"""One style for every figure in the report and the atlas.

Nature's final-submission rules: 89 mm single or 183 mm double column, at most 247 mm tall; Helvetica or Arial;
text 5 to 7 pt (7 pt labels, 6 pt annotations); panel letters 8 pt bold, lower case and upright; lines 0.25 to 1 pt;
black text; no in-figure title or subtitle (the caption carries the message); top and right spines off; Okabe-Ito
colours; 300 dpi PNG, SVG with text as text, PDF with embedded editable fonts.
"""
from __future__ import annotations

import os

import matplotlib as mpl
import matplotlib.pyplot as plt

MM = 1 / 25.4
SINGLE, DOUBLE, MAX_HEIGHT = 89 * MM, 183 * MM, 247 * MM   # Nature Portfolio column widths and page height, inches
BASE, FLOOR, PANEL = 7, 6, 8                                # points: labels and ticks; annotations; panel letters

INK = "#000000"
# Okabe-Ito, colour-blind safe
BLACK, ORANGE, SKY, GREEN, YELLOW, BLUE, VERMILION, PURPLE = (
    "#000000", "#e69f00", "#56b4e9", "#009e73", "#f0e442", "#0072b2", "#d55e00", "#cc79a7")
NEUTRAL, LIGHT = "#bfbfbf", "#e6e6e6"                       # fills only, never text
ACCENT = BLUE
CAUSES = {"efficacy": VERMILION, "safety": ORANGE, "sponsor_decision": BLUE, "operational": SKY,
          "positive_not_advanced": PURPLE, "unknown": LIGHT}
EFFICACY_PARTS = {"not_engaged": "#8a3d00", "engaged_no_benefit": VERMILION, "trial_design": "#f2a56e",
                  "no_engagement_data": "#fbe0cc"}            # tints of one hue: lightness carries the order

RC = {
    "font.family": ["Helvetica", "Arial", "DejaVu Sans"], "font.size": BASE,
    "axes.labelsize": BASE, "axes.titlesize": BASE, "xtick.labelsize": BASE, "ytick.labelsize": BASE,
    "legend.fontsize": BASE, "legend.frameon": False,
    "text.color": INK, "axes.labelcolor": INK, "xtick.color": INK, "ytick.color": INK, "axes.edgecolor": INK,
    "axes.linewidth": 0.5, "xtick.major.width": 0.5, "ytick.major.width": 0.5,
    "xtick.major.size": 2.5, "ytick.major.size": 2.5, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": False, "lines.linewidth": 1.0, "patch.linewidth": 0.5, "hatch.linewidth": 0.75,
    "hatch.color": "white", "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
    "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": 300,
}


def apply() -> None:
    mpl.rcParams.update(RC)


def figure(width: str = "double", height: float | None = None, **kw):
    """A figure at one of the two column widths, drawn at final size; height in inches, capped at the page."""
    w = DOUBLE if width == "double" else SINGLE
    kw.setdefault("layout", "constrained")
    return plt.subplots(figsize=(w, min(height or 0.55 * w, MAX_HEIGHT)), **kw)


def panel(ax, letter: str, x: float = -0.02, y: float = 1.02) -> None:
    ax.text(x, y, letter, transform=ax.transAxes, fontsize=PANEL, fontweight="bold", ha="right", va="bottom", color=INK)


def save(fig, stem: str, values=None) -> None:
    """PNG for the doc, SVG and PDF as the editable copies, and the plotted values as CSV for the numbers diff.
    No dates or random ids are written, so a figure whose data did not change is the same file."""
    os.makedirs(os.path.dirname(stem), exist_ok=True)
    stamp = {"png": {}, "svg": {"Date": None}, "pdf": {"CreationDate": None}}
    with plt.rc_context({"svg.hashsalt": os.path.basename(stem)}):
        for ext in ("png", "svg", "pdf"):
            fig.savefig(f"{stem}.{ext}", metadata=stamp[ext])
    if values is not None:
        values.to_csv(f"{stem}.values.csv", index=False)
    plt.close(fig)
