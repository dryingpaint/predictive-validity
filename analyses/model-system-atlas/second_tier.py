"""The atlas's second tier: mechanisms with exactly two programs in a disease (drafts/tiles_two.json), tabulated
apart from the tiles every atlas figure draws.

    .venv/bin/python analyses/model-system-atlas/glance.py --tier second                       # second_tier/glance.csv
    .venv/bin/python analyses/model-system-atlas/lessons/direction.py direction --tier second  # efficacy_direction.csv
    .venv/bin/python analyses/model-system-atlas/second_tier.py families    # second_tier/families.csv
    .venv/bin/python analyses/model-system-atlas/second_tier.py safety      # second_tier/safety_misses.csv
    .venv/bin/python analyses/model-system-atlas/second_tier.py summary     # second_tier/summary.csv, one row per tile

families.csv has the columns of lessons/families.csv, under the same family rules; a track no rule assigns takes its
family from second_tier/overrides.csv, and the command fails while one is unassigned. safety types every compared
safety contradiction from second_tier/safety_types.csv (the columns and vocabulary of lessons/safety_types.csv) and
fails while one lacks a row. Read-only.
"""
from __future__ import annotations

import argparse
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "lessons"))
import glance  # noqa: E402
import lessons  # noqa: E402

OUT = glance.TIERS["second"][1]
OVERRIDES = os.path.join(OUT, "overrides.csv")


def tracks() -> pd.DataFrame:
    e, tiles = glance.load("second")
    return lessons.with_families(lessons.tracks(e, tiles, os.path.join(OUT, "efficacy_direction.csv")), OVERRIDES)


def summary() -> None:
    """One row per stored tile: its tracks, entries and each question's headline status."""
    e, tiles = glance.load("second")
    g = pd.read_csv(os.path.join(OUT, "glance.csv"), keep_default_na=False)
    head = g.pivot_table(index="slug", columns="question", values="status", aggfunc="first")
    n = e.merge(tiles[["slug", "mondo_id", "mechanism_key"]], on=["mondo_id", "mechanism_key"]).groupby("slug").agg(
        tracks=("track_id", "nunique"), entries=("seq", "size"))
    out = tiles[["slug", "area", "disease", "mechanism", "class_programs", "furthest_phase"]].merge(
        n, on="slug").merge(head, on="slug", how="left")
    out.to_csv(os.path.join(OUT, "summary.csv"), index=False)
    print(f"tiles {len(out)}, tracks {int(out.tracks.sum())}, entries {int(out.entries.sum())}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["families", "safety", "summary"])
    a = ap.parse_args()
    if a.command == "families":
        lessons.cmd_families(tracks(), os.path.join(OUT, "families.csv"))
    elif a.command == "safety":
        lessons.cmd_safety(tracks(), os.path.join(OUT, "safety_types.csv"), os.path.join(OUT, "safety_misses.csv"))
    else:
        summary()


if __name__ == "__main__":
    main()
