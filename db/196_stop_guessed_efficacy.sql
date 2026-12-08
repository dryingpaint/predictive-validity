-- An unknown stop whose likely cause is efficacy carries why efficacy failed, and a stop with no human engagement
-- data takes engagement shown for the same drug in another of its stops.

BEGIN;
SET LOCAL lock_timeout = '3s';
COMMENT ON COLUMN preclin.stop.subcause IS
    'Efficacy, and unknown with guess efficacy where the stop has an efficacy label: not_engaged, engaged_no_benefit, trial_design, no_engagement_data or not_attributed (from the efficacy label; no_engagement_data becomes engaged_no_benefit where another label shows the same drug engaged its target in people). Safety, sponsor_decision, operational and positive_not_advanced: one of pipeline.stops.SUBCAUSES for the cause, named from the explanation (stop_description); where the efficacy label settles a stop as safety, on_target_toxicity for on-target toxicity that offset the benefit (F5) and off_target_toxicity for off-target toxicity (F6); not_stated where the explanation says no more. Other unknown stops: what the drug and sponsor did next (sponsor_went_quiet, drug_approved_elsewhere, drug_continued_elsewhere, drug_dropped). Null for not_stopped.';
COMMENT ON COLUMN preclin.stop.detail IS
    'Where subcause is from the efficacy label: exposure_or_engagement_too_low, dose_capped, other_drug_on_target_worked, wrong_population, wrong_endpoint_or_timing, trial_could_not_answer, or engagement_shown_in_other_trial where engagement was taken from another stop of the same drug.';
COMMIT;
