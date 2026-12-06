-- MONDO's subset memberships: which terms it marks as disease groupings and which Orphanet places at the level of a
-- single disorder, read from the MONDO release by pipeline.disease_genetics genes.

BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE TABLE preclin.mondo_subset (
    mondo_id      text NOT NULL,
    subset        text NOT NULL,
    mondo_release text NOT NULL,
    PRIMARY KEY (mondo_id, subset)
);
COMMENT ON TABLE preclin.mondo_subset IS
    'One row per MONDO term and each subset it belongs to in the MONDO release named in mondo_release (the term''s subset lines), obsolete terms left out. report.disease_landscape reads disease_grouping and ordo_group_of_disorders (a category of diseases, not one disease) and ordo_disorder (Orphanet''s level of a single disorder, into which its subtypes fold). Written by python -m pipeline.disease_genetics genes; a run replaces the table.';
COMMENT ON COLUMN preclin.mondo_subset.mondo_id IS 'The MONDO term.';
COMMENT ON COLUMN preclin.mondo_subset.subset IS 'The subset name as MONDO gives it (rare, disease_grouping, ordo_disorder, ...).';
COMMENT ON COLUMN preclin.mondo_subset.mondo_release IS 'The MONDO release the row was read from (its data-version).';

COMMIT;
