# Target-selection benchmark

Can a method tell, before a drug enters Phase 2, whether its target drives the disease?

## Release (`release/v1/`)

| File | Contents |
|:--|:--|
| `pairs.csv` | One row per target–disease pair: `pair_id` (`<Ensembl gene>|<MONDO id>`), gene symbol, disease, area, `first_entry` (the date a drug on the gene first entered Phase 2 or 3 for the disease), `first_phase`, `split` |
| `labels_dev.csv`, `labels_test.csv` | Outcomes per pair (empty where follow-up has not elapsed) |
| `manifest.json` | Snapshot date, code commit, counts, checksums |

Pairs whose target already had a drug approved for the disease at `first_entry` are left out.

**Splits.** `dev`: pairs first tested 2008–2019. `test`: 2020–2022, scored once per method. `prospective`: 2023 on, no outcomes yet.

**Outcomes.**
- `advanced`: a pair first entered at Phase 2 reached Phase 3 or approval within 4 years (dev and test).
- `approved`: a drug on the gene was FDA-approved for the disease within 8 years (dev only).
- `not_causal`: a drug that engaged the target failed because the target was not causal for the disease (dev only).

## Submitting

A CSV with `pair_id`, `score` (higher means the target is more likely right) and, optionally, `rationale` (plain-language reasons; not scored). Score any subset of pairs; coverage is reported.

```
.venv/bin/python -m benchmark.score my_method.csv --split test
```

Per outcome: AUROC and the risk ratio of the method's top group (its top value if it gives two, else its top 20%) against the rest, both with 95% intervals from resampling genes.

## Rules

- Use only information dated before each pair's `first_entry`. Test labels come from public registries, so the test split is on trust; only the prospective split is truly unseen.
- A model trained on text written after a pair's `first_entry` has likely seen its outcome. Report the training cutoff and score such a model on the prospective split, or show it does not recall outcomes (`benchmark.llm_baseline`'s recall probe).

## Baselines

`python -m benchmark.baselines` writes the evidence-line baselines to `submissions/` and scores every submission there into `output/leaderboard.csv`. `python -m benchmark.llm_baseline` adds a language-model baseline with rationales, a recall probe and a hindsight check of each rationale.
