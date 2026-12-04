"""How many diseases drugs have been tried for, have an approved drug and are solved, from two starting sets.

    python -m report.disease_funnel     # after python -m report.single_target

- Genetic diseases: every MONDO disease equivalent to an OMIM entry (OMIM catalogues conditions with a Mendelian
  basis, most with a known molecular cause). Tried: a program with an industry trial on the disease or a narrower term
  (preclin.dev_program, the MONDO hierarchy). Approved: such a program is FDA-approved (preclin.dev_program_approval).
  Solved: an approved one whose atlas disease (preclin.atlas_member) report.single_target counts as solved by one drug
  or by stacking.
- Diseases tried: every atlas disease outside oncology and infectious disease (report.single_target universe), each
  with an industry program by construction: with an FDA-labelled drug (any tier but no_approved_drug), judged (one
  drug, stacking or unsolved with drugs) and solved.

Writes report/output/disease_funnel/funnel.csv (funnel, stage, diseases) and numbers.json.
"""
from __future__ import annotations

import json
import os

import pandas as pd

from report import frame

OUT = os.path.join(frame.REPO, "report", "output", "disease_funnel")
UNIVERSE = os.path.join(frame.REPO, "report", "output", "single_target", "universe.csv")
SOLVED = ("solved_by_one_drug", "solved_by_stacking")
JUDGED = (*SOLVED, "unsolved_with_drugs")
OMIM_SQL = """SELECT DISTINCT x.term_id FROM preclin.ontology_xref x
              JOIN preclin.ontology_term t ON t.ontology = 'MONDO' AND t.term_id = x.term_id AND NOT t.is_obsolete
              WHERE x.ontology = 'MONDO' AND x.xref_id LIKE 'OMIM:%%' AND x.equivalent"""
PROGRAMS_SQL = """SELECT p.program_id, p.mondo_id, a.approved = 'yes' AS approved FROM preclin.dev_program p
                  LEFT JOIN preclin.dev_program_approval a USING (program_id)
                  WHERE p.mondo_id IS NOT NULL AND p.n_industry_trials > 0"""
ANCESTORS_SQL = "SELECT term_id, ancestor_id FROM preclin.ontology_ancestor WHERE ontology = 'MONDO'"
ATLAS_SQL = "SELECT DISTINCT program_mondo_id, mondo_id AS atlas_id FROM preclin.atlas_member WHERE excluded IS NULL"


def genetic(u: pd.DataFrame) -> list[tuple[str, int]]:
    omim = set(frame.query(OMIM_SQL).term_id)
    progs = frame.query(PROGRAMS_SQL)
    up = progs.merge(frame.query(ANCESTORS_SQL), left_on="mondo_id", right_on="term_id")
    on = pd.concat([progs.assign(disease=progs.mondo_id),
                    up.drop(columns="term_id").rename(columns={"ancestor_id": "disease"})])
    on = on[on.disease.isin(omim)]
    approved = on[on.approved.fillna(False).astype(bool)]
    solved_atlas = set(u.loc[u.outcome_50.isin(SOLVED), "mondo_id"])
    atlas = approved.merge(frame.query(ATLAS_SQL), left_on="mondo_id", right_on="program_mondo_id")
    return [("Catalogued in OMIM", len(omim)), ("Any industry drug trial", on.disease.nunique()),
            ("An FDA-approved drug", approved.disease.nunique()),
            ("Solved", atlas.loc[atlas.atlas_id.isin(solved_atlas), "disease"].nunique())]


def tried(u: pd.DataFrame) -> list[tuple[str, int]]:
    return [("Any industry drug trial", len(u)), ("An FDA-approved drug", int(u.tier.ne("no_approved_drug").sum())),
            ("Judged on comparable trials", int(u.outcome_50.isin(JUDGED).sum())),
            ("Solved", int(u.outcome_50.isin(SOLVED).sum()))]


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    u = pd.read_csv(UNIVERSE)
    u = u[u.outcome_50.notna()]
    funnels = {"genetic": genetic(u), "tried": tried(u)}
    rows = [{"funnel": f, "stage": s, "diseases": n} for f, stages in funnels.items() for s, n in stages]
    pd.DataFrame(rows).to_csv(os.path.join(OUT, "funnel.csv"), index=False)
    n = {f: {s.lower().replace(" ", "_").replace("-", "_"): k for s, k in stages} for f, stages in funnels.items()}
    with open(os.path.join(OUT, "numbers.json"), "w") as f:
        json.dump(n, f, indent=1)
    print(json.dumps(n, indent=1))


if __name__ == "__main__":
    main()
