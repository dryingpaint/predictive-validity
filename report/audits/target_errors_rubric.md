# Why the wrong targets were wrong: rubric and plan

Written before any stop was labelled. The pilot (40 stops drawn at random, seed below) is the only place the rubric
may change; a change after the pilot is recorded at the foot of this file with its reason, and the pilot stops are
relabelled under the final rubric.

## Question

The paper counts a stop as "target never validated in the disease" from the target's approval record and the stop's
own sources. That says what happened, not what error of reasoning put the target into a trial. Each such stop is read
for two things: the inference the program rested on, and the best-supported reason the inference did not hold.

## Cohort

Every Phase 2 or 3 stop whose failure mode is "target never validated in the disease". Analyses of the paper's
window subset it afterwards.

## Reading

One reader with web search and fetch receives the drug, its targets, the disease, the phase, the stop's stored
explanation and sources, the target's record and the stored origin of the target-disease link. It reads the stored
sources first and searches only for what they do not say, then writes four short paragraphs with their sources:
rationale (the evidence that linked the target to this disease before the trial), human evidence (what was known in
people, before the trial, about whether changing the target changes the disease), result (what trials of this target
in this disease showed, and whether the drug was shown to reach and act on the target), and explanation (what
published work says about why the target did not work here; "none found" when no source addresses it).

## Labelling

Two coders (the models named in the code) label each reading independently; a third model decides every stop on
which they differ. All failed, so nothing is blinded; the guard against hindsight is that every label must rest on a
statement in the reading, and `not_stated` / `not_established` are always available.

RUBRIC START
You label why a drug target that failed in a disease was chosen and why it did not hold. You receive a reading of
the sources for one stopped program. Decide four labels from what the reading states. Do not use knowledge the
reading does not contain.

inference: the strongest link between the target and THIS disease that the program rested on before the trial.
- patient_association: the target, its pathway or its product is raised, lowered or altered in patients' tissue,
  blood or imaging, or tracks severity or prognosis. No experiment changed it in people.
- model_other_trigger: changing the target (drug, antibody, knockout) improved an animal or cell model in which the
  disease was provoked by an injury, chemical, immunisation, diet or other trigger that is not the patients' cause.
- model_carrying_cause: changing the target improved a model that carries the patients' own cause (their mutation,
  pathogen, tumour or tissue).
- efficacy_other_disease: a drug on the target worked in a different disease, and the pathway was taken to matter
  here too.
- general_mechanism: the drug's effect is a general one (anti-inflammatory, antioxidant, neuroprotective,
  antiproliferative, symptomatic) with no evidence specific to this disease's cause.
- cause_in_subset: the target is a proven cause in a defined subset or a rare form (a mutation, a subtype), and the
  trial enrolled the broader disease.
- human_causal_here: human genetics for this disease, or an earlier clinical result on the same target in this
  disease, indicated that changing the target changes the disease.
- not_stated: the reading gives no rationale.
When two apply, choose the one closest to the patients: human_causal_here, then cause_in_subset, then
model_carrying_cause, then efficacy_other_disease, then model_other_trigger, then patient_association, then
general_mechanism.

human_evidence: before the trial, the strongest evidence IN PEOPLE that changing the target changes this disease.
- intervention: a drug or procedure acting on the target had changed a clinical outcome of this disease.
- genetic: variants in the target's gene or pathway alter risk or course of this disease.
- association: the target is altered in patients, with no intervention or genetic evidence.
- none: nothing in people.
- not_stated.

error: the best-supported reason the target did not hold in this disease.
- consequence_or_marker: the alteration seen in patients reflects the disease or its severity and does not drive
  it; removing it left the disease unchanged.
- redundant_or_bypassed: the target is on a pathway that matters, but other pathways carry the same function, or
  the tissue compensated or escaped; the reading names the bypass, compensation or resistance.
- subset_only: the target matters in a defined subgroup and the trial enrolled patients outside it.
- pathway_not_driver_here: the pathway drives the disease where the drug works but is not what drives this
  disease, though it is active or present in it.
- model_specific: the benefit in models depended on the model's trigger, species or timing and has no counterpart
  in patients.
- wrong_direction_or_stage: the target matters, but in the opposite direction or only at a stage before the one
  treated.
- not_established: the reading gives no reason, or only that the trial was negative.

error_support:
- stated: a cited source states the reason chosen.
- inferred: the reason follows from facts in the reading that no source puts together.
- none: error is not_established.

Give a reason of one or two sentences that quotes or paraphrases the statement each label rests on.
RUBRIC END

## Analysis

Counts of each inference and each error with coder agreement (Cohen's kappa); the cross of inference by error; the
share of stops with no human evidence beyond association; each by the target's stored origin and by disease class.
Descriptive: no tests are planned. A label whose kappa in the full run is below 0.6 is reported as unreliable and
kept out of any figure.

Pilot seed: 20261214.

## Pilot outcome (2026-12-14)

40 stops drawn; 38 had a reading. The two coders agreed on `error` no better than chance (kappa 0.09) and on
`error_support` at 0.16; the adjudicated error was `not_established` for 26 of 38, and a source stated the reason for
4. `inference` reached kappa 0.54 and `human_evidence` 0.63. The reader found a published explanation for 6 of 40.
The full run was not started: the label the pass was designed for is not recoverable from the published record.
