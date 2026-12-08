## Which diseases drugs have solved

![Every disease in MONDO by how far drugs have got with it](report/output/figures/disease_landscape.png)

*Every human disease term in MONDO (23,264; its 8,318 non-human animal diseases are left out). Each row is the first segment of the row above: drugs were tried for 2,672; 1,075 of those have an FDA-approved drug; 207 of those can be judged on comparable controlled trials. Of the judged, one drug solves 71 and several drugs together solve 6; 130 are unsolved. Hatching marks the terms with a defined genetic cause. Built by `python -m report.disease_landscape` on the single-drug results widened under #198's 2026-12-04 amendment.*

| Status | Human disease terms | With a defined genetic cause |
|:--|--:|--:|
| Solved by one drug | 71 | 19 |
| Solved only by several drugs together | 6 | 0 |
| Unsolved: different patients need different targets | 8 | 0 |
| Unsolved: each patient needs several targets | 1 | 0 |
| Unsolved: can't tell | 54 | 2 |
| Unsolved: one approved pathway (the question can't be asked) | 67 | 20 |
| FDA-approved drug, not judged | 868 | 86 |
| Drug tried, none approved | 1,597 | 277 |
| Never tried | 20,592 | 8,337 |
| **All human MONDO disease terms** | **23,264** | **8,741** |

### Definitions

**Disease.** A term in MONDO, the Monarch Initiative's disease ontology, under "disease or disorder" (MONDO:0000001), excluding obsolete terms and MONDO's non-human animal diseases. MONDO records which term in every other disease vocabulary (MeSH, OMIM, Orphanet, ICD, DOID) means exactly the same thing. A parent and its subtypes are separate terms, so counts are of terms, not of distinct clinical diseases.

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

**Defined genetic cause.** The disease is *monogenic*: one gene causes essentially every case (cystic fibrosis, sickle cell disease, Duchenne muscular dystrophy). Or it is *Mendelian with several genes*: inherited one gene per family, with different genes in different families (retinitis pigmentosa, familial hypercholesterolaemia). For a disease drugs were tried for, an LLM classified it, shown the causal genes MONDO's curators assert for it and its subtypes. The other classes are complex with rare monogenic forms (Parkinson disease, Alzheimer disease), complex, and acquired. For a disease never tried, monogenic means MONDO asserts its causal gene (5,993 human diseases have one in the 2026-12-01 release); others are not classified.

**Never tried.** No drug program on the term. These include diseases too rare to develop drugs for, subtypes whose trials are registered under a parent term, and grouping terms that are not themselves indications.

### Genetic classes, distinct diseases

| Class | Distinct diseases | Curated basis | Ever tried | FDA-approved drug | Solved |
|:--|--:|--:|--:|--:|--:|
| Chromosomal | 376 | 376 | 9 (2%) | 2 | 0 |
| Monogenic | 5,555 | 5,397 | 204 (4%) | 66 | 11 |
| Mendelian, several genes | 1,007 | 926 | 136 (14%) | 45 | 5 |
| Mendelian, gene unknown | 2,007 | 1,237 | 9 (<1%) | 3 | 0 |
| Complex with rare monogenic forms | 266 | 216 | 137 (52%) | 68 | 15 |
| Complex | 464 | 126 | 170 (37%) | 86 | 17 |
| Acquired | 2,419 | 170 | 405 (17%) | 157 | 19 |
| Cancer | 1,731 | 1,731 | 543 (31%) | 204 | not judged |
| Infectious disease | 868 | 868 | 258 (30%) | 148 | not judged |
| **All** | **14,693** | **11,047** | **1,871** | **779** | **67** |

*Distinct human diseases outside MONDO's disease groupings: a subtype folds into the disease Orphanet treats as a single disorder above it (and a common disease into an ancestor of its own class), and each disease takes the furthest stage it or any subtype reached. Curated basis: OMIM, the Human Phenotype Ontology, Orphanet or MONDO's causal genes decided its class; for the rest, a language model did.*

**Sources and checks.**
- **Curated sources.** OMIM's mim2gene (8,690 phenotype entries with a known molecular basis, 1,746 with the gene unknown or only suspected), the Human Phenotype Ontology's gene–disease associations (Mendelian or polygenic), Orphanet's disease-causing genes and inheritance, and MONDO's causal-gene assertions (5,993 human diseases). They decide every disease they cover, with three exceptions where the model's reading of the disease as common or acquired stands: a curated gene then marks a rare monogenic form (complex with rare monogenic forms), and an OMIM molecular-basis entry with no Mendelian gene, or a record of a Mendelian form with no gene, leaves the model's class, since such records often describe a common disease's association loci or a rare familial form.

**Where the cause lies.** The classes sort diseases by where the cause lies. The germline classes (chromosomal, the Mendelian classes, complex) hold causes in the patient's inherited genome; cancer holds causes in the tumour's somatic genome, infectious disease in the pathogen's genome, and acquired in injury, toxins and other environmental causes. Cancers and infections are classed by MONDO's branches for them, or by disease area. A cancer that MONDO places under a Mendelian inheritance pattern or among its hereditary neoplastic syndromes (Lynch syndrome, multiple endocrine neoplasia type 2) is an inherited predisposition and takes the genetic rules instead. Whether a cancer or infection is solved was not judged.

**Chromosomal disorders.** Every disease under MONDO's chromosomal disorder or sex chromosome disorder of sex development (aneuploidies, deletions and duplications, including Down, Turner and Klinefelter syndromes and 22q11.2 deletion) is chromosomal before any genetic rule applies, since many genes change dose at once and most arise anew rather than being inherited in a Mendelian pattern. Before this class existed, 128 of these distinct diseases sat among the monogenic, 63 among the acquired and 35 among the Mendelian classes.
- **Second reading.** A different model with web search, blind to the first answer, classified 175 seeded diseases (25 per first-reading class). Against the final classes it agreed on 76% (Cohen's kappa 0.72); 78% where the class is curated, 73% where it is the model's, and 86% for monogenic diseases. It was weakest on Mendelian diseases with an unknown gene (56%) and complex diseases (59%). Recorded in report/audits/disease_genetics_check.json.
- **Model-only audit.** The same blind reading of 120 seeded distinct diseases whose class only the model gave (40 acquired, 30 complex, 20 Mendelian with gene unknown, 10 each of the rest) agreed on 69% (kappa 0.62), and on 76% when neighbouring classes are merged (Mendelian with a known gene, Mendelian with gene unknown, complex with or without monogenic forms, acquired, grouping). Most disagreements were between complex and complex with monogenic forms (8 of 30 complex) and between acquired and grouping or complex (10 of 40 acquired). Recorded in report/audits/disease_genetics_check_model.json.
- **Approvals.** Of 286 diseases outside cancer and infection with an FDA orphan approval, the landscape counted 218 as approved at the same MONDO term; 56 more are counted at a parent or subtype, and 12 (4%) are missed, mostly antidotes for poisonings approved before trial registration. Recorded in report/audits/orphan_approvals_check.json.
- **Other registries.** Of 149 seeded monogenic diseases counted as never tried, a search of every public trial registry found a registered drug trial for 16 (11%), 4 of them only outside ClinicalTrials.gov; the rest were trials of a parent or related disease name our mapping placed elsewhere. Recorded in report/audits/registry_check.json.
- **Expert review.** report/audits/disease_genetics_review.csv holds 130 seeded diseases for a clinical geneticist to classify: more from the less certain classes, five chromosomal, and 25 more (15 acquired, 10 complex) that only the model classified.

### Caveats

- **Judgements cover only 207 of 23,264 human disease terms.** They are diseases companies chose to develop drugs for, so the one-drug share (34% of judged) can't be extended to untried diseases.
- **Why one drug falls short is answered for only 9 of the 130 unsolved terms.** The widening of 2026-12-04 asked the question of every disease with two or more approved pathways (adding 20 two-pathway diseases and 23 mean-change diseases). It moved 3 diseases to different patients; the rest have no published comparison in patients who failed a first drug. That evidence gap, not the rule, is what limits the answer.
- **Older indications add little.** Of the 50 diseases drugged before the atlas window, 31 have no current FDA label for the disease, 7 have no controlled trials, 4 can't be compared, and 8 are judged.
- **Most diseases with a defined genetic cause never reach a drug trial.** 8,337 of 8,741 (95%), and 7,125 of the 7,372 monogenic ones (97%).
