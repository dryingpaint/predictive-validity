-- Fixes from the target audit of 2026-12-02. A sponsor code that trials of different lead sponsors write for
-- different drugs is registered once per drug (pipeline.programs register, preclin.drug_sponsor_split). Each program
-- on a targeted entity carries the part the entity plays in it (preclin.program_role), and a target-disease pair is a
-- hypothesis only through programs where the entity acts on the disease itself; a stored pair that no longer
-- qualifies keeps its row with current false (pipeline.target_disease build).

BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE TABLE preclin.drug_sponsor_split (
    normalized_name  text NOT NULL,
    lead_sponsor     text NOT NULL,
    split_name       text NOT NULL,
    llm_decision_id  bigint NOT NULL REFERENCES pv_evidence.llm_decision,
    PRIMARY KEY (normalized_name, lead_sponsor)
);
COMMENT ON TABLE preclin.drug_sponsor_split IS
    'One row per lead sponsor whose trials write a sponsor code for a different drug than the code''s main group of sponsors (pipeline.programs register, task sponsor_code_drug): that sponsor''s interventions under the code are registered as their own preclin.drug row. Rewritten by each register.';
COMMENT ON COLUMN preclin.drug_sponsor_split.normalized_name IS 'The code as written, lower-case alphanumerics (preclin.drug.normalized_name of the main group''s row).';
COMMENT ON COLUMN preclin.drug_sponsor_split.lead_sponsor IS 'Lead sponsor (preclin.ctgov_study.lead_sponsor) whose trials mean the other drug.';
COMMENT ON COLUMN preclin.drug_sponsor_split.split_name IS 'preclin.drug.normalized_name of the row its interventions are registered under: the code followed by the group''s sponsors in brackets.';
COMMENT ON COLUMN preclin.drug_sponsor_split.llm_decision_id IS 'The sponsor_code_drug decision that grouped the code''s sponsors.';

CREATE TABLE preclin.program_role (
    moiety_id        integer NOT NULL REFERENCES preclin.moiety,
    mondo_id         text NOT NULL,
    role             text NOT NULL CHECK (role IN ('acts_on_disease', 'protects_against_other_drug', 'hormone_add_back',
                                                   'raises_other_drug_exposure', 'prevents_treatment_complication',
                                                   'other')),
    llm_decision_id  bigint NOT NULL REFERENCES pv_evidence.llm_decision,
    PRIMARY KEY (moiety_id, mondo_id)
);
COMMENT ON TABLE preclin.program_role IS
    'The part an entity with a human primary target plays in each of its programs that entered Phase 2 or 3 (pipeline.target_disease build, task program_role): only acts_on_disease programs make target-disease hypotheses. Keyed by entity and disease, so it survives a program rebuild; rewritten by each build.';
COMMENT ON COLUMN preclin.program_role.moiety_id IS 'The entity (preclin.moiety).';
COMMENT ON COLUMN preclin.program_role.mondo_id IS 'The program disease (MONDO).';
COMMENT ON COLUMN preclin.program_role.role IS
    'acts_on_disease: meant to treat, prevent or diagnose the disease through its own mechanism, alone or with other drugs; protects_against_other_drug: combined with another drug to reduce its harm (famotidine with ibuprofen for arthritis); hormone_add_back: offsets a hormone-suppressing drug (estradiol with relugolix); raises_other_drug_exposure: a pharmacokinetic booster (cedazuridine, tipiracil); prevents_treatment_complication: protects patients from a complication of another treatment while the program disease is the underlying disease (trilaciclib in small-cell lung cancer); other: an imaging or delivery agent, a vehicle.';
COMMENT ON COLUMN preclin.program_role.llm_decision_id IS 'The program_role decision.';

ALTER TABLE preclin.target_disease ADD COLUMN current boolean NOT NULL DEFAULT true;
COMMENT ON COLUMN preclin.target_disease.current IS
    'Whether the latest build found the pair (a primary target of an entity, the disease of one of its programs in which it acts on the disease that entered Phase 2 or 3). false for a pair kept only because other tables hold rows for it (a labelled origin, searches, #154 literature).';
COMMENT ON TABLE preclin.target_disease IS
    'One row per target-disease hypothesis that reached Phase 2: a human primary target (preclin.moiety_target, is_primary) and the disease of a development program on it that entered Phase 2 or 3 with an industry trial (report.section1.phase_rows) and in which the entity acts on the disease itself (preclin.program_role). Rebuilt by pipeline.target_disease build; a pair that no longer qualifies is dropped unless other tables hold rows for it, and then kept with current false.';
COMMIT;
