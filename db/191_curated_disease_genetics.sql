-- Curated genetic status of each MONDO disease from OMIM, the Human Phenotype Ontology's gene-disease file and
-- Orphanet: whether its causal gene is known, unknown, or it is a susceptibility, read by pipeline.disease_genetics
-- curated.

BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE TABLE preclin.curated_disease_genetics (
    mondo_id     text NOT NULL,
    source       text NOT NULL CHECK (source IN ('omim', 'orphanet')),
    source_id    text NOT NULL,
    status       text NOT NULL CHECK (status IN ('gene_known', 'gene_unknown', 'susceptibility')),
    genes        text[] NOT NULL DEFAULT '{}',
    inheritance  text[] NOT NULL DEFAULT '{}',
    release      text NOT NULL,
    PRIMARY KEY (mondo_id, source, source_id)
);
COMMENT ON TABLE preclin.curated_disease_genetics IS
    'One row per MONDO disease and each OMIM or Orphanet entry MONDO declares equivalent to it (preclin.ontology_xref equivalent), with the curated genetic status of that entry. OMIM: the entry type in OMIM''s mim2gene.txt (phenotype: molecular basis known; predominantly phenotypes: Mendelian or suspected Mendelian with the gene unknown), and for a phenotype entry the Human Phenotype Ontology genes_to_disease.txt associations (MENDELIAN genes: gene_known; only POLYGENIC: susceptibility). Orphanet: product6 gene associations whose type is a disease-causing germline mutation and whose status is assessed (gene_known), else a major susceptibility factor (susceptibility), else a Mendelian mode of inheritance in product9 with no causal gene (gene_unknown); an Orphanet entry with none of these has no row. Written by python -m pipeline.disease_genetics curated; a run replaces the table.';
COMMENT ON COLUMN preclin.curated_disease_genetics.mondo_id IS 'The MONDO disease.';
COMMENT ON COLUMN preclin.curated_disease_genetics.source IS 'omim or orphanet.';
COMMENT ON COLUMN preclin.curated_disease_genetics.source_id IS 'The equivalent entry: OMIM:<number> or Orphanet:<number>.';
COMMENT ON COLUMN preclin.curated_disease_genetics.status IS 'gene_known: a causal gene is identified; gene_unknown: inherited in a Mendelian way (or suspected to be) with no causal gene identified; susceptibility: a gene or locus only raises risk.';
COMMENT ON COLUMN preclin.curated_disease_genetics.genes IS 'Causal gene symbols the source gives (empty for gene_unknown, and for an OMIM phenotype entry without an HPO gene).';
COMMENT ON COLUMN preclin.curated_disease_genetics.inheritance IS 'Orphanet modes of inheritance (product9); empty for OMIM.';
COMMENT ON COLUMN preclin.curated_disease_genetics.release IS 'The source files'' versions: mim2gene generation date, HPO annotation version, Orphanet file date.';

COMMIT;
