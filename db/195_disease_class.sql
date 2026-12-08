-- The class of every human MONDO disease (pipeline.disease_genetics classes): where its cause lies, so analyses of
-- programs, stops and target origins can be split by it, cancer, infectious and acquired disease included.

BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE TABLE preclin.disease_class (
    mondo_id       text PRIMARY KEY,
    class          text NOT NULL CHECK (class IN ('chromosomal', 'monogenic', 'mendelian_heterogeneous',
                                                  'mendelian_gene_unknown', 'complex_with_monogenic_forms', 'complex',
                                                  'acquired', 'cancer', 'infectious', 'grouping', 'unclassified')),
    basis          text NOT NULL CHECK (basis IN ('curated', 'model', 'none')),
    mondo_release  text NOT NULL,
    method_id      text NOT NULL
);
COMMENT ON TABLE preclin.disease_class IS
    'One row per human MONDO disease term (under MONDO:0000001, outside the non-human animal branch, obsolete terms left out): where the disease''s cause lies. Written by python -m pipeline.disease_genetics classes; a run replaces the table.';
COMMENT ON COLUMN preclin.disease_class.mondo_id IS 'The MONDO term.';
COMMENT ON COLUMN preclin.disease_class.class IS
    'The first that applies: grouping (MONDO marks it a disease grouping); cancer (MONDO cancer or disease area oncology, its targets in the tumour''s somatic genome, unless it is an inherited cancer syndrome); infectious (MONDO infectious disease or disease area infectious_disease, its targets in the pathogen''s genome); chromosomal (under MONDO''s chromosomal disorders); then from curated OMIM, HPO, Orphanet and MONDO causal genes or, where they say nothing, task disease_genetic_cause: monogenic, mendelian_heterogeneous (one gene per family, different genes in different families), mendelian_gene_unknown, complex_with_monogenic_forms (mostly not single-gene, with rare monogenic forms), complex (no recognised monogenic form), acquired (an environmental, toxic, infectious, traumatic, autoimmune-trigger or other non-germline process, with no inherited form) or grouping; unclassified when nothing reads it.';
COMMENT ON COLUMN preclin.disease_class.basis IS 'curated (an ontology root, a MONDO subset or a curated genetic record decides it), model (task disease_genetic_cause decides it) or none (unclassified).';
COMMENT ON COLUMN preclin.disease_class.mondo_release IS 'The MONDO release of preclin.mondo_subset the run read.';
COMMENT ON COLUMN preclin.disease_class.method_id IS 'The method that wrote the row (pipeline.disease_genetics CLASS_METHOD).';

COMMIT;
