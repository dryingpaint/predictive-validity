-- Pathogen targets by molecule (pipeline.pathogen_origin): what first proposed each pathogen molecule as a target is
-- asked once per molecule, over infectious-disease programs only, and a molecule an FDA-approved drug already acted on
-- takes the earlier drug as its origin from the approval record. Replaces the (molecule, disease) pairs.

BEGIN;
SET LOCAL lock_timeout = '3s';

DROP TABLE preclin.pathogen_target_origin;
DROP TABLE preclin.pathogen_target_disease;

CREATE TABLE preclin.pathogen_organism (
    organism_key     text PRIMARY KEY,
    organism         text NOT NULL,
    kind             text NOT NULL CHECK (kind IN ('virus', 'bacterium', 'fungus', 'parasite', 'other')),
    llm_decision_id  bigint NOT NULL REFERENCES pv_evidence.llm_decision
);
COMMENT ON TABLE preclin.pathogen_organism IS
    'One row per organism named in preclin.pathogen_target: what kind of pathogen it is (pipeline.pathogen_origin organisms, task pathogen_organism). Rewritten by each run.';
COMMENT ON COLUMN preclin.pathogen_organism.organism_key IS 'The organism as preclin.pathogen_target.target_key spells it: lower-case, punctuation as spaces (the part before " | ").';
COMMENT ON COLUMN preclin.pathogen_organism.organism IS 'The organism as first named, for reading.';
COMMENT ON COLUMN preclin.pathogen_organism.kind IS 'virus; bacterium (mycobacteria included); fungus; parasite (protozoa and helminths); other (a toxin, prion or a name that is no single organism).';
COMMENT ON COLUMN preclin.pathogen_organism.llm_decision_id IS 'The pathogen_organism decision.';

CREATE TABLE preclin.pathogen_molecule (
    target_key             text PRIMARY KEY,
    organism               text NOT NULL,
    molecule               text NOT NULL,
    first_entry            date NOT NULL,
    first_mondo_id         text NOT NULL,
    first_moiety_id        integer NOT NULL REFERENCES preclin.moiety,
    programs               integer NOT NULL CHECK (programs > 0),
    first_fda_approval     date,
    established_at_entry   boolean NOT NULL,
    current                boolean NOT NULL DEFAULT true
);
COMMENT ON TABLE preclin.pathogen_molecule IS
    'One row per pathogen molecule (preclin.pathogen_target primary target) of an infectious-disease program (preclin.mondo_bio_area infectious_disease) that entered Phase 2 or 3 with an industry trial (pipeline.pathogen_origin build, entries as pipeline.target_disease). A molecule that no longer qualifies stays, with current false, while it has an origin row.';
COMMENT ON COLUMN preclin.pathogen_molecule.target_key IS 'The pathogen molecule (preclin.pathogen_target.target_key).';
COMMENT ON COLUMN preclin.pathogen_molecule.organism IS 'The organism, for reading.';
COMMENT ON COLUMN preclin.pathogen_molecule.molecule IS 'The molecule, for reading.';
COMMENT ON COLUMN preclin.pathogen_molecule.first_entry IS 'Earliest Phase 2 or 3 entry of an infectious-disease program on the molecule.';
COMMENT ON COLUMN preclin.pathogen_molecule.first_mondo_id IS 'The disease (MONDO) of that first entry.';
COMMENT ON COLUMN preclin.pathogen_molecule.first_moiety_id IS 'The entity of that first entry.';
COMMENT ON COLUMN preclin.pathogen_molecule.programs IS 'Infectious-disease programs on the molecule that entered Phase 2 or 3.';
COMMENT ON COLUMN preclin.pathogen_molecule.first_fda_approval IS 'Earliest original FDA approval of an entity with the molecule as a primary target, for any disease; null when none.';
COMMENT ON COLUMN preclin.pathogen_molecule.established_at_entry IS 'first_fda_approval is before first_entry: an approved drug already acted on the molecule.';
COMMENT ON COLUMN preclin.pathogen_molecule.current IS 'Whether the latest build found the molecule.';

CREATE TABLE preclin.pathogen_molecule_origin (
    target_key         text PRIMARY KEY REFERENCES preclin.pathogen_molecule,
    cutoff_year        integer NOT NULL,
    origin             text NOT NULL CHECK (origin IN ('pathogen_genetics', 'target_biochemistry', 'resistance_or_escape',
                                                       'earlier_drug_on_target', 'earlier_drug_elsewhere',
                                                       'whole_cell_screen', 'protective_immunity',
                                                       'animal_infection_model', 'unclear', 'not_reached')),
    origin_year        integer,
    grade              text NOT NULL CHECK (grade IN ('record', 'stated', 'pattern', 'none')),
    sources            text[] NOT NULL DEFAULT '{}',
    quote              text,
    llm_decision_id    bigint REFERENCES pv_evidence.llm_decision,
    check_outcome      text NOT NULL CHECK (check_outcome IN ('supported', 'unsupported', 'unverified', 'not_checked')),
    check_decision_id  bigint REFERENCES pv_evidence.llm_decision
);
COMMENT ON TABLE preclin.pathogen_molecule_origin IS
    'What first proposed each pathogen molecule first entered in the report''s window (pipeline.pathogen_origin label). A molecule established at entry takes earlier_drug_on_target from the FDA record (grade record); every other is labelled by a model with web search citing only sources dated before the cutoff year (task pathogen_molecule_origin) and checked by a second model (check, task pathogen_molecule_origin_check): a label it does not support is stored unclear.';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.target_key IS 'The molecule (preclin.pathogen_molecule).';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.cutoff_year IS 'Year of the molecule''s first entry when labelled; only sources dated earlier count.';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.origin IS
    'earlier_drug_on_target: an FDA-approved drug already acted on the molecule (from the record); earlier_drug_elsewhere: a drug on the same molecule in another organism, or one used only outside the US, was already in use; pathogen_genetics: deleting or mutating the gene in the pathogen showed the molecule is needed; target_biochemistry: its function or structure made it the target; resistance_or_escape: resistance or escape variants pointed to it; whole_cell_screen: the compound came from a screen against the organism or infected cells with no target in mind; protective_immunity: immunity or antibodies against it went with protection in people; animal_infection_model: acting on it protected animals in an infection model; unclear: no source settles it, or the check did not support the label; not_reached: the labelling never returned a valid answer.';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.origin_year IS 'Year of the source behind the origin (for record, of the first FDA approval); null when unclear or not reached.';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.grade IS 'record (from the FDA approval), stated, pattern, or none (unclear, not reached, or not supported by the check).';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.sources IS 'PMIDs or URLs the label cites, retrieved during the decision and dated before the cutoff; empty for record.';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.quote IS 'Verbatim text behind the origin; null when unclear or record.';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.llm_decision_id IS 'The label decision; null for record and for not reached with no valid attempt.';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.check_outcome IS 'supported, unsupported, unverified (a source could not be opened or dated), or not_checked (record, unclear labels and labels not yet checked).';
COMMENT ON COLUMN preclin.pathogen_molecule_origin.check_decision_id IS 'The check decision.';
COMMIT;
