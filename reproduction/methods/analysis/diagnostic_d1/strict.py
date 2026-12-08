"""Post-hoc H versus T+ strict-score sensitivity using the frozen resampling code."""
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from formal.statistics import draws, interval
from qtm.common import SEED

OUT = ROOT / "reports" / "diagnostic_d1"
LOADS = ("2K", "12K", "36K")
MODELS = {"Flash": "results/packet_1/stages/1A.jsonl", "Pro": "results/packet_2/stages/2A.jsonl"}
REFS = {"Flash": "results/packet_1/contrasts.csv", "Pro": "results/packet_2/contrasts.csv"}
SPLIT = "results/packet_1/diagnostic_ids.json"


def write_csv(name, rows):
    with (OUT / name).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def load_records(path):
    retained = {}
    with (ROOT / path).open() as stream:
        for line in stream:
            row = json.loads(line)
            if row["arm"] not in ("H", "T+"):
                continue
            key = (row["base"], row["load"], row["arm"])
            assert key not in retained
            assert all(type(row[s]) is bool for s in ("strict_correct", "semantic_correct"))
            assert not row["strict_correct"] or row["semantic_correct"]
            retained[key] = {s: row[s] for s in ("domain", "type", "family", "strict_correct",
                                                 "semantic_correct", "format_class")}
    return retained


def bounds(vector, indices):
    delta_pp = 100. * vector
    lo, hi = interval(delta_pp[indices].mean(1))
    return dict(difference_pp=float(delta_pp.mean()), lo_pp=lo, hi_pp=hi)


def compare_published(stats, published):
    for ours, original in [("difference_pp", "difference_pp"), ("lo_pp", "ci_low"), ("hi_pp", "ci_high")]:
        assert stats[ours] == float(published[original]), (ours, stats[ours], published[original])
    for ours, original in [("h_success", "first_correct"), ("t_success", "second_correct"),
                           ("h_only", "gain"), ("t_only", "loss")]:
        if ours in stats:
            assert stats[ours] == int(published[original])


def summarize_binary(hvalues, tvalues, indices):
    h = np.array(hvalues, dtype=int)
    t = np.array(tvalues, dtype=int)
    stats = dict(n=len(h), h_success=int(h.sum()), t_success=int(t.sum()),
                 both_correct=int(((h == 1) & (t == 1)).sum()), h_only=int((h > t).sum()),
                 t_only=int((h < t).sum()), neither=int(((h == 0) & (t == 0)).sum()))
    return stats | bounds(h - t, indices)


def write_report(rows, interactions):
    strict = [r for r in rows if r["endpoint"] == "strict"]
    main = next(r for r in strict if r["cohort"] == "Flash all" and r["load"] == "36K")
    primary = next(r for r in rows if r["cohort"] == "Flash all" and r["load"] == "36K" and r["endpoint"] == "semantic")
    pro = next(r for r in strict if r["cohort"] == "Pro matched" and r["load"] == "36K")
    lines = [
        "# Strict-score sensitivity of H versus T+", "",
        "The frozen strict endpoint requires a terminal JSON object with a single integer answer field. "
        "The original semantic endpoint additionally accepts an unambiguous answer object following prose. "
        "Both endpoints below use the stored Boolean success fields for the same H and T+ trajectories.", "",
        "| Cohort | Load | Families | Strict H | Strict T+ | H only | T+ only | H minus T+ (pp), 95% interval |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for r in strict:
        lines.append(f"| {r['cohort']} | {r['load']} | {r['n']} | {r['h_success']} | {r['t_success']} | "
                     f"{r['h_only']} | {r['t_only']} | {r['difference_pp']:+.2f} [{r['lo_pp']:+.2f}, {r['hi_pp']:+.2f}] |")
    lines += [
        "",
        f"At 36K on all 60 Flash families, the strict difference is {main['difference_pp']:+.2f} pp, compared with "
        f"{primary['difference_pp']:+.2f} pp [{primary['lo_pp']:+.2f}, {primary['hi_pp']:+.2f}] on the prespecified semantic endpoint. "
        f"Applying the original rule descriptively, the strict lower confidence limit of {main['lo_pp']:+.2f} pp is below "
        "the required −5 pp. The strict point estimate lies within five points, while the interval includes larger losses. "
        f"The original primary inference continues to use semantic success. At this load strict scoring removes credit from "
        f"{primary['h_success'] - main['h_success']} H answers and {primary['t_success'] - main['t_success']} T+ answers that are correct under semantic scoring. "
        f"On the 30 Pro families at 36K, the strict lower limit of {pro['lo_pp']:+.2f} pp also falls below −5.",
        "",
        "The Flash matched and Pro matched rows reuse the same 30 diagnostic families, including all loads. "
        "For the additional within-family model interaction, each family's Flash H-minus-T+ difference is subtracted from its Pro counterpart.", "",
        "| Load | Strict matched Pro minus Flash change in H−T+ (pp) | Paired 95% interval |",
        "|---|---:|---|",
    ]
    for r in interactions:
        if r["endpoint"] == "strict":
            lines.append(f"| {r['load']} | {r['difference_pp']:+.2f} | [{r['lo_pp']:+.2f}, {r['hi_pp']:+.2f}] |")
    lines += [
        "", "## Computation and checks", "",
        "Base IDs are sorted lexicographically before pairing. Each base represents one distinct target family. "
        "The frozen formal.statistics.draws routine uses NumPy default_rng(75062026), sorts the nine domain-by-dependency strata, draws each stratum's original number of families with replacement, then concatenates its indices across strata. "
        "H and T+ share each family's index throughout. The cross-model interaction uses all four stored observations per matched family with the same index. "
        "Each interval uses 10,000 replicates and NumPy quantile at 0.025 and 0.975 with its default linear interpolation. "
        "The mean within-family difference in the success indicator is multiplied by 100 for percentage points. "
        "The sampling uncertainty applies to the observed families and their single realized runs.", "",
        "The corresponding semantic differences, lower and upper limits agree exactly with all nine archived comparisons and all three archived model interactions. "
        "For each of the nine two-arm comparisons, semantic success and paired discordance counts also agree. "
        "No multiplicity adjustment is applied to the supplementary sensitivity intervals.", "",
        "The [paired statistics](strict_statistics.csv) include both outcomes with round-trip numerical precision. "
        "The [family pairs](strict_pairs.csv) carry both endpoint scores and output-format classes. Complementary files give "
        "the [matched interaction](strict_model_interactions.csv), [replicate distribution](strict_bootstrap_counts.csv) and [input hashes and resampling details](strict_provenance.json). "
        "Each paired record can appear in the full Flash and matched Flash cohorts. Their denominators are stated separately.",
    ]
    (OUT / "STRICT_SENSITIVITY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    records = {model: load_records(path) for model, path in MODELS.items()}
    refs = {}
    for model, path in REFS.items():
        with (ROOT / path).open() as stream:
            refs[model] = {(r["contrast"], r["load"]): r for r in csv.DictReader(stream)}
    selected = json.loads((ROOT / SPLIT).read_text())
    diagnostic = set(selected)
    all_bases = {base for base, _, _ in records["Flash"]}
    assert len(all_bases) == 60 and len(diagnostic) == len(selected) == 30
    assert {base for base, _, _ in records["Pro"]} == diagnostic <= all_bases
    summary, pairs, interactions, histograms = [], [], [], []
    provenance = {}
    cohorts = [("Flash all", "Flash", all_bases, "Flash", "H vs T+"),
               ("Flash matched", "Flash", diagnostic, "Pro", "Flash matched H vs T+"),
               ("Pro matched", "Pro", diagnostic, "Pro", "Pro matched H vs T+")]
    differences = {}
    for cohort, model, bases, source, contrast in cohorts:
        ids = sorted(bases)
        for load in LOADS:
            h = [records[model][i, load, "H"] for i in ids]
            t = [records[model][i, load, "T+"] for i in ids]
            assert len({x["family"] for x in h}) == len(ids)
            for a, b in zip(h, t):
                assert all(a[k] == b[k] for k in ("family", "domain", "type"))
            strata = tuple((r["domain"], r["type"]) for r in h)
            indices = draws(strata)
            assert indices.shape == (10000, len(ids))
            draw_hash = hashlib.sha256(indices.astype("<i8").tobytes()).hexdigest()
            design = dict(ids=ids, strata={f"{a}/{b}": n for (a,b),n in sorted(Counter(strata).items())},
                          draw_index_sha256_le_int64=draw_hash)
            assert provenance.setdefault(cohort, design) == design
            for i, a, b in zip(ids, h, t):
                pairs.append(dict(cohort=cohort, load=load, base=i, family=a["family"], domain=a["domain"],
                                  dependency_type=a["type"], h_semantic=int(a["semantic_correct"]),
                                  t_semantic=int(b["semantic_correct"]), h_strict=int(a["strict_correct"]),
                                  t_strict=int(b["strict_correct"]), h_format=a["format_class"], t_format=b["format_class"]))
            for endpoint in ("strict", "semantic"):
                field = endpoint + "_correct"
                hvalues, tvalues = [r[field] for r in h], [r[field] for r in t]
                stats = summarize_binary(hvalues, tvalues, indices)
                if endpoint == "semantic":
                    compare_published(stats, refs[source][contrast, load])
                summary.append(dict(cohort=cohort, load=load, endpoint=endpoint, **stats))
                delta = np.array(hvalues, dtype=int) - np.array(tvalues, dtype=int)
                for net, count in sorted(Counter(delta[indices].sum(axis=1).tolist()).items()):
                    histograms.append(dict(cohort=cohort, load=load, endpoint=endpoint, net_successes=net,
                                           difference_pp=100. * net / len(ids), reps=count))
                differences[cohort, load, endpoint] = delta
    assert provenance["Flash matched"] == provenance["Pro matched"]
    for load in LOADS:
        common = sorted(diagnostic)
        for base in common:
            for k in ("domain", "type", "family"):
                assert records["Flash"][base, load, "H"][k] == records["Pro"][base, load, "H"][k]
        indices = draws(tuple((records["Flash"][i, load, "H"]["domain"], records["Flash"][i, load, "H"]["type"])
                              for i in common))
        for endpoint in ("strict", "semantic"):
            delta = differences["Pro matched", load, endpoint] - differences["Flash matched", load, endpoint]
            stats = bounds(delta, indices)
            if endpoint == "semantic":
                compare_published(stats, refs["Pro"]["Model interaction H vs T+", load])
            interactions.append(dict(load=load, endpoint=endpoint, n=len(common), **stats))
    write_csv("strict_statistics.csv", summary)
    write_csv("strict_pairs.csv", pairs)
    write_csv("strict_bootstrap_counts.csv", histograms)
    write_csv("strict_model_interactions.csv", interactions)
    inputs = [*MODELS.values(), *REFS.values(), SPLIT, "formal/statistics.py", "qtm/common.py"]
    meta = dict(scientific_status="post-hoc sensitivity", resamples=10000, seed=SEED, numpy_version=np.__version__,
                generator=type(np.random.default_rng(SEED).bit_generator).__name__, quantile_method="linear",
                paired_statistic="100 * mean(H score - T+ score)", semantic_two_arm_checks=9,
                semantic_interaction_checks=3, cohort_designs=provenance,
                input_sha256={p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in inputs})
    (OUT / "strict_provenance.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    write_report(summary, interactions)
    print("PASS: 9 strict two-arm contrasts, 3 matched interactions, 12 original semantic effects exactly reproduced.")


if __name__ == "__main__":
    main()
