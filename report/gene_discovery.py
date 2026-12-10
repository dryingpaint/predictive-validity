"""From gene discovery to drug: who found the genes of the inherited diseases, and how far drug development has got
with each disease.

    python -m report.gene_discovery     # after pipeline.gene_discovery verify

Unit: a disease of class monogenic or mendelian_heterogeneous with a traced gene (preclin.gene_discovery, pairs traced
themselves, not inherited). A disease with several genes takes the kind of institution and country of its earliest
traced report (its discovery). Its drug development, counting programs on the disease or any MONDO subtype of it:
tried (a drug program, any sponsor: preclin.dev_program), industry (a program with a trial whose lead sponsor
ClinicalTrials.gov classes as industry) and approved (an FDA approval of a program on it:
preclin.dev_program_approval).

Writes report/output/gene_discovery/: diseases.csv (one row per disease), funnel.csv (diseases at each stage, by kind of
discovering institution), institutions.csv (the institutions with the most discoveries), countries.csv and
numbers.json.
"""
from __future__ import annotations

import json
import os

import pandas as pd

from report import frame

OUT = os.path.join(frame.REPO, "report", "output", "gene_discovery")
DISCOVERY_SQL = """SELECT mondo_id, symbol, pmid, year, institution, country, institution_type, confidence,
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


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    g = frame.query(DISCOVERY_SQL)
    d = diseases()
    d.to_csv(os.path.join(OUT, "diseases.csv"), index=False)
    f = funnel(d)
    f.to_csv(os.path.join(OUT, "funnel.csv"), index=False)
    inst = g.groupby(["institution", "country", "institution_type"]).size().rename("discoveries").reset_index()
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
    print(f.to_string(index=False))


if __name__ == "__main__":
    main()
