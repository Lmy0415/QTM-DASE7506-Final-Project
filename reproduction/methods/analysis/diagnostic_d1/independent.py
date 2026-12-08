"""Independent frozen-evidence calculations and agreement checks for the D1 audit."""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

import numpy as np

from formal.evidence import audit as original_certificate

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports/diagnostic_d1"
M1 = ROOT / "analysis/packet_3/m1"


def lines(name):
    with (ROOT / name).open() as source:
        return [json.loads(line) for line in source]


def csv_rows(path):
    with path.open(newline="") as source:
        return list(csv.DictReader(source))


def digest(string):
    return hashlib.sha256(string.encode()).hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def require(value, message):
    if not value:
        raise ValueError(message)


def instance_inventory(observations):
    manifest = lines("results/packet_1/task_manifest.jsonl")
    features = {r["instance"]: r for r in lines("results/formal_build/instance_features.jsonl")}
    specs = {r["base"]: r for r in lines("private/formal/task_spec.jsonl")}
    totals = {}
    zero = Counter()
    for m in manifest:
        i = m["instance"]
        snap = json.loads((ROOT / "state/formal_snapshots" / (i + ".json")).read_text())
        require(digest(encode(snap)) == m["snapshot_hash"], i)
        r = features[i]
        counts = r["truncation"]["retained"]
        require(len(snap) == len(counts) == len(m["tables"]), i)
        pieces = []
        num_seen = 0
        num_required = 0
        for handle, table, retained in zip(snap, m["tables"], counts):
            require(handle["table"] == table["table"], i)
            rows = handle["rows"]
            positions = set(table["positions"])
            hashes = {digest(encode(rows[j])) for j in positions}
            require(hashes == set(specs[m["base"]]["protected_hashes"][handle["table"]]), i)
            front = list(range((retained + 1) // 2))
            back = list(range(len(rows) - retained // 2, len(rows)))
            visible = set(front + back)
            num_seen += len(positions & visible)
            num_required += len(positions)
            meta = {k: handle[k] for k in ("handle_id", "table", "schema", "row_count")}
            pieces.append(encode(meta))
            pieces.extend(encode(rows[j]) for j in front)
            if len(rows) > retained:
                pieces.append("[rows omitted]")
            pieces.extend(encode(rows[j]) for j in back)
        fingerprint = digest("\n".join(pieces))
        require(fingerprint == r["t_hash"] == observations[i, "T+"]["initial_hash"] ==
                observations[i, "T0"]["initial_hash"], "Truncation reconstruction " + i)
        require(num_seen / num_required == r["t_protected_coverage"], i)
        totals[i] = {"protected_total": num_required, "protected_covered": num_seen}
        if m["load"] == "36K" and num_seen == 0:
            zero["instances"] += 1
            for a in ("T0", "T+"):
                for field in ("semantic_correct", "strict_correct"):
                    zero[a + "_" + field] += observations[i, a][field]
    return totals, dict(zero)


def strict_36k(observations):
    ids = sorted({i for (i, _) in observations if i.endswith("-36K")})
    groups = defaultdict(list)
    deltas = []
    discordant = []
    by_group = Counter()
    for index, i in enumerate(ids):
        h, t = observations[i, "H"], observations[i, "T+"]
        groups[h["domain"], h["type"]].append(index)
        deltas.append(int(h["strict_correct"]) - int(t["strict_correct"]))
        code = ("H" if h["semantic_correct"] else "") + ("T" if t["semantic_correct"] else "")
        by_group[code or "neither"] += 1
        if h["semantic_correct"] != t["semantic_correct"]:
            discordant.append({
                "instance": i, "group": code, "type": h["type"],
                "h_sufficient": h["sufficient_read"], "t_sufficient": t["sufficient_read"],
                "h_supported": h["protected_rows_supported"], "t_supported": t["protected_rows_supported"],
                "protected_total": h["protected_rows_total"],
            })
    # Written separately from formal.statistics.draws and aligned to sorted base and stratum order.
    rng = np.random.default_rng(75062026)
    sampled = np.zeros(10_000)
    delta_pp = np.asarray(deltas) * 100
    for stratum in sorted(groups):
        ids_in_group = groups[stratum]
        random_indices = rng.integers(0, len(ids_in_group), size=(10_000, len(ids_in_group)))
        sampled += delta_pp[np.asarray(ids_in_group)[random_indices]].sum(axis=1)
    ci = np.quantile(sampled / len(ids), [0.025, 0.975])
    for label in ("HT", "H", "T", "neither"):
        by_group.setdefault(label, 0)
    strict = {"h": sum(observations[i, "H"]["strict_correct"] for i in ids),
              "t": sum(observations[i, "T+"]["strict_correct"] for i in ids),
              "gain": deltas.count(1), "loss": deltas.count(-1), "difference_pp": delta_pp.mean(),
              "low_pp": ci[0], "high_pp": ci[1]}
    return strict, dict(by_group), discordant


def control_reconstruction(obs):
    cfg = json.loads((M1 / "spec.json").read_text())
    candidates = sorted(cfg["candidates"])
    penalties = [Fraction(str(x)) for x in cfg["lambdas"]]
    frozen = {(r["split"], r["fold"], r["instance"], Fraction(r["penalty"]), r["method"]): r["action"]
              for r in csv_rows(M1 / "decisions.csv")}
    folds = csv_rows(M1 / "folds.csv")
    all_instances = {i for i, a in obs if a == candidates[0]}
    folds_stats = Counter()
    selected = {}
    tagged = defaultdict(list)
    residual = []
    payouts = {}
    for lam in penalties:
        # Common positive divisor for all utilities; ranking uses integer sums exclusively.
        scale = 1000 * lam.denominator
        payouts[lam] = {(i, a): int(obs[i, a]["semantic_correct"]) * scale - lam.numerator * obs[i, a]["e2e_tokens"]
                        for i in all_instances for a in candidates}
    for f in folds:
        train = set(f["train_ids"].split())
        held = set(f["test_ids"].split())
        require(not train & held and train | held == all_instances, "overlap or omission")
        for lam in penalties:
            rewards = payouts[lam]
            subsets = {"global": train}
            for tier in ["2K", "12K", "36K"]:
                subsets[tier] = [i for i in train if i.endswith("-" + tier)]
            totals = {key: {a: sum(rewards[i, a] for i in subset) for a in candidates}
                      for key, subset in subsets.items()}
            for i in held:
                tier = i.split("-")[-1]
                for method, key in (("Load-only", tier), ("Train-static", "global")):
                    winner = max(candidates, key=totals[key].get)
                    signature = (f["split"], f["group"], i, lam, method)
                    require(winner == frozen[signature], str(signature))
                    selected[signature] = winner
                    folds_stats[f["split"] + "/" + method] += 1
                if f["split"] != "family":
                    continue
                full = [j for j in all_instances if j.endswith("-" + tier)]
                direct = totals[tier]["T+"] - totals[tier]["H"]
                fullsum = sum(rewards[j, "T+"] - rewards[j, "H"] for j in full)
                held_delta = rewards[i, "T+"] - rewards[i, "H"]
                require(direct == fullsum - held_delta, "leave-one-out sum")
                if lam == Fraction(1, 25):
                    winner = selected["family", f["group"], i, lam, "Load-only"]
                    t_only = obs[i, "T+"]["semantic_correct"] and not obs[i, "H"]["semantic_correct"]
                    tagged[tier].append([i, winner, t_only])
                    if t_only and winner != "H":
                        scale = 1000 * lam.denominator
                        residual.append({"instance": i, "selected": winner,
                                         "heldout_rewards": {a: rewards[i, a] / scale for a in candidates},
                                         "training_means": {a: totals[tier][a] / (scale * len(subsets[tier])) for a in candidates},
                                         "heldout_tokens": {a: obs[i, a]["e2e_tokens"] for a in candidates}})
    decomposition = {}
    for split in ("family", "domain"):
        rows = [(i, lam, group) for (sp, group, i, lam, m) in selected if sp == split and m == "Load-only"]
        decomposition[split] = {}
        for lam in penalties:
            scale = 1000 * lam.denominator
            data = payouts[lam]
            sums = Counter()
            for i, weight, group in rows:
                if weight != lam:
                    continue
                selector = frozen[split, group, i, lam, "CSOP"]
                load = selected[split, group, i, lam, "Load-only"]
                sums["csop_minus_tplus"] += data[i, selector] - data[i, "T+"]
                sums["tplus_minus_load"] += data[i, "T+"] - data[i, load]
                sums["csop_minus_load"] += data[i, selector] - data[i, load]
                sums["n"] += 1
            require(sums["n"] == len(all_instances) and
                    sums["csop_minus_tplus"] + sums["tplus_minus_load"] == sums["csop_minus_load"],
                    "reference identity")
            decomposition[split][str(float(lam))] = {k: v / (sums["n"] * scale) for k, v in sums.items() if k != "n"}
    return {"decisions_equal": dict(folds_stats), "identity_cases": sum(n for m,n in folds_stats.items() if m=="family/Load-only"),
            "load_only_004_by_tier": {k: {"h_heldout_instances": sorted(i for i, a, _ in g if a == "H"),
                                         "t_only_instances": sorted(i for i, _, win in g if win)}
                                     for k, g in sorted(tagged.items())}, "residual": residual,
            "reference_decomposition": decomposition}


def compare_exports(totals, report, obs):
    coverage = [r for r in csv_rows(OUT / "coverage_instances.csv") if r["representation"] == "T"]
    require(len(coverage) == len(totals) and {r["instance"] for r in coverage} == set(totals),
            "coverage inventory")
    for r in coverage:
        for name, value in totals[r["instance"]].items():
            require(int(r[name]) == value, "coverage mismatch")
    strict = next(r for r in csv_rows(OUT / "strict_statistics.csv")
                  if (r["cohort"], r["load"], r["endpoint"]) == ("Flash all", "36K", "strict"))
    fields = {"h": "h_success", "t": "t_success", "gain": "h_only", "loss": "t_only",
              "difference_pp": "difference_pp", "low_pp": "lo_pp", "high_pp": "hi_pp"}
    for key, target in fields.items():
        require(report["strict_flash_36k"][key] == float(strict[target]), "strict " + key)

    specs = {r["base"]: r for r in lines("private/formal/task_spec.jsonl")}
    behavior = csv_rows(OUT / "behavior_instances.csv")
    require(len(behavior) == 120, "incomplete behavior inventory")
    for r in behavior:
        i, arm = r["instance"], r["arm"]
        require(i.endswith("-36K"), i)
        actual = obs[i, arm]
        snap = json.loads((ROOT / "state/formal_snapshots" / (i + ".json")).read_text())
        cert = original_certificate(actual["trace"], snap, specs[r["base"]])
        expected = {"semantic": actual["semantic_correct"], "strict": actual["strict_correct"],
                    "certified_sufficient": cert["sufficient_read"],
                    "certified_protected_rows": cert["protected_rows_supported"],
                    "protected_total": cert["protected_rows_total"]}
        require(all(int(r[k]) == v for k, v in expected.items()), "trace certificate " + i)
    disc = [json.loads(s) for s in (OUT / "behavior_discordant_traces.jsonl").read_text().splitlines()]
    require({r["base"] for r in disc} ==
            {r["instance"].split("-")[0] for r in report["semantic_discordances"]},
            "discordant case list")

    frozen = {(r["split"], r["fold"], r["instance"], Fraction(r["penalty"]), r["method"]): r["action"]
              for r in csv_rows(M1 / "decisions.csv")}
    action_rows = csv_rows(OUT / "policy_heldout_actions.csv")
    for r in action_rows:
        key = (r["split"], r["heldout_group"], r["instance"], Fraction(r["lambda_"]))
        observed = {"Load-only": r["Load_action"], "Train-static": r["Static_action"], "CSOP": r["CSOP_action"]}
        require(all(frozen[key + (method,)] == action for method, action in observed.items()), "held-out choices")
    full = [r for r in csv_rows(OUT / "policy_decomposition.csv") if r["stratum"] == "all"]
    for r in full:
        route = report["control_check"]["reference_decomposition"][r["split"]][str(float(r["lambda_"]))]
        for k in ("CSOP_minus_Load", "CSOP_minus_Tplus", "Tplus_minus_Load"):
            require(abs(float(r[k]) - route[k.lower()]) < 1e-12, k)

    folds = {(r["split"], r["group"]): set(r["train_ids"].split()) for r in csv_rows(M1 / "folds.csv")}
    rows = csv_rows(OUT / "policy_fold_candidates.csv")
    for r in rows:
        ids = folds[r["split"], r["heldout_group"]]
        if r["scope"] != "ALL":
            ids = {i for i in ids if i.endswith("-" + r["scope"])}
        a = r["arm"]
        successes = sum(obs[i, a]["semantic_correct"] for i in ids)
        tokens = sum(obs[i, a]["e2e_tokens"] for i in ids)
        score = (successes - Fraction(r["lambda_"]) * tokens / 1000) / len(ids)
        require(len(ids) == int(r["train_n"]) and int(r["train_sum_tokens"]) == tokens and
                successes == int(r["train_successes"]) and score == Fraction(r["exact_train_utility"]),
                "fold candidate against training records")
    require(len(action_rows) == 2520 and len(full) == 14 and len(rows) == 5292, "policy inventory")
    return {"preview_instance_comparisons": len(coverage), "behavior_certificate_replays": len(behavior),
            "strict_statistic_fields": len(fields), "policy_decision_triples": len(action_rows),
            "all_instance_policy_decompositions": len(full), "exact_fold_candidate_utility_rows": len(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    obs = {(r["instance"], r["arm"]): r for r in lines("results/packet_1/stages/1A.jsonl")}
    totals, zero = instance_inventory(obs)
    strict, groups, discordant = strict_36k(obs)
    report = {"truncation_36k_zero": zero, "strict_flash_36k": strict, "semantic_groups": groups,
              "semantic_discordances": discordant, "control_check": control_reconstruction(obs)}
    if args.compare:
        report["artifact_comparison"] = compare_exports(totals, report, obs)
    with (OUT / "independent_results.json").open("w") as out:
        json.dump(report, out, indent=2, sort_keys=True)
        out.write("\n")
    print(json.dumps({k: report[k] for k in ("truncation_36k_zero","strict_flash_36k","semantic_groups")}))


if __name__ == "__main__":
    main()
