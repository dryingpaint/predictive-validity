-- preclin.stop_target_history: where another drug on the target worked in this disease but the stop's verdict reads
-- the target as not causal or is unclear, a reading of how that success compares with this program
-- (pipeline.target_history label, task worked_here_comparison). The verdict reading also covers no_target stops.

BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE preclin.stop_target_history
    ADD COLUMN comparison text CHECK (comparison IN ('not_same_disease', 'not_target_effect', 'wrong_patients',
                                                     'wrong_stage_or_timing', 'drug_inadequate', 'trial_inadequate',
                                                     'unclear')),
    ADD COLUMN comparison_basis text,
    ADD COLUMN comparison_sources text[] NOT NULL DEFAULT '{}',
    ADD COLUMN comparison_decision_id bigint REFERENCES pv_evidence.llm_decision,
    ADD CONSTRAINT stop_target_history_comparison_decision_check
        CHECK ((comparison IS NULL) = (comparison_decision_id IS NULL));

COMMENT ON COLUMN preclin.stop_target_history.verdict IS
    'Set for the stops target history leaves open (worked_here, worked_here_selected, never_worked_single, no_target; phase entry 2008-2019): target_not_causal (the target or pathway moved, the disease did not; for no_target, the drug''s mechanism), wrong_stage_or_timing, wrong_patients, drug_inadequate (the drug was worse than the drugs that worked: tissue exposure, potency, duration), trial_inadequate (comparator, endpoint, size or duration could not show a benefit), unclear.';
COMMENT ON COLUMN preclin.stop_target_history.comparison IS
    'For worked_here stops whose verdict is target_not_causal or unclear: how the other drugs'' successes in this disease compare with this program, read by task worked_here_comparison. not_same_disease: the success is in a different disease than this program''s, although the ontology rates them close; not_target_effect: the success does not show that acting on the shared target works in this disease (it came from another target of that drug or from a combination partner, or it is an isolated result later contradicted); wrong_patients: the target works in a subgroup of this disease this program did not select; wrong_stage_or_timing: at another stage, line or timing; drug_inadequate: in the same patients, so this drug fell short; trial_inadequate: this program''s trial could not show a benefit that was there; unclear. Null for other stops.';
COMMENT ON COLUMN preclin.stop_target_history.comparison_basis IS 'One or two sentences naming the success compared and what the comparison rests on.';
COMMENT ON COLUMN preclin.stop_target_history.comparison_sources IS 'NCT ids, PMID:n or URLs the comparison cites; every URL was retrieved during the decision.';
COMMENT ON COLUMN preclin.stop_target_history.comparison_decision_id IS 'The decision behind comparison (task worked_here_comparison).';

COMMIT;
