-- preclin.disease_class: a disease MONDO files under infection is infectious only when a pathogen present in the
-- patient causes it (pipeline.disease_genetics infection-check); the rest take the genetic rules.

BEGIN;
SET LOCAL lock_timeout = '3s';

COMMENT ON COLUMN preclin.disease_class.class IS
    'The first that applies: grouping (MONDO marks it a disease grouping); cancer (MONDO cancer or disease area oncology, its targets in the tumour''s somatic genome, unless it is an inherited cancer syndrome); infectious (filed under MONDO infectious disease or disease area infectious_disease, and caused by a pathogen present in the patient by task disease_infectious_cause, or with at least half its drug programs acting on a pathogen; its targets lie in the pathogen''s genome); chromosomal (under MONDO''s chromosomal disorders); then from curated OMIM, HPO, Orphanet and MONDO causal genes or, where they say nothing, task disease_genetic_cause: monogenic, mendelian_heterogeneous (one gene per family, different genes in different families), mendelian_gene_unknown, complex_with_monogenic_forms (mostly not single-gene, with rare monogenic forms), complex (no recognised monogenic form), acquired (an environmental, toxic, infectious, traumatic, autoimmune-trigger or other non-germline process, with no inherited form) or grouping; unclassified when nothing reads it. A disease filed under infection that task disease_infectious_cause reads as not caused by a pathogen (idiopathic pulmonary fibrosis, autoimmune encephalitis, post-infectious syndromes) takes these genetic rules.';
COMMENT ON COLUMN preclin.disease_class.basis IS 'curated (an ontology root, a MONDO subset or a curated genetic record decides it), model (task disease_genetic_cause decides it, or for infectious, task disease_infectious_cause) or none (unclassified).';

COMMIT;
