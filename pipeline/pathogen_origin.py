"""What first proposed each pathogen target: the counterpart of pipeline.target_disease and pipeline.target_origin
for drugs that act on a microbe or virus (preclin.moiety.target_kind pathogen), which have no human target.

    python -m pipeline.pathogen_origin targets     # LLM: each pathogen-acting entity's pathogen targets
    python -m pipeline.pathogen_origin organisms   # LLM: what kind of pathogen each named organism is
    python -m pipeline.pathogen_origin build       # pathogen molecules of infectious-disease programs in Phase 2 or 3
    python -m pipeline.pathogen_origin licences    # LLM: a US-licensed product already on each window molecule
    python -m pipeline.pathogen_origin label       # what first proposed each molecule first entered in the window
    python -m pipeline.pathogen_origin check       # a second model checks each graded label against its source

A pathogen target is one molecule of one organism (HIV-1 integrase, the respiratory syncytial virus fusion protein,
Staphylococcus aureus alpha-toxin), named by TARGET_TASK; an organism's spellings of one molecule are merged by
MERGE_TASK into one target key. A whole-organism agent (an inactivated, live-attenuated or whole-cell vaccine, a phage,
a microbiome product) has no single target. The unit is the molecule: in infection the disease is the organism the
molecule belongs to, so a molecule is proposed once, not once per infection site. A molecule enters when an
infectious-disease program on it (preclin.mondo_bio_area) entered Phase 2 or 3 with an industry trial, vaccines
included; it was established at entry when an entity with it as a primary target was FDA-approved, for any disease,
before its first entry, or when LICENCE_TASK finds an FDA-licensed product on it licensed before then (the approval
records miss vaccines and biologics licensed before 2015 that have no registered trial). Molecules first entered in the report's window are labelled: an established one takes
earlier_drug_on_target from the FDA record, and every other is labelled from ORIGINS by a model that may search the
web and cites only sources dated before the entry year; a second model checks the quote, the year and the category,
and a label it does not support is stored unclear.
"""
from __future__ import annotations

import argparse
import dataclasses
import re
from collections import defaultdict

import pandas as pd
from psycopg2.extras import execute_values

from pipeline import llm
from pipeline.target_disease import EARLY
from pipeline.target_origin import BLOCKED_DOMAINS, GRADES, TOOLS
from report import frame
from report.section1 import phase_rows
from report.windows import SECTION1

# --- targets ---

TARGET_SYSTEM = """You name the molecules of a pathogen that a drug acts on to produce its effect.

kind:
- single_target: the drug acts through named molecules of the pathogen: an enzyme it inhibits (HIV-1 integrase, hepatitis C virus NS5A, Mycobacterium tuberculosis ATP synthase), a protein an antibody binds (the respiratory syncytial virus fusion protein, Clostridioides difficile toxin B), or the antigens a subunit, recombinant, mRNA or vector vaccine presents (SARS-CoV-2 spike protein, the hepatitis B surface antigen).
- whole_organism: an inactivated, live-attenuated, split or whole-cell vaccine, a phage, a microbiome or live product, or an agent acting on the organism as a whole (a membrane-disrupting antiseptic) with no single molecular target.
- unknown: you cannot tell.

targets (single_target only): each molecule with organism (the species, strain group or virus as commonly named: HIV-1, hepatitis C virus, Staphylococcus aureus, Plasmodium falciparum) and molecule (its standard name: integrase, NS5A, penicillin-binding protein 2a, fusion (F) glycoprotein, circumsporozoite protein). A multivalent vaccine lists each organism's antigen. Mark primary for the molecules that define the mechanism."""

TARGET_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["single_target", "whole_organism", "unknown"]},
        "targets": {"type": "array", "items": {
            "type": "object",
            "properties": {"organism": {"type": "string"}, "molecule": {"type": "string"},
                           "primary": {"type": "boolean"}},
            "required": ["organism", "molecule", "primary"], "additionalProperties": False}},
    },
    "required": ["kind", "targets"],
    "additionalProperties": False,
}


def render_target(p: dict) -> str:
    return (f"Drug: {p['name']}\nModality: {p['modality'] or 'unknown'}\nIntervention strings: {'; '.join(p['strings'])}"
            f"\nDeveloped for: {'; '.join(p['diseases']) or 'no named disease'}\nTrial titles: {' | '.join(p['titles'])}")


def validate_target(p: dict, out: dict) -> None:
    if (out["kind"] == "single_target") != bool(out["targets"]):
        raise ValueError(f"kind {out['kind']} with {len(out['targets'])} targets")
    if out["targets"] and not any(t["primary"] for t in out["targets"]):
        raise ValueError("no primary target")


TARGET_TASK = llm.Task(name="pathogen_target", prompt_version="v1", schema_version="v1", system=TARGET_SYSTEM,
                       schema=TARGET_SCHEMA, render=render_target, validate=validate_target, subject_type="moiety",
                       model="claude-opus-5-5", effort="medium", max_tokens=2000)

MERGE_SYSTEM = """You are given the molecule names one organism's drugs were said to act on. Several can name the same molecule (gp120 and envelope glycoprotein gp120; F protein and fusion glycoprotein; NS5B and NS5B RNA-dependent RNA polymerase). Give each name the canonical name of its molecule: the shortest standard name, the same for every name of one molecule. Names of different molecules keep different canonical names; a domain or subunit of a larger molecule is its own molecule only when drugs target it as such."""

MERGE_SCHEMA = {
    "type": "object",
    "properties": {"names": {"type": "array", "items": {
        "type": "object", "properties": {"name": {"type": "string"}, "canonical": {"type": "string"}},
        "required": ["name", "canonical"], "additionalProperties": False}}},
    "required": ["names"],
    "additionalProperties": False,
}


def render_merge(p: dict) -> str:
    return f"Organism: {p['organism']}\nNames:\n" + "\n".join(f"- {n}" for n in p["names"])


def validate_merge(p: dict, out: dict) -> None:
    if sorted(n["name"] for n in out["names"]) != sorted(p["names"]):
        raise ValueError("names not covered exactly once")


MERGE_TASK = llm.Task(name="pathogen_target_merge", prompt_version="v1", schema_version="v1", system=MERGE_SYSTEM,
                      schema=MERGE_SCHEMA, render=render_merge, validate=validate_merge, subject_type="organism",
                      effort="low", max_tokens=8000)
ORGANISM_SYNONYMS_MIN = 2  # an organism whose drugs name fewer molecules than this needs no merge


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def target_key(organism: str, molecule: str) -> str:
    """The key of one pathogen molecule: organism and canonical molecule name, lower-case, punctuation as spaces."""
    return f"{norm(organism)} | {norm(molecule)}"


def canonical_names(decided: list[tuple[str, int, dict]]) -> dict[tuple[str, str], str]:
    """(organism key, molecule as given) -> canonical molecule name, from MERGE_TASK decisions keyed by organism."""
    return {(org, n["name"]): n["canonical"] for org, _, out in decided for n in out["names"]}


def targets(_args) -> None:
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT m.moiety_id, m.name, m.modality,
                   (SELECT array_agg(DISTINCT d.display_name) FROM preclin.drug_moiety dm
                    JOIN preclin.drug d USING (drug_id) WHERE dm.moiety_id = m.moiety_id),
                   (SELECT array_agg(DISTINCT o.label ORDER BY o.label) FROM preclin.dev_program p
                    JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = p.mondo_id
                    WHERE p.moiety_id = m.moiety_id AND p.n_industry_trials > 0),
                   (SELECT array_agg(t.brief_title ORDER BY t.latest DESC NULLS LAST) FROM (
                      SELECT c.brief_title, max(c.start_date) AS latest FROM preclin.ctgov_study_moiety sm
                      JOIN preclin.ctgov_study c USING (nct_id) WHERE sm.moiety_id = m.moiety_id
                      GROUP BY c.brief_title ORDER BY latest DESC NULLS LAST LIMIT 3) t)
            FROM preclin.moiety m WHERE m.target_kind = 'pathogen'""")
        items = {str(m): {"name": n, "modality": mod, "strings": sorted(s or [])[:8], "diseases": d or [],
                          "titles": t or []} for m, n, mod, s, d, t in cur.fetchall()}
    decided = llm.decisions(llm.run(TARGET_TASK, items))
    named = defaultdict(set)
    for _, _, out in decided:
        for t in out["targets"]:
            named[norm(t["organism"])].add(t["molecule"])
    merge_items = {org: {"organism": org, "names": sorted(ns)} for org, ns in named.items()
                   if len(ns) >= ORGANISM_SYNONYMS_MIN}
    canon = canonical_names(llm.decisions(llm.run(MERGE_TASK, merge_items))) if merge_items else {}
    kinds, rows = [], []
    for mid, did, out in decided:
        kinds.append((int(mid), out["kind"], did))
        seen = set()
        for t in out["targets"]:
            org = norm(t["organism"])
            k = target_key(t["organism"], canon.get((org, t["molecule"]), t["molecule"]))
            if k not in seen:
                seen.add(k)
                rows.append((int(mid), k, t["organism"], canon.get((org, t["molecule"]), t["molecule"]),
                             t["primary"], did))
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM preclin.pathogen_target")
        cur.execute("DELETE FROM preclin.pathogen_entity")
        execute_values(cur, "INSERT INTO preclin.pathogen_entity (moiety_id, kind, llm_decision_id) VALUES %s", kinds)
        execute_values(cur, """INSERT INTO preclin.pathogen_target (moiety_id, target_key, organism, molecule,
                                 is_primary, llm_decision_id) VALUES %s ON CONFLICT DO NOTHING""", rows)
        conn.commit()
    print(f"entities={len(items)} kinds={pd.Series([k for _, k, _ in kinds]).value_counts().to_dict()} "
          f"target rows={len(rows)} distinct targets={len({r[1] for r in rows})} organisms merged={len(merge_items)}")


# --- organisms ---

ORGANISM_SYSTEM = """You say what kind of pathogen each named organism is.

kind:
- virus
- bacterium (mycobacteria and chlamydiae included)
- fungus (yeasts and moulds, Pneumocystis included)
- parasite (protozoa such as Plasmodium, Leishmania or Trypanosoma, and helminths)
- other: a toxin, a prion, or a name that is no single organism or group of one kind."""

ORGANISM_SCHEMA = {
    "type": "object",
    "properties": {"kind": {"type": "string", "enum": ["virus", "bacterium", "fungus", "parasite", "other"]}},
    "required": ["kind"],
    "additionalProperties": False,
}

ORGANISM_TASK = llm.Task(name="pathogen_organism", prompt_version="v1", schema_version="v1", system=ORGANISM_SYSTEM,
                         schema=ORGANISM_SCHEMA, render=lambda p: f"Organism: {p['organism']}",
                         subject_type="organism", effort="low", max_tokens=1000)


def organisms(_args) -> None:
    names = frame.query("SELECT organism FROM preclin.pathogen_target")
    first = {}
    for o in names.organism:
        first.setdefault(norm(o), o)
    items = {k: {"organism": o} for k, o in first.items()}
    decided = llm.decisions(llm.run(ORGANISM_TASK, items))
    rows = [(k, first[k], out["kind"], did) for k, did, out in decided]
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM preclin.pathogen_organism")
        execute_values(cur, "INSERT INTO preclin.pathogen_organism (organism_key, organism, kind, llm_decision_id) "
                            "VALUES %s", rows)
        conn.commit()
    print(f"organisms={len(items)} decided={len(rows)} kinds={pd.Series([r[2] for r in rows]).value_counts().to_dict()}")


# --- build ---

MOLECULE_SQL = """SELECT pt.target_key, pt.organism, pt.molecule, p.program_id, p.moiety_id, p.mondo_id
                  FROM preclin.pathogen_target pt JOIN preclin.dev_program p USING (moiety_id)
                  JOIN preclin.mondo_bio_area a ON a.mondo_id = p.mondo_id
                  WHERE pt.is_primary AND a.bio_area = 'infectious_disease'"""
FIRST_APPROVAL_SQL = """SELECT moiety_id, min(approved) AS first_fda_approval FROM (
                            SELECT am.moiety_id, s.status_date AS approved
                            FROM preclin.fda_application_moiety am
                            JOIN preclin.fda_submission s ON s.appl_no = am.appl_no
                            WHERE s.submission_type = 'ORIG' AND s.status = 'AP' AND am.biosimilar_of IS NULL
                            UNION ALL
                            SELECT p.moiety_id, CASE WHEN a.date_basis = 'before_letters' THEN DATE '1900-01-01'
                                                     ELSE a.first_approval_date END
                            FROM preclin.dev_program p JOIN preclin.dev_program_approval a USING (program_id)
                            WHERE a.approved = 'yes') x
                        GROUP BY 1"""


def first_approvals() -> pd.Series:
    """moiety_id -> its first FDA approval for any disease: the earlier of its first original approval in Drugs@FDA
    and the first approval judged for any of its programs (which covers vaccines and other CBER biologics, absent from
    Drugs@FDA; an approval dated only as before the first letters read counts as 1900)."""
    a = frame.query(FIRST_APPROVAL_SQL)
    return pd.to_datetime(a.set_index("moiety_id").first_fda_approval)


def molecule_approvals(pt: pd.DataFrame, by: str = "target_key") -> pd.DataFrame:
    """`by` -> first_fda_approval: the first approval of any entity in `pt` (preclin.pathogen_target primary rows)."""
    first = first_approvals()
    return pt.assign(first_fda_approval=pt.moiety_id.map(first)).groupby(by).first_fda_approval.min().reset_index()


def entries() -> pd.DataFrame:
    """program_id -> date of its first Phase 2 or Phase 3 entry, entered rather than skipped, vaccines included
    (pipeline.target_disease.entries leaves them out)."""
    snap = frame.snapshot()
    rows = phase_rows(frame.programs(), frame.program_trials(), snap, window=(EARLY, snap), vaccines=True)
    rows = rows[rows.phase.isin([2, 3]) & ~rows.credited]
    return rows.groupby("program_id").entry.min().rename("entry").reset_index()


def pathogen_molecules(programs: pd.DataFrame, entry: pd.DataFrame, approvals: pd.DataFrame) -> pd.DataFrame:
    """One row per target_key from the infectious-disease programs on each molecule (MOLECULE_SQL rows), the first
    Phase 2 or 3 entry of each program and the first FDA approval of any entity on each molecule (APPROVAL_SQL rows):
    organism, molecule, first_entry with its disease and entity, programs, first_fda_approval and
    established_at_entry (that approval came before the first entry)."""
    d = programs.merge(entry, on="program_id").sort_values(["entry", "program_id"])
    g = d.groupby("target_key")
    out = g.agg(organism=("organism", "first"), molecule=("molecule", "first"), first_entry=("entry", "min"),
                first_mondo_id=("mondo_id", "first"), first_moiety_id=("moiety_id", "first"),
                programs=("program_id", "nunique")).reset_index()
    out = out.merge(approvals[["target_key", "first_fda_approval"]], on="target_key", how="left")
    out["first_fda_approval"] = pd.to_datetime(out.first_fda_approval)
    out["established_at_entry"] = out.first_fda_approval.notna() & (out.first_fda_approval < pd.to_datetime(out.first_entry))
    return out


def build(_args) -> None:
    primary = frame.query("SELECT moiety_id, target_key FROM preclin.pathogen_target WHERE is_primary")
    hub = pathogen_molecules(frame.query(MOLECULE_SQL), entries(), molecule_approvals(primary))
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE keep (target_key text) ON COMMIT DROP")
        execute_values(cur, "INSERT INTO keep VALUES %s", [(k,) for k in hub.target_key])
        cur.execute("""DELETE FROM preclin.pathogen_molecule t WHERE NOT EXISTS
                         (SELECT 1 FROM keep k WHERE k.target_key = t.target_key)
                       AND NOT EXISTS (SELECT 1 FROM preclin.pathogen_molecule_origin o
                                       WHERE o.target_key = t.target_key)""")
        cur.execute("UPDATE preclin.pathogen_molecule SET current = false")
        execute_values(cur, """INSERT INTO preclin.pathogen_molecule AS t (target_key, organism, molecule, first_entry,
                                 first_mondo_id, first_moiety_id, programs, first_fda_approval, established_at_entry,
                                 current) VALUES %s
                               ON CONFLICT (target_key) DO UPDATE SET organism = EXCLUDED.organism,
                                 molecule = EXCLUDED.molecule, first_entry = EXCLUDED.first_entry,
                                 first_mondo_id = EXCLUDED.first_mondo_id, first_moiety_id = EXCLUDED.first_moiety_id,
                                 programs = EXCLUDED.programs, first_fda_approval = EXCLUDED.first_fda_approval,
                                 established_at_entry = EXCLUDED.established_at_entry, current = true""",
                       [(r.target_key, r.organism, r.molecule, pd.Timestamp(r.first_entry).date(), r.first_mondo_id,
                         int(r.first_moiety_id), int(r.programs),
                         r.first_fda_approval.date() if pd.notna(r.first_fda_approval) else None,
                         bool(r.established_at_entry), True) for r in hub.itertuples()])
        cur.execute(ESTABLISHED_BY_LICENCE_SQL)
        conn.commit()
    win = hub.first_entry.between(pd.Timestamp(SECTION1[0]), pd.Timestamp(SECTION1[1]))
    print(f"{len(hub):,} molecules; established at entry {int(hub.established_at_entry.sum()):,}; in the window "
          f"{int(win.sum()):,} ({int((win & hub.established_at_entry).sum()):,} established)")


# --- licences ---

ESTABLISHED_BY_LICENCE_SQL = """UPDATE preclin.pathogen_molecule
                                SET established_at_entry = coalesce(first_fda_approval < first_entry, false)
                                    OR coalesce(prior_licence_year < extract(year FROM first_entry), false)"""

LICENCE_SYSTEM = """You check whether a product acting on a pathogen molecule had already been licensed or approved by the US FDA before a given year.

Count a product only if this molecule is its defined active ingredient or antigen: the antigen of a subunit, polysaccharide, conjugate, recombinant, virus-like-particle or split vaccine whose potency is defined by it (an inactivated influenza vaccine counts for haemagglutinin); the molecule an antimicrobial or antibody acts on. A live or whole-cell vaccine does not count for a single molecule of it, and a diagnostic test or assay does not count at all. The same molecule of another strain, serotype or lineage of the same species counts (an earlier seasonal influenza vaccine counts for a new lineage's haemagglutinin); the same kind of molecule in a different species does not. A product licensed and later withdrawn counts.

licensed: true if such a product was FDA-licensed or approved before the cutoff year.
product: its name; year: the year of its first US licence or approval; empty and null when not licensed.
quote: verbatim text from a source you retrieved that gives the licence and its year; empty when not licensed.
sources: the URLs or PMIDs (PMID:n) of those sources; empty when not licensed."""

LICENCE_SCHEMA = {
    "type": "object",
    "properties": {"licensed": {"type": "boolean"}, "product": {"type": "string"},
                   "year": {"type": ["integer", "null"]}, "quote": {"type": "string"},
                   "sources": {"type": "array", "items": {"type": "string"}}},
    "required": ["licensed", "product", "year", "quote", "sources"],
    "additionalProperties": False,
}


def render_licence(p: dict) -> str:
    return f"Organism: {p['organism']}\nMolecule: {p['molecule']}\nCutoff year: {p['cutoff_year']}"


def validate_licence(p: dict, out: dict) -> None:
    """Raise ValueError when a licence answer breaks a rule (pipeline.llm stores it invalid)."""
    if not out["licensed"]:
        if out["product"].strip() or out["year"] is not None or out["quote"].strip() or out["sources"]:
            raise ValueError("an unlicensed answer carries a product, year, quote or source")
        return
    if not out["product"].strip() or out["year"] is None or not out["quote"].strip() or not out["sources"]:
        raise ValueError("a licensed answer needs a product, year, quote and source")
    if out["year"] >= p["cutoff_year"]:
        raise ValueError(f"licensed {out['year']}, not before {p['cutoff_year']}")
    retrieved = {llm.norm_url(u) for u in out.get("retrieved_urls", [])}
    for s in out["sources"]:
        if not s.startswith("PMID:") and llm.norm_url(s) not in retrieved:
            raise ValueError(f"cites a source it did not retrieve: {s}")


LICENCE_TASK = llm.Task(name="pathogen_molecule_licence", prompt_version="v2", schema_version="v1",
                        system=LICENCE_SYSTEM, schema=LICENCE_SCHEMA, render=render_licence,
                        validate=validate_licence, subject_type="pathogen_molecule", model="claude-sonnet-5",
                        effort="medium", max_tokens=8000, tools=TOOLS)
LICENCE_PASSES = 3
LICENCE_SQL = """SELECT target_key, organism, molecule, first_entry FROM preclin.pathogen_molecule
                 WHERE current AND first_entry BETWEEN %s AND %s
                   AND NOT (first_fda_approval IS NOT NULL AND first_fda_approval < first_entry)"""


def licences(_args) -> None:
    """Ask LICENCE_TASK of every window molecule the approval records do not already establish, up to LICENCE_PASSES
    times for answers that fail validation, and mark a molecule established when a product was licensed before its
    first entry year."""
    q = frame.query(LICENCE_SQL, SECTION1)
    items = {r.target_key: {"organism": r.organism, "molecule": r.molecule,
                            "cutoff_year": pd.Timestamp(r.first_entry).year} for r in q.itertuples()}
    decided, todo = [], items
    for _ in range(LICENCE_PASSES):
        if not todo:
            break
        new = llm.decisions(llm.run(LICENCE_TASK, todo))
        decided += new
        todo = {k: v for k, v in todo.items() if k not in {d[0] for d in new}}
    rows = [(k, o["year"] if o["licensed"] else None, o["product"].strip() or None, did) for k, did, o in decided]
    with llm.connect() as conn, conn.cursor() as cur:
        execute_values(cur, """UPDATE preclin.pathogen_molecule t SET prior_licence_year = v.year,
                                 prior_licence_product = v.product, prior_licence_decision_id = v.did
                               FROM (VALUES %s) AS v(target_key, year, product, did)
                               WHERE t.target_key = v.target_key""", rows,
                       template="(%s, %s::integer, %s, %s::bigint)")
        cur.execute(ESTABLISHED_BY_LICENCE_SQL)
        conn.commit()
    print(f"checked={len(items)} answered={len(decided)} licensed={sum(1 for r in rows if r[1] is not None)} "
          f"unanswered={len(todo)}")


# --- label ---

ORIGINS = ["pathogen_genetics", "target_biochemistry", "resistance_or_escape", "earlier_drug_elsewhere",
           "whole_cell_screen", "protective_immunity", "animal_infection_model", "unclear"]
RECORD_ORIGIN = "earlier_drug_on_target"  # a molecule an FDA-approved drug already acted on, from the record
DEFINITIONS = """- pathogen_genetics: deleting, silencing or mutating the gene in the pathogen showed the molecule is needed for its growth, replication, virulence or transmission.
- target_biochemistry: the molecule's function or structure, worked out biochemically or structurally (a viral protease or polymerase characterised in vitro, a crystal structure with a druggable pocket), made it the target.
- resistance_or_escape: resistance mutations to earlier drugs, or antibody escape variants, pointed to the molecule or to a new site on it.
- earlier_drug_elsewhere: a drug on the same molecule in a related organism, or one used only outside the US, was already in use, and this program extends it to this organism or market.
- whole_cell_screen: the compound was found by a screen against the whole organism or infected cells with no target in mind; the molecule was identified afterwards.
- protective_immunity: immunity in people, or human antibodies, against the molecule went with protection (natural infection, a correlate of protection, convalescent or monoclonal antibodies) and proposed it as an antigen or antibody target.
- animal_infection_model: immunising with, or blocking, the molecule protected animals in an infection or challenge model.
- unclear: no source dated before the cutoff settles it."""

LABEL_SYSTEM = f"""You work out what first proposed a pathogen molecule as the target of a drug or vaccine: the evidence that made someone think acting on that molecule would treat or prevent infection, before any drug or vaccine on it was tested in patients. No drug acting on this molecule was FDA-approved before the cutoff. You are given the organism, the molecule, the disease of its first trial, the cutoff year (the year it was first tested in Phase 2 or 3) and the first program that tested it. Search and read the web. Only a source dated before the cutoff year counts: a later history or review is not evidence of what proposed it at the time and must not be cited.

origin: one of
{DEFINITIONS}

grade: stated (a source says why the molecule was chosen), pattern (a source shows the reasoning without saying so), none (unclear).
origin_year: the publication year of the source behind the origin; null when unclear.
quote: verbatim text from a cited source that supports the origin; empty when unclear.
sources: the URLs or PMIDs (PMID:n) you retrieved and cite, each dated before the cutoff; source_years their publication years in the same order; empty when unclear."""

LABEL_SCHEMA = {
    "type": "object",
    "properties": {"origin": {"type": "string", "enum": ORIGINS}, "grade": {"type": "string", "enum": GRADES},
                   "origin_year": {"type": ["integer", "null"]}, "quote": {"type": "string"},
                   "sources": {"type": "array", "items": {"type": "string"}},
                   "source_years": {"type": "array", "items": {"type": "integer"}}},
    "required": ["origin", "grade", "origin_year", "quote", "sources", "source_years"],
    "additionalProperties": False,
}


def render_label(p: dict) -> str:
    fp = p["first_program"]
    return (f"Organism: {p['organism']}\nMolecule: {p['molecule']}\nDisease of the first trial: {p['disease']}\n"
            f"Cutoff year: {p['cutoff_year']}\nFirst program: {fp['entity']} (sponsor {fp['sponsor'] or 'unknown'}, "
            f"entered Phase {fp['phase']} on {fp['entry']})")


def validate_label(p: dict, out: dict) -> None:
    """Raise ValueError when a label breaks a rule (pipeline.llm stores it invalid)."""
    if (out["origin"] == "unclear") != (out["grade"] == "none"):
        raise ValueError(f"origin {out['origin']} with grade {out['grade']}")
    if out["grade"] == "none":
        if out["quote"].strip() or out["sources"] or out["source_years"] or out["origin_year"] is not None:
            raise ValueError("an unclear label carries a quote, sources or a year")
        return
    if not out["quote"].strip() or not out["sources"] or len(out["sources"]) != len(out["source_years"]):
        raise ValueError("a graded label needs a quote and dated sources")
    retrieved = {llm.norm_url(u) for u in out.get("retrieved_urls", [])}
    for s, y in zip(out["sources"], out["source_years"]):
        if not s.startswith("PMID:") and llm.norm_url(s) not in retrieved:
            raise ValueError(f"cites a source it did not retrieve: {s}")
        if y >= p["cutoff_year"]:
            raise ValueError(f"{s} dated {y}, not before {p['cutoff_year']}")
    if out["origin_year"] not in out["source_years"]:
        raise ValueError(f"origin_year {out['origin_year']} is not a cited source's year")


LABEL_TASK = llm.Task(name="pathogen_molecule_origin", prompt_version="v1", schema_version="v1", system=LABEL_SYSTEM,
                      schema=LABEL_SCHEMA, render=render_label, validate=validate_label,
                      subject_type="pathogen_molecule", model="claude-opus-5-5", effort="medium",
                      max_tokens=16000, tools=TOOLS)
LABEL_PASSES = 3
CONTEXT = ("first_program",)

WINDOW_SQL = """SELECT t.target_key, t.organism, t.molecule, t.first_entry, t.established_at_entry,
                       coalesce(extract(year FROM t.first_fda_approval)::int, t.prior_licence_year) AS established_year,
                       o.label AS disease, m.name AS entity, t.first_moiety_id
                FROM preclin.pathogen_molecule t
                JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = t.first_mondo_id
                JOIN preclin.moiety m ON m.moiety_id = t.first_moiety_id
                WHERE t.current AND t.first_entry BETWEEN %s AND %s"""
FIRST_TRIAL_SQL = """SELECT DISTINCT ON (p.moiety_id, p.mondo_id) p.moiety_id, p.mondo_id, s.lead_sponsor, dt.phase
                     FROM preclin.dev_program p JOIN preclin.dev_program_trial dt USING (program_id)
                     JOIN preclin.ctgov_study s USING (nct_id)
                     WHERE dt.phase IN (2, 3) AND s.lead_sponsor_class = 'INDUSTRY'
                     ORDER BY p.moiety_id, p.mondo_id, s.start_date NULLS LAST"""


def label_items(window: pd.DataFrame) -> dict[str, dict]:
    """One labelling payload per window molecule not established at entry and not yet labelled at its cutoff year (a
    molecule never answered, not_reached, or holding a record origin it no longer has, is asked again)."""
    done = frame.query("""SELECT target_key, cutoff_year FROM preclin.pathogen_molecule_origin
                          WHERE origin <> 'not_reached' AND grade <> 'record'""")
    done = dict(zip(done.target_key, done.cutoff_year))
    first_mondo = frame.query("SELECT target_key, first_mondo_id FROM preclin.pathogen_molecule")
    first_mondo = dict(zip(first_mondo.target_key, first_mondo.first_mondo_id))
    trial = frame.query(FIRST_TRIAL_SQL).set_index(["moiety_id", "mondo_id"])
    items = {}
    for r in window[~window.established_at_entry].itertuples():
        cutoff = pd.Timestamp(r.first_entry).year
        if done.get(r.target_key) == cutoff:
            continue
        k = (r.first_moiety_id, first_mondo[r.target_key])
        f = trial.loc[k] if k in trial.index else None
        items[r.target_key] = {
            "organism": r.organism, "molecule": r.molecule, "disease": r.disease, "cutoff_year": cutoff,
            "first_program": {"entity": r.entity, "sponsor": f["lead_sponsor"] if f is not None else None,
                              "phase": int(f["phase"]) if f is not None else 2, "entry": str(r.first_entry)}}
    return items


def label(args) -> None:
    """Record the established window molecules as earlier_drug_on_target from the FDA record, and label the others,
    asking again up to LABEL_PASSES times for answers that fail validation; with --model, another model labels under
    the same prompt (molecules the default model refuses), each decision recording its model."""
    window = frame.query(WINDOW_SQL, SECTION1)
    record = [(r.target_key, pd.Timestamp(r.first_entry).year, RECORD_ORIGIN, int(r.established_year), "record", [],
               None, None, "not_checked") for r in window[window.established_at_entry].itertuples()]
    items = label_items(window)
    task = dataclasses.replace(LABEL_TASK, model=args.model) if getattr(args, "model", None) else LABEL_TASK
    decided, todo = [], items
    for _ in range(LABEL_PASSES):
        if not todo:
            break
        new = llm.decisions(llm.run(task, todo, context=CONTEXT))
        decided += new
        done = {k for k, _, _ in new}
        todo = {k: v for k, v in todo.items() if k not in done}
    rows = record + [(k, items[k]["cutoff_year"], o["origin"], o["origin_year"], o["grade"], o["sources"],
                      o["quote"].strip() or None, did, "not_checked") for k, did, o in decided]
    rows += [(k, items[k]["cutoff_year"], "not_reached", None, "none", [], None, None, "not_checked") for k in todo]
    with llm.connect() as conn, conn.cursor() as cur:
        execute_values(cur, """INSERT INTO preclin.pathogen_molecule_origin AS o (target_key, cutoff_year, origin,
                                 origin_year, grade, sources, quote, llm_decision_id, check_outcome) VALUES %s
                               ON CONFLICT (target_key) DO UPDATE SET cutoff_year = EXCLUDED.cutoff_year,
                                 origin = EXCLUDED.origin, origin_year = EXCLUDED.origin_year, grade = EXCLUDED.grade,
                                 sources = EXCLUDED.sources, quote = EXCLUDED.quote,
                                 llm_decision_id = EXCLUDED.llm_decision_id, check_outcome = EXCLUDED.check_outcome,
                                 check_decision_id = NULL""", rows)
        conn.commit()
    print(f"window={len(window)} record={len(record)} to label={len(items)} labelled={len(decided)} "
          f"not reached={len(todo)}")


# --- check ---

CHECK_SYSTEM = f"""You verify one label of what first proposed a pathogen molecule as a drug or vaccine target. You are given the label (origin, grade, quote, sources and their years) and the cutoff year. Fetch each cited source (search for another copy if a page will not open) and answer:
quote_found: yes if the quote, or the sentence it closely paraphrases, is in a cited source; no if not; could_not_open if no copy could be read.
year_ok: yes if every cited source is dated before the cutoff year; no if any is in or after it; unknown if a date could not be read.
origin_follows: yes if the quote supports the origin under its definition; no if it does not.

Origins:
{DEFINITIONS}"""

CHECK_SCHEMA = {
    "type": "object",
    "properties": {"quote_found": {"type": "string", "enum": ["yes", "no", "could_not_open"]},
                   "year_ok": {"type": "string", "enum": ["yes", "no", "unknown"]},
                   "origin_follows": {"type": "string", "enum": ["yes", "no"]}, "note": {"type": "string"}},
    "required": ["quote_found", "year_ok", "origin_follows", "note"],
    "additionalProperties": False,
}
CHECK_TOOLS = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 4, "blocked_domains": BLOCKED_DOMAINS},
               {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 6, "blocked_domains": BLOCKED_DOMAINS}]


def render_check(p: dict) -> str:
    return (f"Organism: {p['organism']}\nMolecule: {p['molecule']}\nCutoff year: {p['cutoff_year']}\nOrigin: "
            f"{p['origin']}\nGrade: {p['grade']}\nQuote: {p['quote']}\nSources: "
            + "; ".join(f"{s} ({y})" for s, y in zip(p["sources"], p["source_years"])))


CHECK_TASK = llm.Task(name="pathogen_molecule_origin_check", prompt_version="v1", schema_version="v1",
                      system=CHECK_SYSTEM, schema=CHECK_SCHEMA, render=render_check,
                      subject_type="pathogen_molecule", model="claude-sonnet-5", effort="medium",
                      max_tokens=8000, tools=CHECK_TOOLS)


def outcome(out: dict) -> str:
    """supported when every field holds, unverified when a source could not be opened or dated and nothing failed,
    else unsupported."""
    if "no" in (out["quote_found"], out["year_ok"], out["origin_follows"]):
        return "unsupported"
    if out["quote_found"] == "could_not_open" or out["year_ok"] == "unknown":
        return "unverified"
    return "supported"


CHECK_SQL = """SELECT o.target_key, o.cutoff_year, o.origin, o.grade, o.quote, o.sources, t.organism, t.molecule,
                      d.parsed_output->'source_years' AS source_years
               FROM preclin.pathogen_molecule_origin o JOIN preclin.pathogen_molecule t USING (target_key)
               JOIN pv_evidence.llm_decision d ON d.llm_decision_id = o.llm_decision_id
               WHERE o.check_outcome = 'not_checked' AND o.grade IN ('stated', 'pattern')"""


def check(_args) -> None:
    q = frame.query(CHECK_SQL)
    items = {r.target_key: {"organism": r.organism, "molecule": r.molecule, "cutoff_year": int(r.cutoff_year),
                            "origin": r.origin, "grade": r.grade, "quote": r.quote, "sources": list(r.sources),
                            "source_years": list(r.source_years)} for r in q.itertuples()}
    decided = llm.decisions(llm.run(CHECK_TASK, items)) if items else []
    rows = [(k, outcome(o), did) for k, did, o in decided]
    with llm.connect() as conn, conn.cursor() as cur:
        execute_values(cur, """UPDATE preclin.pathogen_molecule_origin o SET check_outcome = v.outcome,
                                 check_decision_id = v.did,
                                 origin = CASE WHEN v.outcome = 'supported' THEN o.origin ELSE 'unclear' END,
                                 grade = CASE WHEN v.outcome = 'supported' THEN o.grade ELSE 'none' END
                               FROM (VALUES %s) AS v(target_key, outcome, did)
                               WHERE o.target_key = v.target_key""", rows)
        conn.commit()
    print(f"checked={len(rows)} outcomes={pd.Series([r[1] for r in rows]).value_counts().to_dict()}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("targets", targets), ("organisms", organisms), ("build", build), ("licences", licences),
                     ("label", label), ("check", check)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name == "label":
            p.add_argument("--model", default=None, help="label with this model instead of the task's (refused ones)")
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
