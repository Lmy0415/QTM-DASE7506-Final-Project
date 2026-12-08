# Tool Output Representation and Query Access in LLM Agents

We study how much of a structured tool output an LLM agent should see immediately when it can query the original records later. This repository accompanies our DASE7506 paper at The University of Hong Kong. [Paper PDF](paper/QTM_Review.pdf) · [Overleaf source](paper/overleaf_submission.zip)

## Motivation and questions

A long tool result can contain the record needed to answer a later question. Sending every row costs tokens. Sending only a preview or a summary can discard that record. If the original rows remain accessible, how much should the agent see before the question arrives? When does the cost of finding and combining evidence outweigh the tokens saved in the initial message?

## Interfaces and experiment

The main comparison crosses three initial representations with two access settings. A seventh interface starts with handles, schemas and up to two sample rows. Every arm can call the same arithmetic tool. Query access adds description, pagination, filtering/projection and aggregation on one handle at a time.

| Initial evidence | Arithmetic only | Arithmetic and query access |
| --- | --- | --- |
| Full structured rows | R0 | R+ |
| Schema with head/tail rows | T0 | T+ |
| Cached model summary | S0 | S+ |
| Handles, schemas and examples | — | H |

We constructed 60 distinct task families covering aviation, baseball and food composition. They require a single-table filter, a cross-table join or reconciliation of exceptions. The three sizes (2K, 12K and 36K proxy tokens) preserve the question, necessary records and answer. The main Flash comparison has 1,260 trajectories. Question-timing and mechanism comparisons add 450 Flash trajectories. A matched 30-family comparison adds 450 Pro trajectories. These original experiments yielded 2,160 formal trajectories on 180 nested snapshots and 270 shared summaries. We subsequently specified and ran 360 additional matched trajectories on the same 30 diagnostic families (120 capability comparisons, 150 preview-budget runs and 90 aggregation ablations). In total we recorded 2,520 trajectories. The primary endpoint is semantic exact match. Strict exact match additionally requires the answer object to stand alone. Standalone end-to-end token cost charges each summary arm its full preparation cost.

## Findings

At 36K on Flash, enabling the query tools raised raw-input accuracy from 40/60 to 58/60, preview accuracy from 1/60 to 58/60 and summary accuracy from 2/60 to 53/60. H used 22.5% fewer tokens than T+ and solved 53/60 versus 58/60. The paired difference was −8.33 percentage points (95% interval −16.67 to 0.00). H met the efficiency criterion and missed the prespecified five-point accuracy noninferiority criterion. Four of its five net losses came from exception tasks.

At 12K on the matched 30-family sample, giving the summarizer the downstream question increased S0 successes from 1 to 21. With store access, S+ successes changed from 29 to 26. Both the access setting and the timing of the question matter when interpreting these comparisons.

In the follow-up at 2K, adding schema inspection and pagination to arithmetic raised semantic success from 8/30 to 29/30. Adding filtering then reduced mean end-to-end tokens from 11,040 to 7,412, with 29/30 correct in both conditions. Strict success counts were 5, 14, 25 and 24 out of 30 along the four-step capability ladder. At 36K, metadata alone and previews capped at 300, 600, 1,200 and 2,400 proxy tokens gave 29, 27, 30, 28 and 29 successes out of 30. These results describe the tested ordering and preview rule. [Paired contrasts](results/extension/contrasts.csv)

### Matched follow-up results

The four cumulative 2K settings had identical initial previews.

| Cumulative capabilities | Semantic | Strict | Mean E2E tokens |
|---|---:|---:|---:|
| Calculator | 8/30 | 5/30 | 3,397 |
| + Schema and pagination | 29/30 | 14/30 | 11,040 |
| + Filter, project and sort | 29/30 | 25/30 | 7,412 |
| + Aggregation | 29/30 | 24/30 | 7,745 |

 The PDF appendix shows actual previews, the evidence-certificate rules, all follow-up results and seven static-policy baselines. In a post-hoc comparison of three repeated controls, the same 36K T+ settings scored 30/30 in the original study and 28/30 later. The two 36K R+ runs both scored 29/30 but switched outcomes on two families. These are single repeats. [Capability table source](paper/generated/capability.tex) · [Matched scores and switches](results/consistency/controls.csv) · [Subgroup counts](results/consistency/subgroups.csv)

## Offline policy and diagnostics

The cost-sensitive observation policy (CSOP) chooses among R0, H and T+ before it sees the question. At the original illustrative penalty of 0.02, it solved 170/180 at 7,296.75 mean tokens. Both main controls selected T+ throughout and solved 173/180 at 8,220.61. The paired utility difference was +0.0018 (95% interval −0.0170 to +0.0176). At 0.04, 18 held-out cases changed the load-only training choice near a utility tie. The comparison with fixed T+ remained inconclusive. At 0.08 and 0.16 the policy had lower family-held-out utility than Load-only.

The post-hoc evidence audit found 41 large previews with no complete protected row. T+ solved all 41 and T0 solved one. Full-record coverage cannot establish answer sufficiency. In some traces a correct tool result preceded an incorrect submitted answer or invalid output format. These observations distinguish evidence exposure, later acquisition and terminal scoring.

## Reproduce the paper

Use CPython 3.11 on a 64-bit machine. Run these commands at the root of a fresh checkout. Installing the pinned packages takes network access once. Both replay modes then run offline and need no credentials, LaTeX or PDF converters.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python reproduce.py quick --output reproduced/quick
python reproduce.py full --output reproduced/full
python reproduction/extension/verify.py
```

**Full is the complete credential-free scientific replay, including the follow-up.** Quick checks the original core study: it renders the 270 cached summaries, grades 2,160 terminal answers, reconciles provider tokens, and reproduces the original paired statistics and the two original tables. Full also verifies independent SQL and Python answers for all 180 snapshots, refits the fixed policy for comparison with 7,560 saved decisions, reproduces the evidence diagnostics, and runs the engineering checks. It reconstructs all 360 follow-up scores, 12 condition summaries and 24 paired contrasts. Full also verifies the generated appendix and main-text capability table against the archived evidence. To check those materials separately, run `python reproduction/appendix.py --output reproduced/appendix`. The five regenerated figures cover the main comparison, question timing, dependency and model comparisons, policy selection, and preview-budget response. Each replay writes a machine-readable `receipt.json` and exits nonzero on failure. The third command independently checks follow-up reference paths and preview nesting at 2K and 36K. [Quick receipt](reproduction/receipts/quick.json) · [Full receipt](reproduction/receipts/full.json)

On one clean Apple Silicon checkout with CPython 3.11.2, Quick took 1.52 seconds and Full took 15.51 seconds. The reported peak process memory was 108 MiB and 216 MiB respectively. The installed environment occupied 391 MiB and the Git checkout 14.9 MiB. On a first run, font-cache creation, the host and numerical-library fitting can extend replay to one or two minutes or longer. Temporary replay files require additional space. [Measured resources](reproduction/receipts/macos.json)

We provide the [Ubuntu workflow definition](reproduction/ci/ubuntu-offline.yml). Its Quick, Full and feasibility steps each produce a machine-readable receipt. Published macOS measurements above describe the measured host.

Expected results include 41,492,423 standalone tokens, 51 formal summary cells, 135 contrast rows, and 140 policy interval rows. At 36K the matched zero-complete-row subset yields T+ 41/41 and T0 1/41. The subsequent Flash study completed 360 new trajectories on the same 30 diagnostic families. It measures four tool-capability settings at 2K, five fixed preview budgets at 36K, and two representation-specific aggregation contrasts. Full replay also rescores these 360 outcomes and regenerates their response curve and interval tables. [Follow-up results and comparisons](results/extension/contrasts.csv)

The article and compiled vector graphics are in `paper/`. The frozen snapshot and response projections are in `evidence/`, graded data in `results/`, policy and diagnostic tables in `analysis/`, implementation in `src/`, and replay methods in `reproduction/`. The archive contains model final answers, per-turn token counts, bounded tool events and summary text. Replayed values reconcile with the original records. The original account journal and provider request identifiers stay private.

**Data acquisition.** The default replay already includes the frozen snapshots from OurAirports, Lahman baseball and USDA FoodData Central. To fetch the pinned upstream source releases separately, run `python reproduction/fetch_sources.py --output sources-local` while online. The downloader checks their recorded digests. [Data sources, modifications and redistribution notices](DATA_LICENSES.md)

**Optional fresh generation.** To exercise the follow-up runner, choose one of these commands. The first dispatches one mock job without credentials. The second requires your own DeepSeek API key in `DEEPSEEK_API_KEY` and explicitly authorizes paid calls.

```sh
python fresh_extension.py --dry-run --budget-usd 0.01 --max-jobs 1 --output mock-followup
python fresh_extension.py --execute --budget-usd 2.00 --output fresh-followup
```

USD 2.00 is an example hard cap and may cover only part of the queue. The original study has a separate optional entry point, `python fresh.py --execute --budget-usd 2.00 --output fresh-run`. These commands use current provider-hosted models, whose versions and stochastic outputs can differ from the recorded runs. [Follow-up specification and feasibility](reproduction/extension/README.md)

**Cost accounting.** We use standalone end-to-end provider tokens as the primary efficiency metric. At the applicable rates, original formal usage was about USD 4.46. The original ledger, including preflight and development regressions, valued confirmed usage at USD 4.794308344. Follow-up usage added USD 0.628052748. Together these two ledgers give USD 5.422361092 confirmed, USD 0.129813900 unresolved and USD 5.552174992 as the accounting upper bound. The earlier feasibility pilot has its own ledger (USD 0.384410004) and falls outside these totals. These usage valuations do not establish a final invoice and exclude local computation, storage, human labor and AI-assistant subscriptions. We publish aggregate figures and keep account records private.

**Optional typesetting.** Unzip `paper/overleaf_submission.zip` and run `tectonic main.tex`, or run pdfLaTeX, BibTeX and two more pdfLaTeX passes on `main`. The PDF is already included. Numerical reproduction uses Matplotlib’s non-interactive backend and bundled fonts.

## Limitations and authorship

The three fixed domains, recurring templates and semi-synthetic exceptions limit generalization. The query interface combines access with exact computation. Local query execution and feature extraction fall outside provider token counts. The policy analysis is exploratory, and its intervals condition on the saved rollouts and decisions. The paper discusses the remaining limitations.

Our roles and use of research tools are documented in [Author contributions](CONTRIBUTIONS.md) and [AI assistance](AI_DISCLOSURE.md). The original scientific archive is identified by `qtm-final-3.2` at `557538dd45c7f642252177e986e1e2463c793635`.
