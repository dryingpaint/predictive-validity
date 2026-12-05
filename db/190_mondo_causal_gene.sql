-- MONDO's own disease -> causal gene assertions (has_material_basis_in_germline_mutation_in), the curated single-gene
-- cause of a monogenic disease, read from the MONDO release by pipeline.disease_genetics genes.

BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE TABLE preclin.mondo_causal_gene (
    mondo_id      text NOT NULL,
    hgnc_id       text NOT NULL CHECK (hgnc_id ~ '^HGNC:[0-9]+$'),
    symbol        text,
    source        text,
    mondo_release text NOT NULL,
    PRIMARY KEY (mondo_id, hgnc_id)
);
COMMENT ON TABLE preclin.mondo_causal_gene IS
    'One row per MONDO disease and the gene MONDO asserts its material basis is a germline variant in (relation has_material_basis_in_germline_mutation_in, RO:0004003), from the MONDO release named in mondo_release; obsolete MONDO terms are left out. Almost every disease with a row has exactly one gene: the curated single-gene cause of a monogenic disease, mostly from OMIM. Written by python -m pipeline.disease_genetics genes; a run replaces the table.';
COMMENT ON COLUMN preclin.mondo_causal_gene.mondo_id IS 'The MONDO disease.';
COMMENT ON COLUMN preclin.mondo_causal_gene.hgnc_id IS 'The causal gene, as its HGNC id.';
COMMENT ON COLUMN preclin.mondo_causal_gene.symbol IS 'The gene symbol MONDO gives with the assertion.';
COMMENT ON COLUMN preclin.mondo_causal_gene.source IS 'The source MONDO cites for the assertion (an OMIM or Orphanet id), when given.';
COMMENT ON COLUMN preclin.mondo_causal_gene.mondo_release IS 'The MONDO release the row was read from (its data-version).';

COMMIT;
