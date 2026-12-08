"""Offline verification of the numerical course release. No fitting or generation."""
import csv
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from formal.statistics import analyses, draws, interval
from qtm_v2.scoring import parse


def read(path):
    with (ROOT / path).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def check(condition, label):
    if not condition:
        raise ValueError(label)


def close(left, right, label):
    check(math.isclose(float(left), float(right), rel_tol=1e-11, abs_tol=1e-11), label)


def flag(value):
    check(value in ("True", "False"), "Invalid Boolean outcome")
    return value == "True"


def verification_inputs():
    for line in (ROOT / "reproduction/science.sha256").read_text().splitlines():
        digest, path = line.split("  ", 1)
        check(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest, path)
    rows = read("results/outcomes.csv")
    for row in rows:
        for field in ("strict_correct", "semantic_correct", "noagg_feasible"):
            row[field] = flag(row[field])
        for field in ("e2e_tokens", "executor_tokens", "summary_tokens"):
            row[field] = int(row[field])
        check(row["executor_tokens"] + row["summary_tokens"] == row["e2e_tokens"], "Token accounting")
    keys = {(r["stage"], r["instance"], r["arm"]) for r in rows}
    check(len(rows) == len(keys) == 2160, "Trajectory cardinality")
    check(Counter(r["stage"] for r in rows) == {"1A":1260,"1B":180,"1C":180,"1D":90,"2A":450}, "Stage counts")
    summaries = read("results/summary_commitments.csv")
    check(Counter(r["binding"] for r in summaries) == {"early":90, "late":180}, "Summary schedules")
    check(len({(r["instance"], r["binding"]) for r in summaries}) == 270, "Summary uniqueness")
    check(parse('Here is the result. {"answer":5}') == (None, 5, "prose_wrapped_json"), "Decoder")
    check(parse('{"answer":5}') == (5, 5, "strict_json"), "Strict decoder")
    return rows


def formal_results(rows):
    diag = set(json.loads((ROOT / "results/matched_base_ids.json").read_text()))
    check(len(diag) == 30, "Diagnostic families")
    grouped = defaultdict(list)
    for r in rows:
        grouped[r["stage"], r["load"], r["arm"]].append(r)
    total_cells = total_contrasts = 0
    for model in ("flash", "pro"):
        published = read(f"results/{model}/summary.csv")
        for r in published:
            group = grouped[r["stage"], r["load"], r["arm"]]
            close(len(group), r["n"], "Cell size")
            for endpoint in ("strict", "semantic"):
                close(sum(v[endpoint + "_correct"] for v in group), r[endpoint], "Cell success count")
            close(fmean(v["e2e_tokens"] for v in group), r["mean_e2e_tokens"], "Cell E2E tokens")
        total_cells += len(published)
        is_pro = model == "pro"
        subset = rows if is_pro else [r for r in rows if r["stage"] != "2A"]
        computed = {(r["contrast"], r["load"]):r for r in analyses(subset, diag, pro=is_pro)}
        published = read(f"results/{model}/contrasts.csv")
        check(set(computed) == {(r["contrast"], r["load"]) for r in published}, "Contrast coverage")
        for reference in published:
            actual = computed[reference["contrast"], reference["load"]]
            for field, value in actual.items():
                if field in ("contrast", "load"):
                    continue
                if value is None:
                    check(reference[field] == "", field)
                else:
                    close(value, reference[field], field)
        total_contrasts += len(published)
    return total_cells, total_contrasts


def policy_results(rows):
    params = json.loads((ROOT / "analysis/csop/spec.json").read_text())
    candidates = sorted(params["candidates"])
    observed = {(r["instance"],r["arm"]):r for r in rows if r["stage"] == "1A"}
    folds = {}
    instances = {i for i, _ in observed}
    for f in read("analysis/csop/folds.csv"):
        train, test = set(f["train_ids"].split()), set(f["test_ids"].split())
        check(not train & test and train | test == instances, "Fold partition")
        attribute = "domain" if f["split"] == "domain" else "family"
        check(test == {i for i in instances if observed[i, "H"][attribute] == f["group"]}, "Held-out unit")
        folds[f["split"], f["group"]] = (train, test)
    check(len(folds) == 63, "Fold count")
    predictions = {(r["split"],r["fold"],r["instance"],r["action"]):(float(r["p"]),float(r["c_thousands"]))
                   for r in read("analysis/csop/predictions.csv")}
    check(len(predictions) == 1080, "Prediction count")
    controls = {}
    decisions = {}
    for r in read("analysis/csop/decisions.csv"):
        split, fold, i, method = (r[k] for k in ("split","fold","instance","method"))
        lam = float(r["penalty"])
        train, test = folds[split,fold]
        check(i in test, "Held-out decision")
        if method == "CSOP":
            scores = {}
            for action in candidates:
                p, cost = predictions[split,fold,i,action]
                scores[action] = p - lam * max(0, cost)
            action = max(candidates, key=scores.get)
        else:
            load = observed[i,"H"]["load"] if method == "Load-only" else None
            key = split,fold,lam,load
            if key not in controls:
                eligible = sorted(j for j in train if load is None or observed[j,"H"]["load"] == load)
                scores = {}
                for a in candidates:
                    values = [observed[j,a] for j in eligible]
                    scores[a] = fmean(v["semantic_correct"] - lam*v["e2e_tokens"]/1000 for v in values)
                controls[key] = max(candidates, key=scores.get)
            action = controls[key]
        check(action == r["action"], "Frozen routing")
        decisions[split,lam,method,i] = action
    check(len(decisions) == 7560, "Routing decision count")
    groups = defaultdict(list)
    selected = read("analysis/csop/selected_outcomes.csv")
    for r in selected:
        split, method, i, a = (r[k] for k in ("split","method","instance","action"))
        lam = float(r["penalty"])
        if method == "Oracle":
            scores = {act:observed[i,act]["semantic_correct"] - lam*observed[i,act]["e2e_tokens"]/1000 for act in candidates}
            expected = max(candidates, key=scores.get)
        elif method.startswith("Always "):
            expected = method.removeprefix("Always ")
        else:
            expected = decisions[split,lam,method,i]
        check(a == expected, "Selected action")
        v = observed[i,a]
        for endpoint in ("strict_correct","semantic_correct"):
            check(flag(r[endpoint]) == v[endpoint], endpoint)
        close(r["e2e_tokens"],v["e2e_tokens"], "Policy token cost")
        numbers = [v["semantic_correct"]-lam*v["e2e_tokens"]/1000, v["strict_correct"]-lam*v["e2e_tokens"]/1000]
        for name,val in zip(("utility","strict_utility"),numbers):
            close(r[name],val, name)
        groups[split,lam,method].append((v, *numbers))
    check(len(selected) == 27720, "Policy selected outcomes")
    for r in read("analysis/csop/summary.csv"):
        group = groups[r["split"],float(r["penalty"]),r["method"]]
        check(len(group) == int(r["n"]) == 180, "Policy aggregate size")
        close(r["mean_utility"],fmean(u for _,u,_ in group), "Policy mean utility")
        close(r["mean_tokens"],fmean(v["e2e_tokens"] for v,_,_ in group), "Policy mean tokens")
        close(r["correct"],sum(v["semantic_correct"] for v,_,_ in group),"Policy success count")
    intervals = read("analysis/csop/utility_intervals.csv")
    for r in intervals:
        split, lam, metric = r["split"],float(r["penalty"]),r["metric"]
        arm_means = []
        for method in ("CSOP", r["control"]):
            base = defaultdict(list)
            for v, u, strict_u in groups[split,lam,method]:
                base[v["base"],v["domain"],v["type"]].append(u if metric == "utility" else strict_u)
            ordered = sorted(base)
            arm_means.append(np.array([fmean(base[k]) for k in ordered]))
        delta = arm_means[0] - arm_means[1]
        ix = draws(tuple((d,t) for _,d,t in ordered))
        lo,hi = interval(delta[ix].mean(axis=1))
        for actual,field in ((lo,"low"),(hi,"high"),(delta.mean(),"delta")):
            close(actual,r[field],field)
    return len(decisions), len(intervals)


def diagnostics(rows):
    lookup = {(r["stage"],r["instance"],r["arm"]):r for r in rows}
    zero = read("analysis/d1/coverage_36k_zero_preview.csv")
    check(len(zero) == len({r["base"] for r in zero}) == 41, "Zero-coverage subset")
    for r in zero:
        check(int(r["protected_covered"]) == 0, "Weak coverage")
        for arm, field in (("T+","semantic_on"),("T0","semantic_off")):
            check(int(r[field]) == lookup["1A",r["instance"],arm]["semantic_correct"], "Matched coverage outcome")
    pairs = defaultdict(list)
    for r in read("analysis/d1/strict_pairs.csv"):
        pairs[r["cohort"],r["load"]].append(r)
        stage = "2A" if r["cohort"] == "Pro matched" else "1A"
        instance = r["base"]+"-"+r["load"]
        for arm, prefix in (("H","h"),("T+","t")):
            for endpoint in ("strict","semantic"):
                check(int(r[prefix+"_"+endpoint]) == lookup[stage,instance,arm][endpoint+"_correct"],"Paired outcome")
    for ref in read("analysis/d1/strict_statistics.csv"):
        group = sorted(pairs[ref["cohort"],ref["load"]], key=lambda x:x["base"])
        ix = draws(tuple((r["domain"],r["dependency_type"]) for r in group))
        delta = np.array([int(r["h_"+ref["endpoint"]])-int(r["t_"+ref["endpoint"]]) for r in group])*100
        lo,hi = interval(delta[ix].mean(axis=1))
        for actual, field in ((lo,"lo_pp"),(hi,"hi_pp"),(delta.mean(),"difference_pp")):
            close(actual,ref[field],field)
    return len(zero),sum(int(r["semantic_on"]) for r in zero),sum(int(r["semantic_off"]) for r in zero)


if __name__ == "__main__":
    data = verification_inputs()
    cells, contrasts = formal_results(data)
    actions, intervals = policy_results(data)
    subset, on, off = diagnostics(data)
    print(f"PASS: {len(data)} trajectories, 270 summary commitments, {cells} study cells, {contrasts} contrast rows.")
    print(f"PASS: {actions} frozen routing decisions, {intervals} policy interval rows and 18 D1 paired intervals.")
    print(f"36K T zero-coverage subset: {subset} tasks; T+ {on}/{subset}, T0 {off}/{subset}.")
