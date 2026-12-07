"""Drug programs by what they act on, weighted by the burden of the diseases they were tried for.

    python -m report.disease_burden

Each program on a classified term (report.disease_landscape programs.csv) takes the GHE cause of its disease
(pipeline.disease_burden). A cause's DALYs are shared equally among the programs on its diseases, so each cause's burden
counts once however many programs it drew, and a class's row (genetics) weights each target role (target_role) by
the burden its programs carry. Programs on a disease GHE counts under no cause carry no weight; causes no program
reaches are counted apart, by GHE group.

The disease map weighted by burden (status.csv): each distinct disease (report.disease_landscape distinct) carries its
share of its cause's DALYs (pipeline.disease_burden shares: the diseases a model names as carrying the cause's burden
take their estimated share, the rest an even part of what is left), and each class's DALYs are split by how far drugs
have got with its diseases (family_status).

Writes report/output/disease_burden/: status.csv (per genetics class and family_status: distinct diseases and
DALYs), roles.csv (per genetics class: DALYs carried, programs weighted, the
DALY-weighted share of each target role, and the unweighted share for comparison), causes.csv (per GHE cause: DALYs,
programs, the classes of its programs) and numbers.json.
"""
from __future__ import annotations

import json
import os

import pandas as pd

from pipeline.disease_burden import NONE, causes, cause_of, shares
from report import frame
from report.disease_landscape import OUT as LANDSCAPE, TARGET_ROLES

OUT = os.path.join(frame.REPO, "report", "output", "disease_burden")
ROLES = list(TARGET_ROLES.values())


def weighted(p: pd.DataFrame, c: pd.DataFrame) -> pd.DataFrame:
    """Programs p (genetics, target_role, mondo_id) with code from cause_of: per genetics class, DALYs carried,
    programs with weight, and per role the DALY-weighted and unweighted shares."""
    p = p[p.code.ne(NONE)].merge(c[["code", "dalys"]], on="code")
    p = p.assign(weight=p.dalys / p.groupby("code").code.transform("size"))
    rows = []
    for g, x in p.groupby("genetics"):
        w = x.groupby("target_role").weight.sum()
        n = x.target_role.value_counts()
        rows.append({"genetics": g, "dalys": x.weight.sum(), "programs": len(x),
                     **{r: w.get(r, 0) / w.sum() for r in ROLES},
                     **{f"{r} (unweighted)": n.get(r, 0) / len(x) for r in ROLES}})
    return pd.DataFrame(rows).sort_values("dalys", ascending=False)


def by_status(t: pd.DataFrame, c: pd.DataFrame) -> pd.DataFrame:
    """Distinct terms t (genetics, family_status, code, share): per genetics class and family_status, the distinct
    diseases and the DALYs they carry, each its share of its cause's DALYs."""
    t = t[t.code.ne(NONE)].merge(c[["code", "dalys"]], on="code")
    t = t.assign(weight=t.dalys * t.share)
    return (t.groupby(["genetics", "family_status"]).agg(diseases=("mondo_id", "size"), dalys=("weight", "sum"))
            .reset_index())


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    c = causes()
    p = pd.read_csv(os.path.join(LANDSCAPE, "programs.csv")).merge(cause_of(), on="mondo_id", how="left")
    p["code"] = p.code.fillna(NONE).astype(int)
    t = pd.read_csv(os.path.join(LANDSCAPE, "terms.csv"))
    t = t[t.distinct].merge(shares(), on="mondo_id", how="left")
    t["code"] = t.code.fillna(NONE).astype(int)
    status = by_status(t, c)
    status.to_csv(os.path.join(OUT, "status.csv"), index=False)
    roles = weighted(p, c)
    roles.to_csv(os.path.join(OUT, "roles.csv"), index=False)
    reached = p[p.code.ne(NONE)].groupby("code").agg(programs=("program_id", "size"),
                                                     classes=("genetics", lambda s: "; ".join(sorted(set(s)))))
    per_cause = c.merge(reached, on="code", how="left").fillna({"programs": 0, "classes": ""})
    per_cause.to_csv(os.path.join(OUT, "causes.csv"), index=False)
    total = float(c.dalys.sum())
    untouched = per_cause[per_cause.programs.eq(0)]
    n = {"dalys_total": total, "dalys_reached": float(per_cause[per_cause.programs.gt(0)].dalys.sum()),
         "programs": len(p), "programs_no_cause": int(p.code.eq(NONE).sum()),
         "distinct_no_cause": int(t.code.eq(NONE).sum()), "distinct": len(t),
         "causes": len(c), "causes_reached": int(per_cause.programs.gt(0).sum()),
         "untouched_by_group": {str(g): float(v) for g, v in untouched.groupby(
             untouched.group.fillna("").str.split(" > ").str[0]).dalys.sum().sort_values(ascending=False).items()}}
    with open(os.path.join(OUT, "numbers.json"), "w") as f:
        json.dump(n, f, indent=1)
    print(status.pivot_table(index="genetics", columns="family_status", values="dalys", fill_value=0)
          .div(1e6).round(1).to_string())
    print(roles.round(3).to_string(index=False))
    print(json.dumps({k: v for k, v in n.items() if k != "untouched_by_group"}, indent=1))
    print(untouched.sort_values("dalys", ascending=False).head(15)[["cause", "dalys"]].to_string(index=False))


if __name__ == "__main__":
    main()
