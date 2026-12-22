-- preclin.protein_class: a membrane protein with a domain outside the cell is on the cell surface, a signalling
-- ligand with a signal peptide is secreted, and the cell-surface proteins of no other family are a family of their own.

BEGIN;
SET LOCAL lock_timeout = '3s';

ALTER TABLE preclin.protein_class DROP CONSTRAINT protein_class_family_check;
ALTER TABLE preclin.protein_class ADD CONSTRAINT protein_class_family_check
    CHECK (family IN ('gpcr', 'ion_channel', 'nuclear_receptor', 'kinase', 'enzyme', 'transporter',
                      'transcription_factor', 'receptor', 'ligand', 'surface_protein', 'other'));

COMMENT ON TABLE preclin.protein_class IS
    'One row per HGNC protein-coding gene with a reviewed human UniProt entry: its protein family and cell location, read from UniProt''s curated keywords, EC numbers, family names and membrane topology alone, so they do not depend on whether a drug exists for it. Written by python -m pipeline.protein_class load; a load replaces the table.';
COMMENT ON COLUMN preclin.protein_class.family IS 'The first that applies of: gpcr (G-protein coupled receptor), ion_channel, nuclear_receptor (nuclear hormone receptor family), kinase, enzyme (any other protein with an EC number), transporter (a transmembrane protein with the Transport keyword), transcription_factor (DNA-binding and transcription regulation), receptor (any other receptor), ligand (hormone, cytokine or growth factor), surface_protein (any other protein whose location is cell_surface), other (scaffold, structural, adaptor and the rest).';
COMMENT ON COLUMN preclin.protein_class.location IS 'cell_surface (held in the membrane by a transmembrane segment or GPI anchor, and either annotated to the plasma membrane or with a topological domain outside the cell), secreted (released and not membrane-bound: annotated as secreted, or a hormone, cytokine or growth factor with a signal peptide), or intracellular (everything else, including the inner face of the plasma membrane, organelle membranes and every DNA-binding protein).';

COMMIT;
