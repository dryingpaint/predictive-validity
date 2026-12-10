"""The family and cell location of every human protein-coding gene, from UniProt -> preclin.protein_class.

    python -m pipeline.protein_class load

Downloads UniProt's reviewed human entries once into .cache/uniprot, named by the
UniProt release, which is recorded in preclin.evidence_source_release; later loads
read the newest cached copy. Each HGNC gene takes the first of its UniProt
accessions that is a reviewed human entry. The family and location follow from
UniProt's curated keywords, EC numbers and family names alone (FAMILY_RULES,
location), so they hold whether or not anyone has made a drug for the protein.
"""
from __future__ import annotations

import argparse
import csv
import glob
import os

import requests
from psycopg2.extras import execute_values

from pipeline import llm

URL = ("https://rest.uniprot.org/uniprotkb/stream?query=organism_id:9606+AND+reviewed:true&format=tsv"
       "&fields=accession,gene_primary,keywordid,ec,protein_families")
CACHE = os.path.join(llm.REPO, ".cache", "uniprot")

GPCR, ION_CHANNEL, KINASE, TRANSPORT, DNA_BINDING, TRANSCRIPTION, RECEPTOR = (
    "KW-0297", "KW-0407", "KW-0418", "KW-0813", "KW-0238", "KW-0805", "KW-0675")
LIGANDS = {"KW-0372", "KW-0202", "KW-0339"}  # hormone, cytokine, growth factor
TRANSMEMBRANE, GPI_ANCHOR, CELL_MEMBRANE, SECRETED = "KW-0812", "KW-0336", "KW-1003", "KW-0964"

# The family of a protein is the first rule it meets, from the most specific to the broadest: a receptor tyrosine
# kinase is a kinase, a nuclear receptor is not counted with the other transcription factors, and a transporter
# is a membrane protein that carries something across it.
FAMILY_RULES = [
    ("gpcr", lambda kw, ec, fam: GPCR in kw),
    ("ion_channel", lambda kw, ec, fam: ION_CHANNEL in kw),
    ("nuclear_receptor", lambda kw, ec, fam: "nuclear hormone receptor family" in fam),
    ("kinase", lambda kw, ec, fam: KINASE in kw),
    ("enzyme", lambda kw, ec, fam: bool(ec)),
    ("transporter", lambda kw, ec, fam: TRANSPORT in kw and TRANSMEMBRANE in kw),
    ("transcription_factor", lambda kw, ec, fam: DNA_BINDING in kw and TRANSCRIPTION in kw),
    ("receptor", lambda kw, ec, fam: RECEPTOR in kw),
    ("ligand", lambda kw, ec, fam: bool(LIGANDS & kw)),
]


def family(kw: set[str], ec: str, fam: str) -> str:
    return next((name for name, rule in FAMILY_RULES if rule(kw, ec, fam.lower())), "other")


def location(kw: set[str]) -> str:
    """cell_surface: anchored in the plasma membrane by a transmembrane segment or GPI, so an antibody can reach it;
    secreted: released from the cell and not membrane-bound; intracellular: everything else, including proteins on
    the inner face of the plasma membrane (KRAS) and in organelle membranes. A DNA-binding protein acts in the nucleus,
    whatever minor isoform reaches the membrane (ESR1)."""
    if DNA_BINDING in kw:
        return "intracellular"
    if CELL_MEMBRANE in kw and (TRANSMEMBRANE in kw or GPI_ANCHOR in kw):
        return "cell_surface"
    if SECRETED in kw and TRANSMEMBRANE not in kw:
        return "secreted"
    return "intracellular"


def fetch() -> str:
    os.makedirs(CACHE, exist_ok=True)
    r = requests.get(URL, timeout=600)
    r.raise_for_status()
    path = os.path.join(CACHE, f"uniprot_human_{r.headers['X-UniProt-Release']}.tsv")
    if not os.path.exists(path):
        open(path, "wb").write(r.content)
    return path


def load(_args) -> None:
    cached = sorted(glob.glob(os.path.join(CACHE, "uniprot_human_*.tsv")))
    path = cached[-1] if cached else fetch()
    release = os.path.basename(path)[len("uniprot_human_"):-len(".tsv")]
    with open(path, encoding="utf-8") as f:
        entries = {e["Entry"]: e for e in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)}
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT symbol, ensembl_id, uniprot_ids FROM preclin.hgnc_gene
                       WHERE locus_group = 'protein-coding gene' ORDER BY symbol""")
        genes = cur.fetchall()
    rows = []
    for symbol, ensembl, accessions in genes:
        acc = next((a for a in accessions if a in entries), None)
        if acc is None:
            continue
        e = entries[acc]
        kw = set(e["Keyword ID"].split("; ")) - {""}
        rows.append((symbol, ensembl, acc, family(kw, e["EC number"], e["Protein families"]), location(kw)))
    with llm.connect() as conn, conn.cursor() as cur:
        rid = llm.register_release(cur, "uniprot_human_reviewed", release, URL, llm.sha256_file(path),
                                   {"n_entries": len(entries), "n_genes": len(rows)})
        cur.execute("DELETE FROM preclin.protein_class")
        execute_values(cur, """INSERT INTO preclin.protein_class (symbol, ensembl_id, uniprot_id, family, location,
                                 source_release_id) VALUES %s""", [(*r, rid) for r in rows], page_size=5000)
        conn.commit()
    print(f"UniProt {release}: entries={len(entries)} genes={len(rows)} of {len(genes)} protein-coding")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("load").set_defaults(fn=load)
    args = parser.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
