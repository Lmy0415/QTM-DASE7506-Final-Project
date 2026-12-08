# Beyond Context Compression: When Does Queryable Tool Memory Help LLM Agents?

Course repository for DASE7506 Advanced Machine Learning Methods, The University of Hong Kong. Scientific source: tag `qtm-final-3.2`, commit `557538dd45c7f642252177e986e1e2463c793635`. This repository has its own Git history and provides the course paper, archived evidence and credential-free reproduction commands.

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

Sixty integer-answer tasks cover aviation, baseball and food composition. They require a single-table filter, a cross-table join or reconciliation of exceptions. The three sizes (2K, 12K and 36K proxy tokens) preserve the question, necessary records and answer. The main Flash comparison has 1,260 trajectories. Question-timing and mechanism comparisons add 450 Flash trajectories. A matched 30-family comparison adds 450 Pro trajectories. Together they yield 2,160 formal trajectories and 270 shared summaries. The primary endpoint is semantic exact match. Strict exact match additionally requires the answer object to stand alone. Standalone end-to-end token cost charges each summary arm its full preparation cost.

## Findings

At 36K on Flash, enabling the query tools raised raw-input accuracy from 40/60 to 58/60, preview accuracy from 1/60 to 58/60 and summary accuracy from 2/60 to 53/60. H used 22.5% fewer tokens than T+ and solved 53/60 versus 58/60. The paired difference was −8.33 percentage points (95% interval −16.67 to 0.00). H met the efficiency criterion and missed the prespecified five-point accuracy noninferiority criterion. Four of its five net losses came from exception tasks.

At 12K on the matched 30-family sample, giving the summarizer the downstream question increased S0 successes from 1 to 21. With store access, S+ successes changed from 29 to 26. Both the access setting and the timing of the question matter when interpreting these comparisons.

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
```

Quick re-renders the 270 cached summaries, scores the final answer strings in all 2,160 trajectories, reconciles standalone provider tokens across recorded turns, recomputes the paired comparisons and both manuscript tables. Full also restores all 180 snapshots, compares independent SQL and Python truth, refits the fixed logistic and ridge models in a separate temporary directory, compares 7,560 decisions with their frozen counterparts, recomputes the D1 analyses, regenerates four vector figures and runs tool and scorer tests. Each command returns exit code 0 on success and writes `receipt.json`. An exception or integrity mismatch returns a nonzero exit code. The output directory contains per-step diagnostics. [Quick receipt](reproduction/receipts/quick.json) · [Full receipt](reproduction/receipts/full.json)

On one clean Apple Silicon checkout with CPython 3.11.2, Quick took 1.52 seconds and Full took 15.51 seconds. The reported peak process memory was 108 MiB and 216 MiB respectively. The installed environment occupied 391 MiB and the Git checkout 14.9 MiB. Temporary replay files require additional space. [Measured resources](reproduction/receipts/macos.json)

Expected results include 41,492,423 standalone tokens, 51 formal summary cells, 135 contrast rows, and 140 policy interval rows. At 36K the matched zero-complete-row subset yields T+ 41/41 and T0 1/41. The subsequent Flash study completed 360 new trajectories on the same 30 diagnostic families. It measures four tool-capability settings at 2K, five fixed preview budgets at 36K, and two representation-specific aggregation contrasts. Full replay also rescores these 360 outcomes and regenerates their response curve and interval tables. [Follow-up results and comparisons](results/extension/contrasts.csv)

The article and compiled vector graphics are in `paper/`. The frozen snapshot and response projections are in `evidence/`, graded data in `results/`, policy and diagnostic tables in `analysis/`, implementation in `src/`, and replay methods in `reproduction/`. The archive contains model final answers, per-turn token counts, bounded tool events and summary text. Replayed values reconcile with the original records. The original account journal and provider request identifiers stay private.

**Data acquisition.** The default replay already includes the frozen snapshots from OurAirports, Lahman baseball and USDA FoodData Central. To fetch the pinned upstream source releases separately, run `python reproduction/fetch_sources.py --output sources-local` while online. The downloader checks their recorded digests. [Data sources, modifications and redistribution notices](DATA_LICENSES.md)

**Fresh execution.** DeepSeek hosts the Flash and Pro models. There is no downloadable model checkpoint. To run the recorded queue against the current service on a POSIX host, set your own `DEEPSEEK_API_KEY` and run `python fresh.py --execute --budget-usd 2.00 --output fresh-run`. The amount is an example hard cap; a complete schedule can cost more. Repeating the command uses the same journal and does not regenerate saved jobs. Provider versions, sampling and prices can change. To test wiring without credentials or charges use `python fresh.py --dry-run --budget-usd 0.01 --max-jobs 182 --output mock-run`. Mock responses are for software testing only.

**Optional typesetting.** Unzip `paper/overleaf_submission.zip` and run `tectonic main.tex`, or run pdfLaTeX, BibTeX and two more pdfLaTeX passes on `main`. The PDF is already included. Numerical reproduction uses Matplotlib’s non-interactive backend and bundled fonts.

## Limitations and authorship

The three fixed domains, recurring templates and semi-synthetic exceptions limit generalization. The query interface combines access with exact computation. Local query execution and feature extraction fall outside provider token counts. The policy analysis is exploratory, and its intervals condition on the saved rollouts and decisions. The paper discusses the remaining limitations.

Ziqi Wang, Maoyuan Li, Yang Guo and Qiushi Jiang confirmed equal collaboration. Their responsibilities and the assistance of Gemini, ChatGPT, Claude and Codex are documented in the manuscript, [contribution statement](CONTRIBUTIONS.md) and [AI disclosure](AI_DISCLOSURE.md).
