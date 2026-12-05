-- The single-drug labels of #198 widened (amendment 2026-12-04): the disease set adds the older indications (an
-- FDA-approved disease outside the atlas), why one drug is not enough is read from two approved pathways, and a
-- mean_change disease is read on standardised mean differences in patients who failed an earlier pathway
-- (question smd_crossover).

BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE preclin.mechanism_response
    DROP CONSTRAINT mechanism_response_question_check,
    DROP CONSTRAINT mechanism_response_smd_check,
    ADD CONSTRAINT mechanism_response_question_check
        CHECK (question IN ('response', 'crossover', 'events', 'rates', 'smd', 'smd_crossover', 'pair')),
    ADD CONSTRAINT mechanism_response_smd_check CHECK ((measure = 'smd') = (question IN ('smd', 'smd_crossover')));

COMMENT ON TABLE preclin.mechanism_response IS
    'One row per published estimate behind the labels of issue #198, for the diseases of preclin.disease_endpoint with status labelled: placebo-adjusted responder shares in patients naive to advanced therapy (question response), the same in patients who failed an earlier pathway beside the naive estimate it is divided by (crossover, diseases with at least two approved pathways), event hazard ratios of single drugs and of each pathway added to the background of those before it (events), the same as rate ratios for a rate endpoint (rates), standardised mean differences against placebo for a mean_change endpoint (smd, task mean_change_effect) and the same in patients who failed an earlier pathway beside the naive SMD it is divided by (smd_crossover, task mean_change_crossover, at least two approved pathways), and for each risk factor -> outcome pair the outcome-event effect of the drug that best solves the risk factor and any Mendelian randomisation estimate (pair). Found and read by an LLM with web search and fetch (one decision per disease and question, or per pair). Written by pipeline.single_target responses; a run replaces the table, or with --diseases new the rows of every disease outside the 17 registered by hand with three or more pathways.';

COMMENT ON TABLE preclin.label_indication IS
    'One row per current FDA label (preclin.fda_label) and disease of the single-drug disease set (pipeline.single_target.universe_diseases: every disease of preclin.atlas_indication and every older indication, both outside oncology and infectious disease) that the label''s Indications and Usage section treats or prevents. A label indicated for none has no row. Written by pipeline.single_target indications; a run replaces the table.';
COMMENT ON COLUMN preclin.label_indication.mondo_id IS 'The disease (pipeline.single_target.universe_diseases): the label treats it, or for a disease defined by events reduces those events (a statin reducing myocardial infarction counts for coronary artery disease; an anticoagulant reducing stroke in nonvalvular atrial fibrillation counts for atrial fibrillation).';
COMMENT ON COLUMN preclin.disease_endpoint.mondo_id IS 'The disease: a disease of the single-drug disease set (pipeline.single_target.universe_diseases), an atlas disease (preclin.atlas_indication.mondo_id, after the atlas merge rules) or an older indication.';

COMMIT;
