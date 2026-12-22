# The atlas tables the paper reports

The manuscript's model-system analysis (Fig. 3, Extended Data Figs 5 and 6) covers the 166 mechanisms tried in at
least three Phase 2 programs that the atlas held when the analysis was fixed. These are the tables those figures
read, as they stood at commit `840d5ea`:

- `glance.csv` (from `analyses/model-system-atlas/glance.csv`)
- `families.csv`, `efficacy_direction.csv`, `efficacy_outcome.csv`, `engagement_vs_efficacy.csv`,
  `engagement_summary.csv`, `family_rates.csv`, `safety_misses.csv` (from `analyses/model-system-atlas/lessons/`)

`report/figures.py` reads them through `ATLAS_FROZEN`. Nothing writes here.

The atlas has grown since: `glance.csv` and `lessons/` one level up cover 186 three-program mechanisms, and
`second_tier/` the two-program ones. No paper figure reads those. On the 186, the share of positive efficacy
predictions that held is 98 of 217 for models driven by the disease's cause and 47 of 161 for models driven by
another trigger, against 80 of 178 and 27 of 137 here.
