# Offline reproduction

The shared package starts with one scored record per formal trajectory. These records are a field projection of the frozen results at `qtm-final-3.2` (commit `557538dd45c7f642252177e986e1e2463c793635`). It also includes one commitment per rendered shared summary. During packaging, both hashes in every commitment were checked against the original generated and rendered text. The private archive retains the full source data, provider responses, observations and request histories. The shared verifier can reproduce the statistical comparisons downstream of scoring. Re-extracting answers or evidence from individual completions requires the private archive.

Use CPython 3.12 and NumPy 1.26.4, as specified in the tagged statistical environment. In an existing environment containing NumPy, run the following command from the repository root.

```sh
python -B reproduction/verify.py
```

The verifier reads `science.sha256` in this directory and checks the selected numerical inputs and source modules before computation. It verifies both correctness counts and mean standalone end-to-end tokens within all formal cells, and calls the frozen stratified family bootstrap to recompute all 135 published contrast rows across the Flash and Pro tables. The Pro table also includes the Flash reference contrasts.

For the cost-sensitive policy, the verifier checks all 63 fold definitions, uses the stored out-of-fold predictions to reproduce CSOP's decisions, and recomputes both training-only controls directly from the training instances at each penalty. It joins the selected actions to the tagged outcomes, verifies policy accuracy, mean costs and utilities, and compares 140 bootstrap interval rows for utility and strict utility with their released values. These operations use the stored models' predictions. They require no fitting or inference service.

The diagnostic checks compare the paired strict and semantic outcome fields with the formal outcomes, then rebuild the stratified intervals. They join the published 36K zero-coverage annotation to both experimental arms. Row membership and evidence certification originate in the frozen private audit. The annotations describe protected records and retain the original qualification concerning answer sufficiency.

## File guide

| Location | Contents |
|---|---|
| `results/outcomes.csv` | One row per stage, instance and arm, with paired identifiers, scores, resource counts and evidence flags |
| `results/summary_commitments.csv` | Task and binding, content digests, visible size and structural completion for all 270 shared summaries |
| `results/flash/` and `results/pro/` | Tagged cell summaries, subgroup results and formal paired comparisons |
| `analysis/csop/` | Specifications, input features, folds, predictions, decisions, selected outcomes, performance tables and utility intervals |
| `analysis/d1/` | Protected-record coverage, H/T+ behavior groups, policy-switch diagnostics and paired strict-score sensitivity |
| `analysis/diagnostics/` | Source tables for the amortization, evidence and dependency analyses |
| `src/` | Tagged statistical routines, feedback renderers, bounded read-only observation tools, formal execution loop with caller-supplied transport, and terminal scorers |
| `src/data/` | Frozen proxy token ranks and upstream license |

The source modules were copied byte for byte from the tag, with one excerpt in `src/qtm/agent.py`. That file retains the original `parse_answer` function used by the formal scorer. The excerpt removes unrelated development runtime and transport imports. The seed is 75062026, and the formal and policy comparisons draw 10,000 stratified bootstrap samples. The original checksums recorded in `analysis/csop/spec.json` refer to the full private archive's paths. The shared package records its current layout in `reproduction/science.sha256`.
