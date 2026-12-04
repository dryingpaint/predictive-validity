-- What first proposed each pathogen target for its disease (pipeline.pathogen_origin): the counterpart of
-- preclin.target_disease and preclin.target_disease_origin for drugs that act on a microbe or virus.

BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE TABLE preclin.pathogen_entity (
    moiety_id        integer PRIMARY KEY REFERENCES preclin.moiety,
    kind             text NOT NULL CHECK (kind IN ('single_target', 'whole_organism', 'unknown')),
    llm_decision_id  bigint NOT NULL REFERENCES pv_evidence.llm_decision
);
COMMENT ON TABLE preclin.pathogen_entity IS
    'One row per entity acting on a pathogen (preclin.moiety.target_kind pathogen): whether it acts through named molecules of the pathogen (pipeline.pathogen_origin targets, task pathogen_target). Rewritten by each run.';
COMMENT ON COLUMN preclin.pathogen_entity.moiety_id IS 'The entity (preclin.moiety).';
COMMENT ON COLUMN preclin.pathogen_entity.kind IS 'single_target: acts through named pathogen molecules (preclin.pathogen_target); whole_organism: an inactivated, live-attenuated or whole-cell vaccine, a phage, a microbiome product or an agent acting on the organism as a whole, with no single target; unknown.';
COMMENT ON COLUMN preclin.pathogen_entity.llm_decision_id IS 'The pathogen_target decision.';

CREATE TABLE preclin.pathogen_target (
    moiety_id        integer NOT NULL REFERENCES preclin.moiety,
    target_key       text NOT NULL,
    organism         text NOT NULL,
    molecule         text NOT NULL,
    is_primary       boolean NOT NULL,
    llm_decision_id  bigint NOT NULL REFERENCES pv_evidence.llm_decision,
    PRIMARY KEY (moiety_id, target_key)
);
COMMENT ON TABLE preclin.pathogen_target IS
    'Each pathogen molecule an entity acts on (pipeline.pathogen_origin targets): an enzyme it inhibits, a protein an antibody binds, an antigen a vaccine presents. An organism''s spellings of one molecule share one target_key (task pathogen_target_merge). Rewritten by each run.';
COMMENT ON COLUMN preclin.pathogen_target.moiety_id IS 'The entity (preclin.moiety).';
COMMENT ON COLUMN preclin.pathogen_target.target_key IS 'Organism and canonical molecule name, lower-case with punctuation as spaces, joined by " | " (hiv 1 | integrase).';
COMMENT ON COLUMN preclin.pathogen_target.organism IS 'The organism as the decision named it (HIV-1, Staphylococcus aureus).';
COMMENT ON COLUMN preclin.pathogen_target.molecule IS 'The canonical molecule name.';
COMMENT ON COLUMN preclin.pathogen_target.is_primary IS 'Whether the molecule defines the mechanism; only primary targets make pairs.';
COMMENT ON COLUMN preclin.pathogen_target.llm_decision_id IS 'The pathogen_target decision.';

CREATE TABLE preclin.pathogen_target_disease (
    target_key          text NOT NULL,
    mondo_id            text NOT NULL,
    organism            text NOT NULL,
    molecule            text NOT NULL,
    first_entry         date NOT NULL,
    programs            integer NOT NULL CHECK (programs > 0),
    validated_at_entry  boolean NOT NULL,
    current             boolean NOT NULL DEFAULT true,
    PRIMARY KEY (target_key, mondo_id)
);
COMMENT ON TABLE preclin.pathogen_target_disease IS
    'One row per pathogen target and disease of a program on it that entered Phase 2 or 3 with an industry trial (pipeline.pathogen_origin build, entries as pipeline.target_disease). A pair that no longer qualifies stays, with current false, while it has an origin row.';
COMMENT ON COLUMN preclin.pathogen_target_disease.target_key IS 'The pathogen target (preclin.pathogen_target.target_key).';
COMMENT ON COLUMN preclin.pathogen_target_disease.mondo_id IS 'The program disease (MONDO).';
COMMENT ON COLUMN preclin.pathogen_target_disease.organism IS 'The organism, for reading.';
COMMENT ON COLUMN preclin.pathogen_target_disease.molecule IS 'The molecule, for reading.';
COMMENT ON COLUMN preclin.pathogen_target_disease.first_entry IS 'Earliest Phase 2 or 3 entry of any program on the target in the disease.';
COMMENT ON COLUMN preclin.pathogen_target_disease.programs IS 'Programs on the target in the disease that entered Phase 2 or 3.';
COMMENT ON COLUMN preclin.pathogen_target_disease.validated_at_entry IS 'A program on the target was FDA-approved for the disease (preclin.dev_program_approval) before first_entry.';
COMMENT ON COLUMN preclin.pathogen_target_disease.current IS 'Whether the latest build found the pair.';

CREATE TABLE preclin.pathogen_target_origin (
    target_key         text NOT NULL,
    mondo_id           text NOT NULL,
    cutoff_year        integer NOT NULL,
    origin             text NOT NULL CHECK (origin IN ('pathogen_genetics', 'target_biochemistry', 'resistance_or_escape',
                                                       'earlier_drug_on_target', 'whole_cell_screen', 'protective_immunity',
                                                       'animal_infection_model', 'unclear', 'not_reached')),
    origin_year        integer,
    grade              text NOT NULL CHECK (grade IN ('stated', 'pattern', 'none')),
    sources            text[] NOT NULL DEFAULT '{}',
    quote              text,
    llm_decision_id    bigint REFERENCES pv_evidence.llm_decision,
    check_outcome      text NOT NULL CHECK (check_outcome IN ('supported', 'unsupported', 'unverified', 'not_checked')),
    check_decision_id  bigint REFERENCES pv_evidence.llm_decision,
    PRIMARY KEY (target_key, mondo_id),
    FOREIGN KEY (target_key, mondo_id) REFERENCES preclin.pathogen_target_disease
);
COMMENT ON TABLE preclin.pathogen_target_origin IS
    'What first proposed each window pair of preclin.pathogen_target_disease not validated at entry (pipeline.pathogen_origin label, task pathogen_target_origin, web search, sources dated before the cutoff year), checked by a second model (check, task pathogen_target_origin_check): a label it does not support is stored unclear.';
COMMENT ON COLUMN preclin.pathogen_target_origin.target_key IS 'The pair (preclin.pathogen_target_disease).';
COMMENT ON COLUMN preclin.pathogen_target_origin.mondo_id IS 'The pair (preclin.pathogen_target_disease).';
COMMENT ON COLUMN preclin.pathogen_target_origin.cutoff_year IS 'Year of the pair''s first entry when labelled; only sources dated earlier count.';
COMMENT ON COLUMN preclin.pathogen_target_origin.origin IS
    'pathogen_genetics: deleting or mutating the gene in the pathogen showed the molecule is needed; target_biochemistry: its function or structure made it the target; resistance_or_escape: resistance or escape variants pointed to it; earlier_drug_on_target: a drug on the same molecule was already approved or in use; whole_cell_screen: the compound came from a screen against the organism with no target in mind; protective_immunity: immunity or antibodies against it went with protection in people; animal_infection_model: acting on it protected animals in an infection model; unclear: no source settles it, or the check did not support the label; not_reached: the labelling never returned a valid answer.';
COMMENT ON COLUMN preclin.pathogen_target_origin.origin_year IS 'Publication year of the source behind the origin; null when unclear or not reached.';
COMMENT ON COLUMN preclin.pathogen_target_origin.grade IS 'stated, pattern, or none (unclear, not reached, or not supported by the check).';
COMMENT ON COLUMN preclin.pathogen_target_origin.sources IS 'PMIDs or URLs the label cites, retrieved during the decision and dated before the cutoff.';
COMMENT ON COLUMN preclin.pathogen_target_origin.quote IS 'Verbatim text behind the origin; null when unclear.';
COMMENT ON COLUMN preclin.pathogen_target_origin.llm_decision_id IS 'The label decision; null when not reached with no valid attempt.';
COMMENT ON COLUMN preclin.pathogen_target_origin.check_outcome IS 'supported, unsupported, unverified (a source could not be opened or dated), or not_checked (unclear labels and labels not yet checked).';
COMMENT ON COLUMN preclin.pathogen_target_origin.check_decision_id IS 'The check decision.';
COMMIT;
