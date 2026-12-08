# Offline evidence and reproduction

From the repository root, run `python reproduce.py quick --output reproduced/quick` for the original core results, including paired statistics, answer rescoring, summary verification and the two original manuscript tables. Run `python reproduce.py full --output reproduced/full` to also verify 180 SQL and Python truths, refit the frozen out-of-fold policy, compare all decisions, rebuild the diagnostic tables and regenerate all five figures, including the follow-up preview-budget response. Both modes write a JSON receipt and require only the packages in requirements.txt. [Environment setup and expected outputs](../README.md)

The public archive contains the task snapshots, scoring labels, tool-call projections, terminal answers, token usage and rendered and original summary texts. Account-level request identifiers, billing journals and provider credentials are retained privately. The public replay reconstructs scientific results independently of those accounting records. It uses the original seed 75062026 and 10,000 stratified family bootstrap draws for the formal and policy comparisons.

The numerical inputs and statistical code for the paired verifier are listed in `science.sha256`. Public evidence and implementation digests are listed in `../evidence/public_inputs.sha256`. Downstream tables are in `../analysis` and `../results`. The recorded hash commitments cover all 270 summaries. The provenance of the public snapshot extracts is documented in `../DATA_LICENSES.md`.

Full is the complete credential-free path. It also reconstructs 360 follow-up outcomes, 12 arm summaries, 24 paired semantic or strict contrasts, the failure classes and the preview response figure. Outputs are in the `extension/` subdirectory.

Run `python reproduction/extension/verify.py` at the repository root for the independent follow-up feasibility check. Optional mock and paid entry points are documented in the [root README](../README.md).

Full also checks Table III and the appendix. The standalone check is `python reproduction/appendix.py --output reproduced/appendix`. It writes matched-control CSVs, manuscript table fragments and `appendix-receipt.json` under the selected output directory.
