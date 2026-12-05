## Which diseases drugs have solved

![Every disease in MONDO by how far drugs have got with it](report/output/figures/disease_landscape.png)

*Every disease term in MONDO (31,582). Each row is the first segment of the row above: drugs were tried for 2,672; 1,075 of those have an FDA-approved drug; 207 of those can be judged on comparable controlled trials. Of the judged, one drug solves 71 and several drugs together solve 6; 130 are unsolved. Hatching marks the terms with a clean genetic cause. Built by `python -m report.disease_landscape` on the single-drug results widened under #198's 2026-12-04 amendment.*

| Status | Terms | With a clean genetic cause |
|:--|--:|--:|
| Solved by one drug | 71 | 20 (28%) |
| Solved only by several drugs together | 6 | 1 |
| Unsolved: different patients need different targets | 8 | 1 |
| Unsolved: each patient needs several targets | 1 | 0 |
| Unsolved: can't tell | 54 | 8 (15%) |
| Unsolved: one approved pathway (the question can't be asked) | 67 | 10 (15%) |
| FDA-approved drug, not judged | 868 | 100 (12%) |
| Drug tried, none approved | 1,597 | 237 (15%) |
| Never tried | 28,910 | 8,981 (31%) |
| **All MONDO disease terms** | **31,582** | **9,358 (30%)** |

### Definitions

**Disease.** A term in MONDO, the Monarch Initiative's disease ontology, under "disease or disorder" (MONDO:0000001), excluding obsolete terms. MONDO records which term in every other disease vocabulary (MeSH, OMIM, Orphanet, ICD, DOID) means exactly the same thing. A parent and its subtypes are separate terms, so counts are of terms, not of distinct clinical diseases.

**Drug tried.** A drug development program exists for the term: at least one interventional drug or biologic trial on ClinicalTrials.gov (any sponsor, Early Phase 1 to Phase 3, any year), with the trial's condition mapped to this MONDO term and grouped into one indication per drug.

**FDA-approved drug.** A drug is FDA-approved for the term. Either a program on it was judged approved against Drugs@FDA, FDA biologics records, drug labels and approval letters, or a current FDA label's indications name it (the label matching covers the 557 single-drug diseases only). Drugs approved before ClinicalTrials.gov, with no later trials, are missed outside those 557 diseases, so this is a floor.

**Judged.** The term is one of the 197 judged diseases of the single-drug analysis, or a program disease grouped under one. The single-drug disease set is every disease with an industry Phase 2 entry in 2008–2019 (the atlas, after its merge rules), plus every older indication: a disease with an FDA-approved program that is not an atlas disease, a grouping term or within Lin 0.8 of one. Both leave out cancer and infectious disease. A disease is judged when it has at least one FDA-labelled drug and controlled trials whose results can be put on one scale. The scale is the disease's treatment goal, either the share of patients reaching it (PASI 90, ACR50, clinical remission, ≥15% weight loss, LDL below 70 mg/dL) or the share of events prevented (heart-failure hospitalisation, stroke and so on), always against placebo. 207 MONDO terms fall in the 197 diseases.

**Not judged.** An approved drug exists, but the disease is in cancer or infection (left out because their combinations exist to stay ahead of resistance), its trials are not controlled, or their results can't be compared.

**Solved by one drug.** One molecule, acting through at most three pathways, gets at least half of patients to the goal beyond placebo, or prevents at least half of events. Bispecifics and multi-receptor agonists such as tirzepatide count as one drug.

**Solved only by several drugs.** No single drug clears the bar, but a combination of drugs, in a randomised trial or as standard stacked therapy, does.

**Unsolved.** Approved drugs exist, and neither one drug nor any tested combination clears the bar.

**Addressable by single targets** covers diseases solved by one drug. Diseases that are unsolved but where *different patients need different targets* are addressable by single targets too, if patients are matched to the right one. The test: in patients who failed one drug, a drug on a second pathway keeps most of its usual effect, so the drugs help different people.

**Requires several targets** covers diseases solved only by several drugs. Diseases that are unsolved but where *each patient needs several targets* also count: in patients who failed one drug, a second-pathway drug loses most of its effect, or a combination beats its parts in a randomised trial. Ulcerative colitis is the only one found.

**Can't tell.** Unsolved, with at least two approved pathways, but the evidence can't separate the two explanations. Either no published comparison of patients who failed one drug exists, or the retained effect falls between the thresholds (keeping 50–75% of its effect), or effect is lost without a randomised combination win. For mean-change diseases the comparison is on standardised mean differences; for event and rate diseases there is none, so they are always can't tell.

**One approved pathway.** Unsolved, and every approved drug acts through the same pathway (or none resolves to one), so no drug on a second pathway exists to test in patients who failed the first.

**Clean genetic cause.** The term is equivalent to an entry in OMIM, the catalogue of Mendelian (single-gene) conditions. Most OMIM conditions have a known causal gene. A minority are phenotypes or susceptibilities whose gene is not yet known, so this flag is an upper bound on "known molecular cause". Common diseases with many contributing genes (depression, heart failure) are not in OMIM and are not flagged.

**Never tried.** No drug program on the term. These include diseases too rare to develop drugs for, subtypes whose trials are registered under a parent term, and grouping terms that are not themselves indications.

### Caveats

- **Judgements cover only 207 of 31,582 terms.** They are diseases companies chose to develop drugs for, so the one-drug share (34% of judged) can't be extended to untried diseases.
- **Why one drug falls short is answered for only 9 of the 130 unsolved terms.** The widening of 2026-12-04 asked the question of every disease with two or more approved pathways (adding 20 two-pathway diseases and 23 mean-change diseases). It moved 3 diseases to different patients; the rest have no published comparison in patients who failed a first drug. That evidence gap, not the rule, is what limits the answer.
- **Older indications add little.** Of the 50 diseases drugged before the atlas window, 31 have no current FDA label for the disease, 7 have no controlled trials, 4 can't be compared, and 8 are judged.
- **Genetic diseases are over-represented among the never tried** (31%, against 11–16% at the later stages). Most single-gene diseases never reach a drug trial.
