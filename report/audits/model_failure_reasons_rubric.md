# Why a model's efficacy prediction failed in patients: rubric and design

`report.model_failures` sends the text between the `RUBRIC START` and `RUBRIC END` marker lines to the coders
verbatim; the rest of this file records the design.

## Design

- **Unit.** One failed efficacy prediction of Fig. 3: an atlas track (a model system, a drug or the class, a route)
  whose prediction was "the drug will work" and whose latest comparison with patients is `contra`. The predictions
  that held are not labelled; they are the denominator.
- **Coder input.** The tile's disease, patient population and mechanism; every efficacy entry of the track, with
  its results; the tile's engagement and dose entries for the same drug or for the class; and one line per other
  efficacy track of the tile (model, drug, latest status, headline). The coders do not see the model's
  disease_content or endpoint_match label, its Fig. 3 kind or family, any rate, or the stop cause traced for the
  programs.
- **Coders.** Two independent passes by different models with this rubric as the system prompt (the coders of
  `report.model_fidelity`). A third model decides every prediction on which they disagree on `reproduced` or
  `reason`, seeing the same input and both coders' labels and bases.
- **Agreement.** Cohen's kappa of the two coders for `reproduced`, `reason` and the reason group.
- **Reason groups.** target: `biology_differs`, `measure_off_path` (the model was wrong about what the target does
  for the patients' disease). narrower: `patients_lack_driver`, `stage_or_timing`, `untested_comparison`,
  `too_small` (the target may be right; the prediction failed on the patients, the timing, the comparison or the
  size of the effect). drug: `drug_not_engaged`. unknown: `trial_could_not_answer`, `unclear`.

## Hypotheses, written before any label was made

- **H1 (primary).** A prediction from a model that does not carry the cause of the patients' disease
  (disease_content `provoked_disease` or `healthy_system_symptom`) fails for a target reason more often than a
  prediction from a model that does (`patients_disease`, `engineered_cause`). Estimate: the share of all compared
  predictions, held ones included, that failed for a target reason, in each group; their difference and ratio with
  95% intervals from resampling disease-mechanism pairs (2,000 resamples).
- **H2.** A prediction read on a proxy of the patients' endpoint (endpoint_match `proxy`) fails with
  `measure_off_path` more often than one read on the same endpoint. Same estimate.
- **H3.** Among failed predictions of models that carry the cause, narrower reasons outnumber target reasons.
- **Check against the clinic.** The reason group of each failed prediction against what was traced for the drug
  class's programs in the same disease (`report.stop_causes`): a later approval in the disease, or the class's most
  common resolved efficacy stop (engaged without benefit on a never-validated target; drug never reached its target
  or fell short; wrong patients or time). This comparison is descriptive.

H1 follows an exploratory split of the same 208 failures by the class's traced stop causes, made on 2026-12-15
before this rubric was written, in which models without the cause more often backed a class that was never
approved and whose drugs engaged the target without benefit. This labelling measures the reason on each
prediction from its own sources, so it tests whether that pattern survives a different measurement on the same
predictions; it is not a replication on new data.

RUBRIC START
You decide why a preclinical or early-clinical model's efficacy prediction failed in patients. A model system
predicted that a drug, or its class, would work in a disease; the comparison with patients went against it. You are
given the disease, the patient population and the mechanism; the entries of this prediction in date order (the
model's result first, then each comparison with patients, with what was found); the entries on whether the drug
engaged its target and reached its dose in patients; and the latest status of the other predictions made for the
same mechanism in the same disease. Use only what the entries say.

Answer three things.

1. reproduced: did what the model showed appear in patients?
   - reproduced: the quantity the model measured, or its direct counterpart in patients (the same physiological
     variable, biomarker or pathology), moved in patients in the direction the model showed, and the trial's
     clinical endpoint still failed.
   - not_reproduced: that quantity or its counterpart was measured in patients and did not move as in the model.
     When the model's readout is the counterpart of the failed clinical endpoint itself (tumour growth against
     tumour response, a behaviour against the symptom it stands for), a failed endpoint is not_reproduced.
   - not_measured: the entries do not say whether it moved in patients.

2. reason: the one primary reason the prediction failed. Take the first that the entries support, in this order.
   - drug_not_engaged: the drug did not reach or engage its target enough in patients: exposure, potency,
     distribution to the diseased tissue, loss of expression of a gene or cell product, or a dose held down by
     tolerability.
   - patients_lack_driver: the patients treated lacked the driver or feature the model carried: an unselected
     population where the model had the mutation or biomarker, a resistance mutation, a different subtype.
   - stage_or_timing: the model was treated before or at the start of disease, or at another stage, and the
     patients at a different one.
   - untested_comparison: the trial asked what the model never tested: against an active comparator or for
     non-inferiority, as an addition to standard therapy or another drug, or under a different schedule or regimen.
   - too_small: the effect in patients went the model's way and fell short of the trial's bar, or did not last.
   - measure_off_path: reproduced is "reproduced" and none of the reasons above applies: the quantity moved in
     patients as in the model, and the clinical outcome did not follow.
   - biology_differs: the drug engaged its target or reached an adequate exposure in patients, the model's effect
     did not appear, and none of the reasons above applies: the target does not do in the patients' disease what it
     did in the model.
   - trial_could_not_answer: the trial could not show a benefit that was there (size, duration, endpoint
     sensitivity, placebo response), or was stopped for a reason other than efficacy.
   - unclear: the entries do not support any reason.
   A patient effect opposite to the model's (worsening) is biology_differs, or measure_off_path when the model's
   quantity moved as predicted. A failure with no engagement entry and no stated exposure is biology_differs only
   if the entries say the drug was given at a dose that acts on the target; otherwise unclear.

3. product_specific: true if, by the entries given, another drug acting on the same target worked in the same
   disease in comparable patients while this one failed; false otherwise. It is a flag beside the reason, not a
   reason.

basis: one or two sentences naming the entry that decides the reason.
RUBRIC END
