-- China's drug-trial registry (CDE, chinadrugtrials.org.cn) as a second source of Phase 2 and 3 entries for the
-- target-disease pairs (pipeline.cde): its registrations, what each Phase 2 or 3 one tests, and which pairs it enters.

BEGIN;
SET LOCAL lock_timeout = '3s';

CREATE TABLE preclin.cde_trial (
    reg_no            text PRIMARY KEY CHECK (reg_no ~ '^CTR[0-9]{8}$'),
    status            text,
    drug              text,
    indication        text,
    title             text,
    screened_out      text CHECK (screened_out IN ('bioequivalence', 'phase 1 title')),
    phase             text,
    scope             text,
    applicant         text,
    drug_type         text,
    protocol_no       text,
    scientific_title  text,
    first_posted      date,
    first_consent     date,
    first_enrolled    date,
    purpose           text,
    arms              text,
    fetched_at        timestamptz NOT NULL
);
COMMENT ON TABLE preclin.cde_trial IS
    'One row per registration on China''s Drug Clinical Trial Registration and Information Publicity Platform (CDE, chinadrugtrials.org.cn) in the years pipeline.cde fetch read (2013, when registration began, to 2019). List fields for every registration; detail fields for every one not screened out. Text is the registry''s, in Chinese.';
COMMENT ON COLUMN preclin.cde_trial.reg_no IS 'Registration number, CTR<year><sequence>.';
COMMENT ON COLUMN preclin.cde_trial.status IS 'Trial status as the registry shows it when read.';
COMMENT ON COLUMN preclin.cde_trial.drug IS 'Drug name as registered.';
COMMENT ON COLUMN preclin.cde_trial.indication IS 'Indication as registered.';
COMMENT ON COLUMN preclin.cde_trial.title IS 'Lay title (试验通俗题目).';
COMMENT ON COLUMN preclin.cde_trial.screened_out IS 'Why the detail page was not read: bioequivalence (the title names a bioequivalence or consistency study) or phase 1 title (the title names Phase 1 and no later phase); null when it was read.';
COMMENT ON COLUMN preclin.cde_trial.phase IS 'Trial phase (试验分期), with the registry''s free-text note for other phases; null when screened out.';
COMMENT ON COLUMN preclin.cde_trial.scope IS 'Domestic (国内试验) or international multicentre (国际多中心试验).';
COMMENT ON COLUMN preclin.cde_trial.applicant IS 'Applicant (sponsor) names, separated as the registry separates them.';
COMMENT ON COLUMN preclin.cde_trial.drug_type IS 'Chemical drug, biological product, or traditional Chinese or natural medicine.';
COMMENT ON COLUMN preclin.cde_trial.protocol_no IS 'Sponsor protocol number; often the org study id of the same trial on ClinicalTrials.gov.';
COMMENT ON COLUMN preclin.cde_trial.scientific_title IS 'Scientific title (试验专业题目).';
COMMENT ON COLUMN preclin.cde_trial.first_posted IS 'Date the registration was first made public.';
COMMENT ON COLUMN preclin.cde_trial.first_consent IS 'Date the first participant signed consent, in China; null until recorded.';
COMMENT ON COLUMN preclin.cde_trial.first_enrolled IS 'Date the first participant was enrolled, in China.';
COMMENT ON COLUMN preclin.cde_trial.purpose IS 'Trial objective (试验目的), cut to 1,500 characters.';
COMMENT ON COLUMN preclin.cde_trial.arms IS 'Arms and their drugs (试验分组), cut to 1,500 characters.';
COMMENT ON COLUMN preclin.cde_trial.fetched_at IS 'When the pages were read.';

CREATE TABLE preclin.cde_trial_resolution (
    reg_no               text PRIMARY KEY REFERENCES preclin.cde_trial,
    drug_en              text NOT NULL,
    drug_kind            text NOT NULL CHECK (drug_kind IN ('novel', 'approved_elsewhere', 'biosimilar_or_generic', 'tcm')),
    industry             boolean NOT NULL,
    disease_en           text NOT NULL,
    twin_nct             text CHECK (twin_nct ~ '^NCT[0-9]{8}$'),
    moiety_id            integer REFERENCES preclin.moiety,
    ensembl_ids          text[] NOT NULL DEFAULT '{}',
    target_source        text NOT NULL CHECK (target_source IN ('moiety', 'cde', 'none')),
    mondo_id             text,
    role                 text,
    entry                date,
    llm_decision_id      bigint NOT NULL REFERENCES pv_evidence.llm_decision,
    target_decision_id   bigint REFERENCES pv_evidence.llm_decision,
    mondo_decision_id    bigint REFERENCES pv_evidence.llm_decision,
    role_decision_id     bigint REFERENCES pv_evidence.llm_decision
);
COMMENT ON TABLE preclin.cde_trial_resolution IS
    'What each Phase 2 or 3 CDE registration (preclin.cde_trial) tests, from pipeline.cde resolve: the drug and its targets, the disease, whether the drug acts on it, and the trial''s ClinicalTrials.gov twin. pipeline.target_disease reads its rows with industry true, role acts_on_disease, a disease and targets as Phase 2 or 3 entries of their target-disease pairs.';
COMMENT ON COLUMN preclin.cde_trial_resolution.reg_no IS 'The registration (preclin.cde_trial).';
COMMENT ON COLUMN preclin.cde_trial_resolution.drug_en IS 'The investigational drug''s English name or development code (task cde_trial_resolve).';
COMMENT ON COLUMN preclin.cde_trial_resolution.drug_kind IS 'novel (no approval anywhere when registered), approved_elsewhere, biosimilar_or_generic, or tcm (traditional Chinese or natural medicine).';
COMMENT ON COLUMN preclin.cde_trial_resolution.industry IS 'The applicant is a company (as ClinicalTrials.gov''s INDUSTRY sponsor class), not a hospital, university or institute.';
COMMENT ON COLUMN preclin.cde_trial_resolution.disease_en IS 'The disease the trial treats, in English, as given to the MONDO mapping.';
COMMENT ON COLUMN preclin.cde_trial_resolution.twin_nct IS 'The same trial''s ClinicalTrials.gov record, when there is one.';
COMMENT ON COLUMN preclin.cde_trial_resolution.moiety_id IS 'The existing entity the drug is, matched by name, code or alias (preclin.moiety); null for a drug outside our programs.';
COMMENT ON COLUMN preclin.cde_trial_resolution.ensembl_ids IS 'Genes of the drug''s human primary targets: the entity''s (preclin.moiety_target) when matched, else from task moiety_targets on the CDE record.';
COMMENT ON COLUMN preclin.cde_trial_resolution.target_source IS 'moiety (the matched entity''s targets), cde (moiety_targets on the CDE record) or none (no human primary target).';
COMMENT ON COLUMN preclin.cde_trial_resolution.mondo_id IS 'The disease''s MONDO term (pipeline.indications TASK and BROADER_TASK on disease_en); null when not a disease or not mapped.';
COMMENT ON COLUMN preclin.cde_trial_resolution.role IS 'The drug''s part in the disease (pipeline.target_disease ROLE_TASK): acts_on_disease or a supporting role.';
COMMENT ON COLUMN preclin.cde_trial_resolution.entry IS 'The trial''s Phase 2 or 3 entry: first consent in China, else the date first made public.';
COMMENT ON COLUMN preclin.cde_trial_resolution.llm_decision_id IS 'The cde_trial_resolve decision.';
COMMENT ON COLUMN preclin.cde_trial_resolution.target_decision_id IS 'The moiety_targets decision, when target_source is cde.';
COMMENT ON COLUMN preclin.cde_trial_resolution.mondo_decision_id IS 'The indication_mondo or indication_mondo_broader decision that mapped disease_en.';
COMMENT ON COLUMN preclin.cde_trial_resolution.role_decision_id IS 'The program_role decision.';

ALTER TABLE preclin.target_disease ADD COLUMN cde_trials integer NOT NULL DEFAULT 0 CHECK (cde_trials >= 0);
ALTER TABLE preclin.target_disease DROP CONSTRAINT target_disease_programs_check;
ALTER TABLE preclin.target_disease ADD CONSTRAINT target_disease_programs_check CHECK (programs >= 0);
ALTER TABLE preclin.target_disease ADD CONSTRAINT target_disease_entered CHECK (programs + cde_trials > 0);
COMMENT ON TABLE preclin.target_disease IS
    'One row per target-disease hypothesis that reached Phase 2: a human primary target and a disease where a drug acting on the disease itself through that target entered Phase 2 or 3 with an industry trial, in a development program (preclin.moiety_target, report.section1.phase_rows, preclin.program_role) or in a CDE registration (preclin.cde_trial_resolution). Rebuilt by pipeline.target_disease build; a pair that no longer qualifies is dropped unless other tables hold rows for it, and then kept with current false.';
COMMENT ON COLUMN preclin.target_disease.programs IS 'Development programs (ClinicalTrials.gov) entering the pair; 0 for a pair only CDE registrations enter.';
COMMENT ON COLUMN preclin.target_disease.cde_trials IS 'CDE registrations (preclin.cde_trial_resolution) entering the pair; the pair''s first_entry is the earliest entry of its programs and these.';
COMMIT;
