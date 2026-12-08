# Beyond Context Compression: When Does Queryable Tool Memory Help LLM Agents?

Private course repository for DASE7506 Advanced Machine Learning Methods, The University of Hong Kong. Scientific source: tag `qtm-final-3.2`, commit `557538dd45c7f642252177e986e1e2463c793635`. This repository has its own Git history and contains the materials for group review.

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

## Files and reproduction

| Location | Contents |
| --- | --- |
| `paper/` | Editable IEEE manuscript and figures for review, with a compiled review copy |
| `src/`, `analysis/` | Deterministic code and frozen analysis inputs or summaries |
| `results/` | Reviewed numerical evidence from the underlying formal runs |
| `reproduction/` | Offline verification materials and member review checklists |
| `DATA_LICENSES.md` | Source attribution and applicable data licenses |
| `CONTRIBUTIONS.md`, `AI_DISCLOSURE.md` | Planned work packages, approval status and AI assistance |

From the repository root, use Python 3.12 with the NumPy version in `requirements.txt`. With that environment installed, the check runs entirely offline.

```sh
python -B reproduction/verify.py
```

The verifier reads the graded outcomes, summary commitments and saved policy decisions. It recomputes the reported pairwise statistics. Full replay from raw responses requires the private research archive. The local full-replay results are documented in [FROZEN_VERIFICATION.md](reproduction/FROZEN_VERIFICATION.md).

## Limits and approval

The three fixed domains, recurring templates and semi-synthetic exceptions limit generalization. The query interface combines access with exact computation. Local query execution and feature extraction fall outside provider token counts. The policy analysis is exploratory, and its intervals condition on the saved rollouts and decisions. The paper discusses the remaining limitations.

The manuscript lists WANG Ziqi, LI Maoyuan, GUO Yang and JIANG Qiushi in that order. Its Author Contributions section allocates 25% of the planned workload to each member. The locally held course PDF and Overleaf package also include their student identifiers. Each member’s actual contributions and approval of the course submission are pending. See the [work allocation and individual checklists](CONTRIBUTIONS.md) and the [AI assistance disclosure](AI_DISCLOSURE.md).
