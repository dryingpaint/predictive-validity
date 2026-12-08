-- A pathogen molecule a US-licensed product already acted on before its first entry, read by a model with web search
-- (pipeline.pathogen_origin licences): covers the vaccines and biologics licensed before the approval records begin.

BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE preclin.pathogen_molecule
    ADD COLUMN prior_licence_year integer,
    ADD COLUMN prior_licence_product text,
    ADD COLUMN prior_licence_decision_id bigint REFERENCES pv_evidence.llm_decision;

COMMENT ON COLUMN preclin.pathogen_molecule.prior_licence_year IS 'Year an FDA-licensed product whose defined active ingredient or antigen is this molecule was first licensed, when that was before the first entry year (task pathogen_molecule_licence, web search, cited source); null when none was found or the molecule was not checked.';
COMMENT ON COLUMN preclin.pathogen_molecule.prior_licence_product IS 'That product, for reading.';
COMMENT ON COLUMN preclin.pathogen_molecule.prior_licence_decision_id IS 'The pathogen_molecule_licence decision; null when not checked.';
COMMENT ON COLUMN preclin.pathogen_molecule.established_at_entry IS 'An approved product already acted on the molecule at its first entry: first_fda_approval is before first_entry, or prior_licence_year is before its year.';
COMMIT;
