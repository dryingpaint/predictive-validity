-- preclin.ctgov_study.enrollment_type: whether a study's enrolment is the number enrolled or the number planned, so
-- that effort measured in patients counts only actual enrolment (report.genetic_effort, after Mortberg et al. 2022).

BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE preclin.ctgov_study ADD COLUMN enrollment_type text
    CHECK (enrollment_type IN ('ACTUAL', 'ESTIMATED'));

COMMENT ON COLUMN preclin.ctgov_study.enrollment_type IS
    'ClinicalTrials.gov enrollmentInfo.type of the snapshot: ACTUAL (the number enrolled) or ESTIMATED (the number planned); null when the registry gives none. Studies loaded before this column were filled by scripts/backfill_enrollment_type.py only where the registry''s current count equals the stored one, so a study whose count changed since its snapshot is null.';

COMMIT;
