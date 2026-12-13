"""Target selection in infectious disease: what infectious-disease programs act on, how that relates to reaching
approval, why they stop, and what first proposed the new pathogen molecules among them.

    python -m report.infectious_targets

The cohort is the report's phase entries of 2008-2019 (report.section1.phase_rows and traced) whose disease is
infectious (preclin.mondo_bio_area), vaccines included. Each program is classed by what its entity acts on: a named
pathogen molecule (preclin.pathogen_entity single_target), the whole organism (an inactivated, live or whole-cell
vaccine, a phage, a microbiome product), a human target (host-directed), or nothing single (other). A pathogen-molecule
program takes the kind of pathogen of its primary molecules (preclin.pathogen_organism; mixed when they differ). A
program's target is established at entry when an entity acting on one of its primary molecules (pathogen) or genes
(human) was FDA-approved, for any disease, before that phase entry, or (pathogen) when a product on the molecule was
licensed before then (preclin.pathogen_molecule.prior_licence_year, dated 1 January of its year), and new otherwise.

Likelihood of approval (LOA) and phase rates are the report's (advanced over advanced plus suspended, per phase);
95% intervals resample primary-target sets. Vaccine LOA is low by construction (strain-updated formulations are
licensed under the parent product), so the comparisons of drugs leave vaccines out and vaccines are shown apart.
Risk ratios of advancing come from a modified Poisson model with errors clustered by target, adjusted for the kind of
pathogen, modality, entity novelty and entry period. Stops are the report's traced Phase 2 and 3 stops in the window
(report.stop_causes). The molecules are preclin.pathogen_molecule first entered in the window with their checked
origins (preclin.pathogen_molecule_origin); a molecule worked when any infectious-disease program on it was later
FDA-approved for its disease. Origins are compared among drug groups new at entry (drug_groups: the molecules one
drug was first tested on together count once, as human targets are counted by drug group): each settled origin
against every other, crude and adjusted for vaccine and kind of pathogen (modified Poisson, robust errors). For the
paper's Fig. 2 the groups are also counted with the molecules established at entry kept in (origin_groups) and, for
the groups new at entry, by year of first entry (new_targets_by_year).

Writes report/output/infectious_targets/: numbers.json and one CSV per table.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf

from pipeline.pathogen_origin import first_approvals, molecule_approvals
from pipeline.target_history import targets as human_targets
from report import frame, stop_causes
from report.section1 import boot_rates, loa, phase_rows, rates, resolved_counts, traced
from report.section3 import jsonable
from report.windows import SECTION1

OUT = os.path.join(frame.REPO, "report", "output", "infectious_targets")
AREA = "infectious_disease"
MECHS = ["pathogen_molecule", "whole_organism", "host_target", "other"]
KINDS = ["virus", "bacterium", "fungus", "parasite"]
PERIODS = [2007, 2011, 2015, 2019]  # entry-year bins (2008-11, 2012-15, 2016-19)
MIN_PROGRAMS = 20  # a group with fewer programs gets no LOA
UNSETTLED = ("unclear", "not_reached")
TIERS = ["first in class", "class extension", "established"]

PATHOGEN_SQL = """SELECT pt.moiety_id, pt.target_key, o.kind
                  FROM preclin.pathogen_target pt
                  JOIN preclin.pathogen_organism o ON o.organism_key = split_part(pt.target_key, ' | ', 1)
                  WHERE pt.is_primary"""
MOLECULE_SQL = """SELECT t.target_key, t.organism, t.molecule, t.first_entry, t.established_at_entry, t.programs,
                         o.kind, mo.origin, mo.grade, mo.origin_year, mo.quote, mo.sources, mo.check_outcome,
                         m.name AS first_entity, t.first_moiety_id
                  FROM preclin.pathogen_molecule t
                  JOIN preclin.pathogen_organism o ON o.organism_key = split_part(t.target_key, ' | ', 1)
                  JOIN preclin.moiety m ON m.moiety_id = t.first_moiety_id
                  LEFT JOIN preclin.pathogen_molecule_origin mo USING (target_key)
                  WHERE t.current AND t.first_entry BETWEEN %s AND %s"""
WORKED_SQL = """SELECT DISTINCT pt.target_key, m.name, ot.label AS disease,
                       extract(year FROM a.first_approval_date)::int AS year
                FROM preclin.pathogen_target pt JOIN preclin.dev_program p USING (moiety_id)
                JOIN preclin.moiety m USING (moiety_id)
                JOIN preclin.mondo_bio_area b ON b.mondo_id = p.mondo_id
                JOIN preclin.dev_program_approval a USING (program_id)
                JOIN preclin.ontology_term ot ON ot.ontology = 'MONDO' AND ot.term_id = p.mondo_id
                WHERE pt.is_primary AND b.bio_area = 'infectious_disease' AND a.approved = 'yes'"""


def cohort() -> pd.DataFrame:
    """The infectious-disease phase rows with mech, kind, vaccine, established (1, 0, or NaN where there is no single
    target) and target (the cluster: sorted primary molecules or genes, else the entity)."""
    snap = frame.snapshot()
    progs, trials = frame.programs(), frame.program_trials()
    rows = traced(phase_rows(progs, trials, snap, window=SECTION1, vaccines=True), progs, snap)
    rows = rows[rows.bio_area.eq(AREA)].copy()
    ent = frame.query("SELECT m.moiety_id, m.target_kind, e.kind AS pathogen_kind FROM preclin.moiety m "
                      "LEFT JOIN preclin.pathogen_entity e USING (moiety_id)")
    rows = rows.merge(ent, on="moiety_id", how="left")
    rows["mech"] = np.select([rows.target_kind.eq("pathogen") & rows.pathogen_kind.eq("single_target"),
                              rows.target_kind.eq("pathogen") & rows.pathogen_kind.eq("whole_organism"),
                              rows.target_kind.eq("human_protein")], MECHS[:3], "other")
    first_fda = first_approvals()
    pt = frame.query(PATHOGEN_SQL)
    ht = human_targets()[["moiety_id", "ens"]].rename(columns={"ens": "target_key"}).drop_duplicates()
    molecules = {m: sorted(g.target_key) for m, g in pt.groupby("moiety_id")}
    genes = {m: sorted(g.target_key) for m, g in ht.groupby("moiety_id")}
    kinds = pt.groupby("moiety_id").kind.agg(lambda k: k.iloc[0] if k.nunique() == 1 else "mixed")
    first_mol = pt.assign(f=pt.moiety_id.map(first_fda)).groupby("target_key").f.min()
    licence = frame.query("SELECT target_key, prior_licence_year FROM preclin.pathogen_molecule "
                          "WHERE prior_licence_year IS NOT NULL")
    first_mol = first_mol.combine(pd.to_datetime(licence.set_index("target_key").prior_licence_year.astype(str) + "-01-01"),
                                  lambda a, b: min(x for x in (a, b) if pd.notna(x)) if pd.notna(a) or pd.notna(b)
                                  else pd.NaT)
    pt["name"] = pt.target_key.str.split(" | ", regex=False).str[1]
    first_name = pt.assign(f=pt.moiety_id.map(first_fda)).groupby("name").f.min()
    name_of = dict(zip(pt.target_key, pt.name))
    elsewhere = set(frame.query("SELECT target_key FROM preclin.pathogen_molecule_origin "
                                "WHERE origin = 'earlier_drug_elsewhere'").target_key)
    first_gene = ht.assign(f=ht.moiety_id.map(first_fda)).groupby("target_key").f.min()

    def keys(m, mech):
        return molecules.get(m, []) if mech == "pathogen_molecule" else genes.get(m, []) if mech == "host_target" else []

    est, cluster = [], []
    for m, mech, entry in zip(rows.moiety_id, rows.mech, rows.entry):
        ks = keys(m, mech)
        first = first_mol if mech == "pathogen_molecule" else first_gene
        est.append(float(any(pd.notna(first.get(k)) and first.get(k) < entry for k in ks)) if ks else np.nan)
        cluster.append("+".join(ks) if ks else f"entity {m}")
    rows["established"], rows["target"] = est, cluster
    ext = []
    for m, mech, entry, e in zip(rows.moiety_id, rows.mech, rows.entry, rows.established):
        ks = molecules.get(m, []) if mech == "pathogen_molecule" else []
        ext.append(bool(ks) and e == 0 and any(
            k in elsewhere or (pd.notna(first_name.get(name_of[k])) and first_name.get(name_of[k]) < entry)
            for k in ks))
    rows["class_extension"] = ext
    rows["tier"] = np.select([rows.established.eq(1), rows.class_extension, rows.established.eq(0)],
                             ["established", "class extension", "first in class"], "")
    rows["kind"] = np.where(rows.mech.eq("pathogen_molecule"), rows.moiety_id.map(kinds).fillna("other"), rows.mech)
    rows["vaccine"] = rows.modality.eq("vaccine")
    rows["class"] = np.select([rows.vaccine, rows.modality.isin(["monoclonal_antibody", "protein"]),
                               rows.modality.eq("small_molecule")], ["vaccine", "antibody or protein", "small molecule"],
                              "other")
    return rows


def loa_group(rows: pd.DataFrame, by: str, order: list[str] | None = None) -> pd.DataFrame:
    """Per group of `by`: programs, targets, the three phase rates and LOA with a 95% interval resampling targets; a
    group with fewer than MIN_PROGRAMS programs gets no rates."""
    counts, groups = resolved_counts(rows, pd.factorize(rows.target)[0], rows[by])
    draws = boot_rates(counts).prod(axis=-1)
    out = []
    for g in order or groups:
        x = rows[rows[by] == g]
        n = int(x.program_id.nunique())
        r = rates(x).rate if n >= MIN_PROGRAMS else pd.Series(dtype=float)
        d = draws[:, groups.index(g)] if g in groups else np.array([np.nan])
        ok = n >= MIN_PROGRAMS
        out.append({"group": g, "programs": n, "targets": int(x.target.nunique()),
                    "p1": r.get(1, np.nan), "p2": r.get(2, np.nan), "p3": r.get(3, np.nan),
                    "loa": loa(x) if ok else np.nan, "loa_lo": float(np.nanpercentile(d, 2.5)) if ok else np.nan,
                    "loa_hi": float(np.nanpercentile(d, 97.5)) if ok else np.nan})
    return pd.DataFrame(out)


def relative(rows: pd.DataFrame, flag: str) -> dict:
    """LOA with the flag over LOA without it, with a 95% interval resampling targets."""
    counts, groups = resolved_counts(rows, pd.factorize(rows.target)[0], rows[flag].astype(bool))
    draws = boot_rates(counts).prod(axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = draws[:, groups.index(True)] / draws[:, groups.index(False)]
    with_, without = rows[rows[flag].astype(bool)], rows[~rows[flag].astype(bool)]
    return {"programs_with": int(with_.program_id.nunique()), "programs_without": int(without.program_id.nunique()),
            "loa_with": loa(with_), "loa_without": loa(without), "ratio": loa(with_) / loa(without),
            "lo": float(np.nanpercentile(ratio, 2.5)), "hi": float(np.nanpercentile(ratio, 97.5))}


def advance_rr(rows: pd.DataFrame, flag: str, covariates: list[str]) -> list[dict]:
    """Per phase: the adjusted risk ratio of advancing for `flag`, modified Poisson clustered by target."""
    out = []
    for ph in (1, 2, 3):
        r = rows[(rows.phase == ph) & ~rows.credited & rows.event.isin(["advanced", "suspended"])].copy()
        r["y"] = r.event.eq("advanced").astype(int)
        r["x"] = r[flag].astype(int)
        r["period"] = pd.cut(r.entry_year, PERIODS).astype(str)
        if r.x.sum() < MIN_PROGRAMS or (1 - r.x).sum() < MIN_PROGRAMS:
            continue
        terms = " + ".join(["x"] + [f"C({c})" if r[c].dtype == object else c for c in covariates
                                    if r[c].nunique() > 1])
        fit = smf.glm(f"y ~ {terms}", data=r, family=sm.families.Poisson()).fit(
            cov_type="cluster", cov_kwds={"groups": pd.factorize(r.target)[0]})
        b, se = fit.params["x"], fit.bse["x"]
        out.append({"phase": ph, "n": int(len(r)), "exposed": int(r.x.sum()), "rr": float(np.exp(b)),
                    "lo": float(np.exp(b - 1.96 * se)), "hi": float(np.exp(b + 1.96 * se)),
                    "p": float(fit.pvalues["x"])})
    return out


def stops(rows: pd.DataFrame) -> pd.DataFrame:
    """Phase 2 and 3 stops in the window by cause, for infectious-disease programs by mechanism and kind of pathogen,
    and for every other disease area."""
    d = stop_causes.load()
    d = d[d.headline & d.shown.notna()].copy()
    area = frame.query("SELECT mondo_id, bio_area FROM preclin.mondo_bio_area").set_index("mondo_id").bio_area
    d["infectious"] = d.mondo_id.map(area).eq(AREA)
    per = rows.drop_duplicates("moiety_id").set_index("moiety_id")
    d["group"] = np.where(d.infectious, d.moiety_id.map(per.mech).fillna("other"), "other areas")
    d["kind"] = np.where(d.infectious, d.moiety_id.map(per.kind).fillna("other"), "other areas")
    out = []
    for col in ("group", "kind"):
        for g, x in d.groupby(col):
            shares = x.shown.value_counts(normalize=True)
            out.append({"by": col, "group": g, "stops": int(len(x)),
                        **{c: float(shares.get(c, 0.0)) for c in stop_causes.CAUSE_LABELS if c not in
                           ("not_stopped", "not_a_program")}})
    infectious = d[d.infectious]
    shares = infectious.shown.value_counts(normalize=True)
    out.append({"by": "all", "group": "infectious disease", "stops": int(len(infectious)),
                **{c: float(shares.get(c, 0.0)) for c in stop_causes.CAUSE_LABELS
                   if c not in ("not_stopped", "not_a_program")}})
    return pd.DataFrame(out)


def share_ci(k: int, n: int) -> dict:
    """A share with its 95% Wilson interval."""
    if n == 0:
        return {"k": 0, "n": 0, "share": np.nan, "lo": np.nan, "hi": np.nan}
    p, z = k / n, 1.96
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return {"k": int(k), "n": int(n), "share": p, "lo": max(c - h, 0.0), "hi": min(c + h, 1.0)}


def stop_contrast(rows: pd.DataFrame) -> dict:
    """Efficacy stops and positive readouts not advanced, as shares of Phase 2 and 3 stops, infectious disease against
    every other area, and for antibacterials and antivirals."""
    d = stop_causes.load()
    d = d[d.headline & d.shown.notna()]
    area = frame.query("SELECT mondo_id, bio_area FROM preclin.mondo_bio_area").set_index("mondo_id").bio_area
    inf = d.mondo_id.map(area).eq(AREA)
    kind = d.moiety_id.map(rows.drop_duplicates("moiety_id").set_index("moiety_id").kind)
    groups = {"infectious disease": inf, "other areas": ~inf, "bacterium": inf & kind.eq("bacterium"),
              "virus": inf & kind.eq("virus")}
    return {g: {c: share_ci(int((d.shown[m] == c).sum()), int(m.sum()))
                for c in ("efficacy", "positive_not_advanced", "sponsor_decision", "safety")}
            for g, m in groups.items()}


def molecules() -> pd.DataFrame:
    """The pathogen molecules first entered in the window, with origin, kind of pathogen and whether they worked."""
    m = frame.query(MOLECULE_SQL, SECTION1)
    worked = frame.query(WORKED_SQL)
    first_approval = worked.sort_values("year").drop_duplicates("target_key").set_index("target_key")
    pt = frame.query("SELECT moiety_id, split_part(target_key, ' | ', 2) AS name FROM preclin.pathogen_target "
                     "WHERE is_primary")
    names = molecule_approvals(pt, "name").set_index("name").first_fda_approval
    first = pd.to_datetime(m.target_key.str.split(" | ", regex=False).str[1].map(names))
    named_before = first.notna() & (first < pd.to_datetime(m.first_entry))
    m["tier"] = np.select([m.established_at_entry, named_before | m.origin.eq("earlier_drug_elsewhere")],
                          ["established", "class extension"], "first in class")
    entry_year = dict(zip(m.target_key, pd.to_datetime(m.first_entry).dt.year))
    after = worked[worked.year.notna() & (worked.year >= worked.target_key.map(entry_year))]
    m["worked"] = m.target_key.isin(set(after.target_key))
    first_approval = after.sort_values("year").drop_duplicates("target_key").set_index("target_key")
    m["approved_drug"] = m.target_key.map(first_approval["name"])
    m["approved_disease"] = m.target_key.map(first_approval.disease)
    m["approved_year"] = m.target_key.map(first_approval.year)
    m["vaccine"] = m.target_key.isin(set(frame.query(
        """SELECT DISTINCT pt.target_key FROM preclin.pathogen_target pt JOIN preclin.moiety mo USING (moiety_id)
           WHERE pt.is_primary AND mo.modality = 'vaccine'""").target_key))
    return m


def origin_table(m: pd.DataFrame) -> pd.DataFrame:
    """Per origin: molecules, share of the settled ones, how many worked, by kind of pathogen."""
    settled = m[m.origin.notna() & ~m.origin.isin(UNSETTLED)]
    out = []
    for o, x in m[m.origin.notna()].groupby("origin"):
        out.append({"origin": o, "molecules": int(len(x)),
                    "share": None if o in UNSETTLED else len(x) / len(settled),
                    "worked": int(x.worked.sum()), "worked_share": float(x.worked.mean()),
                    "vaccine": int(x.vaccine.sum()), **{k: int((x.kind == k).sum()) for k in KINDS}})
    cols = ["origin", "molecules", "share", "worked", "worked_share", "vaccine", *KINDS]
    return pd.DataFrame(out, columns=cols).sort_values("molecules", ascending=False)


ORIGIN_COVARIATES = "vaccine + C(pathogen)"  # pathogen: virus, bacterium or other (fungus, parasite, other)


def drug_groups(m: pd.DataFrame, established: bool = False) -> pd.DataFrame:
    """The molecules new at entry with a settled origin, one row per drug group: the molecules first entered by the same
    drug, which one program tests together (avibactam's three beta-lactamases are one group), as human targets are
    grouped by drug in report.target_origin. A group takes the earliest settled origin of its molecules (by origin
    year, then name), worked when any of its molecules did, is a vaccine when any is, and takes its first molecule's
    kind of pathogen; `year` is the year its molecules first entered. With established=True the molecules established
    at entry are grouped in too, under their record origin (earlier_drug_on_target), as report.target_origin counts the
    human targets validated at entry."""
    x = m[m.origin.notna() & ~m.origin.isin(UNSETTLED) & (established | ~m.established_at_entry)]
    x = x.assign(year=pd.to_datetime(x.first_entry).dt.year).sort_values(["first_moiety_id", "origin_year", "origin"])
    return x.groupby("first_moiety_id").agg(origin=("origin", "first"), molecules=("target_key", "size"),
                                            worked=("worked", "any"), vaccine=("vaccine", "any"),
                                            kind=("kind", "first"), year=("year", "min")).reset_index()


def origin_groups(m: pd.DataFrame) -> pd.DataFrame:
    """Per origin, the drug groups it first proposed, established molecules included (drug_groups), and how many
    worked: the pathogen rows of Fig. 2a-b."""
    g = drug_groups(m, established=True)
    return g.groupby("origin").agg(targets=("worked", "size"), approved=("worked", "sum")).reset_index()


def new_targets_by_year(m: pd.DataFrame) -> pd.DataFrame:
    """Per year of first entry, the drug groups new at entry (drug_groups): the pathogen line of Fig. 2c."""
    return drug_groups(m).groupby("year").size().rename("targets").reset_index()


def origin_contrasts(m: pd.DataFrame) -> pd.DataFrame:
    """Per settled origin of the drug groups new at entry (drug_groups): its groups and molecules, the share of groups
    that worked with its Wilson interval, and the risk ratio of working against the groups of every other settled
    origin, crude and adjusted for vaccine and kind of pathogen (modified Poisson, robust errors) where it has at least
    five groups and one that worked; the counterpart of Fig. 2b for pathogen targets."""
    x = drug_groups(m)
    x = x.assign(y=x.worked.astype(float), vaccine=x.vaccine.astype(float),
                 pathogen=x.kind.where(x.kind.isin(("virus", "bacterium")), "other"))
    out = []
    for o, g in x.groupby("origin"):
        rest = x[x.origin.ne(o)]
        row = {"origin": o, "molecules": int(g.molecules.sum()), "vaccine_groups": int(g.vaccine.sum()),
               **{f"worked_{k}": v for k, v in share_ci(int(g.worked.sum()), len(g)).items()},
               "others_worked": int(rest.worked.sum()), "others": int(len(rest))}
        if len(g) >= 5 and g.worked.any():
            for name, formula in (("crude", "y ~ flag"), ("adjusted", f"y ~ flag + {ORIGIN_COVARIATES}")):
                fit = smf.glm(formula, x.assign(flag=x.origin.eq(o).astype(float)),
                              family=sm.families.Poisson()).fit(cov_type="HC0")
                lo, hi = np.exp(fit.conf_int().loc["flag"])
                row |= {f"rr_{name}": float(np.exp(fit.params["flag"])), f"lo_{name}": float(lo),
                        f"hi_{name}": float(hi)}
        out.append(row)
    return pd.DataFrame(out).sort_values("worked_n", ascending=False)


def host_targets(rows: pd.DataFrame) -> pd.DataFrame:
    """The most common human targets of host-directed infectious-disease programs, with their programs and approvals."""
    h = rows[rows.mech.eq("host_target") & ~rows.credited]
    sym = frame.query("SELECT ensembl_id, min(symbol) AS symbol FROM public.targets WHERE ensembl_id IS NOT NULL "
                      "GROUP BY 1").set_index("ensembl_id").symbol
    names = frame.query("SELECT moiety_id, name FROM preclin.moiety").set_index("moiety_id").name
    g = h.groupby("target").agg(programs=("program_id", "nunique"), established=("established", "max"),
                                approved=("approval_date", lambda s: int(s.notna().sum())),
                                entities=("moiety_id", lambda s: ", ".join(sorted({names.get(m, str(m)) for m in s}))[:120]))
    g.index = ["+".join(sym.get(e, e) for e in t.split("+")) for t in g.index]
    return g.sort_values("programs", ascending=False).head(15).reset_index(names="target")


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    rows = cohort()
    drugs = rows[~rows.vaccine]
    tables = {
        "by_mechanism": loa_group(drugs, "mech", MECHS),
        "by_class": loa_group(rows, "class", ["small molecule", "antibody or protein", "vaccine", "other"]),
        "by_kind": loa_group(drugs[drugs.mech.eq("pathogen_molecule")], "kind", KINDS),
        "vaccines_by_mechanism": loa_group(rows[rows.vaccine], "mech", ["pathogen_molecule", "whole_organism"]),
    }
    pm = drugs[drugs.mech.eq("pathogen_molecule") & drugs.established.notna()].copy()
    pm["new"] = pm.established.eq(0)
    pm["first"] = pm.tier.eq("first in class")
    tables["pathogen_tiers"] = loa_group(pm, "tier", TIERS)
    by_kind_tier = []
    for k in KINDS:
        x = pm[pm.kind.eq(k)]
        if x.program_id.nunique() >= MIN_PROGRAMS:
            by_kind_tier.append(loa_group(x, "tier", TIERS).assign(kind=k))
    tables["pathogen_tiers_by_kind"] = pd.concat(by_kind_tier)
    hd = drugs[drugs.mech.eq("host_target") & drugs.established.notna()].copy()
    hd["novelty"] = np.where(hd.established.eq(0), "new target", "established target")
    tables["host_new_vs_established"] = loa_group(hd, "novelty", ["new target", "established target"])
    tables["stops"] = stops(rows)
    m = molecules()
    tables["molecules"] = m.drop(columns=["sources"])
    tables["origins"] = origin_table(m)
    tables["origin_contrasts"] = origin_contrasts(m)
    tables["origin_groups"] = origin_groups(m)
    tables["new_targets_by_year"] = new_targets_by_year(m)
    tables["host_targets"] = host_targets(rows)
    for name, t in tables.items():
        t.to_csv(os.path.join(OUT, f"{name}.csv"), index=False)

    us = rows[rows.us_site]
    us_drugs = us[~us.vaccine]
    us_pm = pm[pm.us_site]
    m["period"] = pd.cut(pd.to_datetime(m.first_entry).dt.year, PERIODS, labels=["2008-11", "2012-15", "2016-19"])
    trend = m.groupby(["period", "kind"], observed=False).agg(
        molecules=("target_key", "size"), new=("established_at_entry", lambda e: int((~e).sum())),
        worked=("worked", "sum")).reset_index()
    trend.to_csv(os.path.join(OUT, "molecule_trend.csv"), index=False)
    pathogen_host = drugs[drugs.mech.isin(["pathogen_molecule", "host_target"])].assign(
        pathogen=lambda d: d.mech.eq("pathogen_molecule"))
    entered = rows[~rows.credited]
    n = {
        "cohort": {"programs": int(rows.program_id.nunique()), "entities": int(rows.moiety_id.nunique()),
                   "phase_entries": int(len(entered)), "vaccine_programs": int(rows[rows.vaccine].program_id.nunique()),
                   "by_mechanism": entered.groupby("mech").program_id.nunique().to_dict(),
                   "composition": {k: {"drugs": int(g[~g.vaccine].program_id.nunique()),
                                       "vaccines": int(g[g.vaccine].program_id.nunique())}
                                   for k, g in entered.groupby("mech")},
                   "by_kind": entered[entered.mech.eq("pathogen_molecule")].groupby("kind").program_id.nunique().to_dict()},
        "all_infectious_drugs": {"loa": loa(drugs), "programs": int(drugs.program_id.nunique())},
        "pathogen_vs_host": relative(pathogen_host, "pathogen"),
        "pathogen_vs_host_rr": advance_rr(pathogen_host, "pathogen", ["modality", "novel", "period"]),
        "sensitivity": {
            "us_pathogen_vs_host": relative(us_drugs[us_drugs.mech.isin(["pathogen_molecule", "host_target"])]
                                            .assign(pathogen=lambda d: d.mech.eq("pathogen_molecule")), "pathogen"),
            "us_new_vs_established": relative(us_pm, "new"),
            "us_first_vs_rest": relative(us_pm, "first"),
            "pathogen_vs_host_new_targets_only": relative(
                pathogen_host[pathogen_host.established.eq(0)], "pathogen"),
        },
        "stop_contrast": stop_contrast(rows),
        "new_vs_established": relative(pm, "new"),
        "first_vs_rest": relative(pm, "first"),
        "first_vs_rest_rr": advance_rr(pm, "first", ["kind", "modality", "novel", "period"]),
        "first_vs_established": relative(pm[pm.tier.isin(["first in class", "established"])], "first"),
        "host_new_vs_established": relative(hd.assign(new=hd.established.eq(0)), "new"),
        "molecules": {"window": int(len(m)), "established": int(m.established_at_entry.sum()),
                      "new": int((~m.established_at_entry).sum()), "worked": int(m.worked.sum()),
                      "tiers": m.groupby("tier").agg(n=("target_key", "size"), worked=("worked", "sum"))
                                .to_dict(orient="index"),
                      "settled": int((m.origin.notna() & ~m.origin.isin(UNSETTLED)).sum()),
                      "unclear": int(m.origin.eq("unclear").sum()), "not_reached": int(m.origin.eq("not_reached").sum()),
                      "by_kind": m.groupby("kind").size().to_dict(),
                      "vaccine": int(m.vaccine.sum())},
    }
    with open(os.path.join(OUT, "numbers.json"), "w") as f:
        json.dump(jsonable(n), f, indent=1)
    for name in ("by_mechanism", "by_kind", "pathogen_tiers", "host_new_vs_established", "origins"):
        print(name, tables[name].round(3).to_string(index=False), sep="\n", flush=True)
    print(json.dumps(jsonable({k: n[k] for k in ("first_vs_rest", "first_vs_rest_rr", "pathogen_vs_host", "molecules")}),
                     indent=1))


if __name__ == "__main__":
    main()
