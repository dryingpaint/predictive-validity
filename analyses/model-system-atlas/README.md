# Model-system atlas (issue #76)

For each disease × mechanism (a tile) in every disease with a Phase 2 entrant in 2008–2019, with two names
for the same patients merged into one, whether the preclinical models the drug class relied on predicted what
happened in patients, on four questions (engagement, dose, efficacy, safety), stored as dated tracks in
`preclin.atlas_*` (migrations `db/133_atlas.sql`, `db/135_atlas_tracks.sql`, `db/137_atlas_comments.sql`, `db/138_atlas_all_diseases.sql`, `db/141_atlas_track_columns.sql`). The main paper figure is
`atlas_glance_main.*`; the supplementary figure is `atlas_glance_supplement_p1..p6.*`. `lessons/` is an exploratory
drill-down over the stored tiles (model families, engagement held against efficacy, the safety contradictions typed
by hand; `lessons/LESSONS.md`, `lessons/robustness.md`); its figures are not paper figures.

`DATABASE_URL` and `FIRECRAWL_API_KEY` live in `.env`. Only `class_audit.py store`, `fetch_sources.py store` and
`drafts/route_store.py` (through `drafts/track_store.py`) write to the database, each replacing its own unit.

```
.venv/bin/python analyses/model-system-atlas/lists.py                      # the disease list
.venv/bin/python analyses/model-system-atlas/class_audit.py [store]        # register and tracked tiles
.venv/bin/python analyses/model-system-atlas/fetch_sources.py [store]      # FDA review texts
# per tile, the agent passes in drafts/{DRAFT,CHECK,ADJ,MODELS,MODELS_CHECK}_TASK.md, then:
.venv/bin/python analyses/model-system-atlas/drafts/merge_models.py <slug>
.venv/bin/python analyses/model-system-atlas/drafts/lint.py
.venv/bin/python analyses/model-system-atlas/drafts/route_store.py [slug ...]
.venv/bin/python analyses/model-system-atlas/drafts/collect_questions.py   # open rule questions
.venv/bin/python analyses/model-system-atlas/glance.py
.venv/bin/python analyses/model-system-atlas/glance_nature.py main
.venv/bin/python analyses/model-system-atlas/glance_nature.py supplement
.venv/bin/python analyses/model-system-atlas/indications.py
.venv/bin/python analyses/model-system-atlas/burden.py
.venv/bin/python analyses/model-system-atlas/lessons/lessons.py all        # exploratory; read-only
```

## What counts as one mechanism

Within a disease, every drug that blocks a target is one mechanism, whatever its modality: an antibody against a
receptor and a small-molecule inhibitor of it are members of the same tile. Depleters, expression-lowering drugs
and agonists are separate mechanisms. `lists/class_audit/added_programs.csv` lists Phase 2 entries confirmed in the
trial registry that the database's trial links miss; `lists.py` counts them with the database's programs
(`lists/class_audit/AUDIT.md`, section 6).

`drafts/merge_models.py` appends a tile's added model systems to its draft. Run it once per tile, when the tile is
first compiled; a second run appends the same entries again.

## Two tiers

`drafts/tiles.json` lists the tiles every atlas figure and every paper number draws: mechanisms with at least three
programs in a disease. `drafts/tiles_two.json` lists a second tier, mechanisms with exactly two programs, worked
through the same passes and stored in the same tables. The second tier is tabulated apart, under `second_tier/`, and
no figure reads it; it is a replication set for what the first tier shows.

```
.venv/bin/python analyses/model-system-atlas/glance.py --tier second                       # second_tier/glance.csv
.venv/bin/python analyses/model-system-atlas/lessons/direction.py direction --tier second  # second_tier/efficacy_direction.csv
.venv/bin/python analyses/model-system-atlas/lessons/direction.py outcome --tier second    # second_tier/efficacy_outcome.csv
.venv/bin/python analyses/model-system-atlas/second_tier.py families                       # second_tier/families.csv
.venv/bin/python analyses/model-system-atlas/second_tier.py summary                        # second_tier/summary.csv
.venv/bin/python -m report.model_fidelity second     # cause against trigger on the second tier
```

A second-tier model system that no family rule assigns takes its family from `second_tier/overrides.csv`.
`report.model_fidelity second` labels the tier's models by the Fig. 3 rubric
(`report/audits/model_fidelity_labels_second_tier.csv`) and writes the share of positive efficacy predictions that
held, cause against trigger, with the resampled interval (`report/output/model_fidelity/second_tier.csv`).
