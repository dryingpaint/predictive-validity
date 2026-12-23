# Robustness checks (written by `lessons.py robust`)

## Engagement held, by class outcome

Engagement headline matched in 64 of 118 approved classes and 53 of 99 never-approved classes (Fisher p = 1.00). Among the 117 tiles with engagement held, efficacy was contradicted in 21 of 53 never-approved and 5 of 64 approved classes.

## Efficacy contradicted among tiles with engagement held, by readout tier (Wilson 95 %)

| tier | contradicted / n | share | 95 % |
|---|---|---|---|
| Direct (occupancy, free target) | 9/32 | 0.28 | 0.16-0.45 |
| Proximal (the target's product) | 7/43 | 0.16 | 0.08-0.30 |
| Downstream biomarker | 8/40 | 0.20 | 0.10-0.35 |

Chi-square tier x contradicted p = 0.45; direct vs the rest, Fisher p = 0.45. The tier is the headline engagement track's. With the best tier among a tile's matched engagement tracks instead:

- Direct (occupancy, free target): 10/37 = 0.27 (0.15-0.43)
- Proximal (the target's product): 7/40 = 0.17 (0.09-0.32)
- Downstream biomarker: 8/38 = 0.21 (0.11-0.36)
- chi-square p = 0.59

Direct-tier tiles outside neurology and psychiatry: 8 of 30 contradicted; non-direct outside: 15 of 76.

## Sensitivity: the drafters' statuses instead of the adjudicated ones

Engagement held in 136 tiles (adjudicated: 117); efficacy contradicted among them in 25 (adjudicated: 26). Compared safety contradictions: 142 (adjudicated: 142), 138 in common.

## Safety packages that serve more than one tile

156 typed contradictions on 129 model systems; systems in more than one tile: `cyno-monkey-ro` (2 tiles); `cyno-repeat-dose-tox` (4 tiles); `cynomolgus-toxicology` (2 tiles); `ganetespib-mouse-tox` (2 tiles); `pamiparib-mda-mb-436-xenograft` (2 tiles); `ramucirumab-cyno-repeat-dose-tox` (2 tiles); `rat-dog-glp-tox` (2 tiles); `rat-dog-toxicology` (2 tiles); `rat-monkey-toxicology` (2 tiles); `toripalimab-cynomolgus-repeat-dose-tox` (3 tiles). Harm rows: 194 by track, 170 unique (system, harm, type); the figure counts the unique rows.

## Second, blind coder on the safety typing

117 rows typed independently from the entry text (`safety_types_coder1.csv`, the first coding as written; `safety_types_coder2.csv`, the blind second). Type: 110 agree, kappa 0.906. Primary harm class: 110 agree, kappa 0.933; 116 share at least one harm class. Disagreements on type (coder 1 / coder 2 -> resolved in `safety_types.csv`):

- hepatitis-c-virus-infection-hcv-ns5b-nucleotide-inhibitors / `polrmt-mito-panel-retro`: stated_safe / silent -> stated_safe
- prostate-cancer-folh1-directed-depleters / `human-smg-tissue-autoradiography`: stated_safe / not_showable -> stated_safe
- type-1-diabetes-mellitus-slc5a2-inhibitors / `stz-rat`: silent / stated_safe -> stated_safe
- type-2-diabetes-mellitus-gcgr-glp1r-agonists / `cyno-monkey`: stated_safe / silent -> silent
- hodgkins-lymphoma-anti-pdcd1-antibodies / `nivolumab-cyno-tox`: silent / stated_safe -> silent
- mantle-cell-lymphoma-btk-inhibitors / `ibrutinib-gl-tox-rat-dog`: silent / stated_safe -> silent
- chronic-obstructive-pulmonary-disease-cxcr2-antagonists / `cyno-39wk-host-immunity`: silent / stated_safe -> stated_safe
