"""What first proposed each pathogen target for its disease (pipeline.pathogen_origin), descriptive only.

    python -m report.pathogen_origin

The pairs are pathogen targets and diseases first entered in Phase 2 or 3 with an industry trial in the report's
window, not validated at entry (preclin.pathogen_target_disease), each with its checked origin
(preclin.pathogen_target_origin). For each origin: its pairs, its share of the settled pairs (any origin but unclear and
not_reached), and how many of its pairs worked (a program on the target was later FDA-approved for the disease), by
whether the drugs are vaccines. The entities behind the pairs: how many act through named molecules and how many on
the organism as a whole (preclin.pathogen_entity).

Writes report/output/pathogen_origin/: origin_counts.csv and numbers.json.
"""
from __future__ import annotations

import json
import os

import pandas as pd

from report import frame
from report.section3 import jsonable
from report.windows import SECTION1

OUT = os.path.join(frame.REPO, "report", "output", "pathogen_origin")
UNSETTLED = ("unclear", "not_reached")

PAIRS_SQL = """SELECT t.target_key, t.mondo_id, t.organism, t.molecule, t.first_entry, o.origin, o.check_outcome,
                      EXISTS (SELECT 1 FROM preclin.pathogen_target pt JOIN preclin.dev_program p USING (moiety_id)
                              JOIN preclin.dev_program_approval a USING (program_id)
                              WHERE pt.target_key = t.target_key AND pt.is_primary AND p.mondo_id = t.mondo_id
                                AND a.approved = 'yes') AS worked,
                      EXISTS (SELECT 1 FROM preclin.pathogen_target pt JOIN preclin.moiety m USING (moiety_id)
                              JOIN preclin.dev_program p USING (moiety_id)
                              WHERE pt.target_key = t.target_key AND pt.is_primary AND p.mondo_id = t.mondo_id
                                AND m.modality = 'vaccine') AS vaccine
               FROM preclin.pathogen_target_disease t
               LEFT JOIN preclin.pathogen_target_origin o USING (target_key, mondo_id)
               WHERE t.current AND NOT t.validated_at_entry AND t.first_entry BETWEEN %s AND %s"""
ENTITY_SQL = """SELECT e.kind, count(*) AS entities FROM preclin.pathogen_entity e GROUP BY 1"""


def origin_counts(p: pd.DataFrame) -> pd.DataFrame:
    """Per origin: pairs, share of the settled pairs (none for UNSETTLED), pairs that worked and their share, and the
    vaccine pairs among them."""
    settled = int((~p.origin.isin(UNSETTLED) & p.origin.notna()).sum())
    g = p[p.origin.notna()].groupby("origin")
    t = g.agg(pairs=("target_key", "size"), worked=("worked", "sum"), vaccine=("vaccine", "sum")).reset_index()
    return t.assign(settled_share=[None if o in UNSETTLED else n / settled for o, n in zip(t.origin, t.pairs)],
                    worked_share=t.worked / t.pairs).sort_values("pairs", ascending=False)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    p = frame.query(PAIRS_SQL, SECTION1)
    t = origin_counts(p)
    t.to_csv(os.path.join(OUT, "origin_counts.csv"), index=False)
    ents = frame.query(ENTITY_SQL).set_index("kind").entities.to_dict()
    settled = p[p.origin.notna() & ~p.origin.isin(UNSETTLED)]
    n = {"entities": {k: int(v) for k, v in ents.items()},
         "pairs": {"window": int(len(p)), "labelled": int(p.origin.notna().sum()), "settled": int(len(settled)),
                   "unclear": int(p.origin.eq("unclear").sum()), "not_reached": int(p.origin.eq("not_reached").sum()),
                   "vaccine": int(p.vaccine.sum()), "worked": int(p.worked.sum()),
                   "organisms": int(p.organism.str.lower().nunique())},
         "origins": {r.origin: {"pairs": int(r.pairs), "share": r.settled_share, "worked": int(r.worked),
                                "worked_share": float(r.worked_share), "vaccine": int(r.vaccine)}
                     for r in t.itertuples()},
         "settled_worked_share": float(settled.worked.mean()) if len(settled) else None}
    with open(os.path.join(OUT, "numbers.json"), "w") as f:
        json.dump(jsonable(n), f, indent=1)
    print(t.to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
