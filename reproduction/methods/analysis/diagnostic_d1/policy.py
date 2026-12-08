"""Training-only reconstruction of the two frozen empirical-utility controls.

Run with python -B analysis/diagnostic_d1/policy.py. All comparisons of training
utility and all leave-one-out identities use rational arithmetic. No fitted
estimator is loaded or constructed.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
import csv
from fractions import Fraction as F
from itertools import combinations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "analysis/packet_3/m1"
OUTPUT = ROOT / "reports/diagnostic_d1"
LOADS = ("2K", "12K", "36K")
METHODS = ("Load-only", "Train-static")
REFERENCE = "T+"


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def read_jsonl(path):
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def write_csv(name, rows):
    assert rows, name
    with (OUTPUT / ("policy_" + name + ".csv")).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: float(v) if isinstance(v, F) else v for k, v in row.items()})


@dataclass(frozen=True)
class Totals:
    n: int
    hits: int
    tokens: int

    def utility(self, lam):
        return F(self.hits, self.n) - lam * F(self.tokens, 1000 * self.n)


def totals(ids, outcomes, arms):
    return {a: Totals(len(ids), sum(outcomes[i, a][0] for i in ids),
                      sum(outcomes[i, a][1] for i in ids)) for a in arms}


def score_one(pair, lam):
    hit, tokens = pair
    return hit - lam * F(tokens, 1000)


def gap_fields(scores, a):
    return {"gap_vs_" + other.replace("+", "plus"): scores[a] - v for other, v in scores.items()}


def ranking(scores):
    return sorted(scores, key=lambda arm: (-scores[arm], arm))


def empirical_quantile(values, p):
    index = (len(values) - 1) * F(p)
    lower = int(index)
    return values[lower] + (index - lower) * (values[min(lower + 1, len(values)-1)] - values[lower])


def freeze_choices(meta, outcomes, folds, arms, penalties):
    # The caller only supplies the training subset of outcomes to the utility
    # comparison in each fold. The test manifest is used solely for its IDs and load.
    candidates = []
    choices = {}
    occurrences = Counter()
    for fold in folds:
        split, group = fold["split"], fold["group"]
        train_ids, test_ids = fold["train_ids"].split(), fold["test_ids"].split()
        assert len(train_ids) == len(set(train_ids)) and len(test_ids) == len(set(test_ids))
        train, test = set(train_ids), set(test_ids)
        assert train.isdisjoint(test) and train | test == set(meta)
        assert {meta[i][split] for i in test} == {group}
        assert group not in {meta[i][split] for i in train}
        assert {meta[i]["family"] for i in test}.isdisjoint(meta[i]["family"] for i in train)
        occurrences.update((split, i) for i in test_ids)
        training = {(i, a): outcomes[i, a] for i in train_ids for a in arms}
        for scope in (*LOADS, "ALL"):
            method = "Train-static" if scope == "ALL" else "Load-only"
            ids = [i for i in train_ids if scope == "ALL" or meta[i]["load"] == scope]
            held = [i for i in test_ids if scope == "ALL" or meta[i]["load"] == scope]
            totals_by_arm = totals(ids, training, arms)
            for lam in penalties:
                scores = {a: t.utility(lam) for a, t in totals_by_arm.items()}
                ordered = ranking(scores)
                for i in held:
                    key = (split, group, i, lam, method)
                    assert key not in choices
                    choices[key] = ordered[0]
                for rank, a in enumerate(ordered, 1):
                    t = totals_by_arm[a]
                    candidates.append(dict(split=split, heldout_group=group, scope=scope, method=method,
                        lambda_=lam, arm=a, train_n=t.n, train_successes=t.hits,
                        train_success_rate=F(t.hits, t.n), train_sum_tokens=t.tokens,
                        train_mean_tokens=F(t.tokens,t.n), train_utility=scores[a],
                        exact_train_utility=str(scores[a]), candidate_rank=rank,
                        **gap_fields(scores,a), top_minus_runner=scores[ordered[0]]-scores[ordered[1]],
                        reconstructed_action=ordered[0], held=tuple(held)))
    assert occurrences == Counter({(s,i):1 for s in ("family","domain") for i in meta})
    return candidates, choices


def lookup_after_selection(candidates, choices, frozen, meta, outcomes, arms, penalties):
    # Outcome joins, diagnostics with full-sample comparators and equality checks
    # against saved choices begin after every training-only choice has been made.
    original_controls = {k:v for k,v in frozen.items() if k[-1] in METHODS}
    assert choices == original_controls, "Control reconstruction differs from frozen decisions"
    full = {ld:totals([i for i in meta if ld=="ALL" or meta[i]["load"]==ld],outcomes,arms)
            for ld in (*LOADS,"ALL")}
    indices = {}
    dist = defaultdict(list)
    counts = defaultdict(list)
    enriched = []
    for row in candidates:
        split,g,scope,method,lam,a = (row[k] for k in ("split","heldout_group","scope","method","lambda_","arm"))
        held = row.pop("held")
        expected = {frozen[split,g,i,lam,method] for i in held}
        assert expected == {row["reconstructed_action"]}
        ht = totals(held, outcomes, [a])[a]
        full_scores = {arm:t.utility(lam) for arm,t in full[scope].items()}
        full_winner = ranking(full_scores)[0]
        enriched.append(row | dict(original_action=next(iter(expected)), full_sample_winner=full_winner,
            heldout_base_ids=" ".join(sorted({meta[i]["base"] for i in held})),
            heldout_instances=" ".join(held), heldout_n=ht.n,heldout_successes=ht.hits,
            heldout_sum_tokens=ht.tokens,heldout_mean_tokens=F(ht.tokens,ht.n),
            heldout_mean_utility=ht.utility(lam)))
        indices[split,g,scope,lam,a] = row
        key=(split,scope,method,lam)
        if row["candidate_rank"]==1:
            old=penalties.index(lam)
            old_action = choices[split,g,held[0],penalties[old-1],method] if old else ""
            counts[key].append((a,full_winner,old_action,len(held)))
            dist[(*key,"top_minus_runner")].append(row["top_minus_runner"])
        for one,two in combinations(arms,2):
            if a==one:
                dist[(*key,f"{one} minus {two}")].append(row["gap_vs_"+two.replace("+","plus")])
    write_csv("fold_candidates",enriched)
    stats=[]
    for (split,scope,method,lam,label),values in dist.items():
        values.sort()
        stats.append(dict(split=split,scope=scope,method=method,lambda_=lam,gap=label,n_folds=len(values),
              n_negative=sum(v<0 for v in values),n_zero=values.count(0),n_positive=sum(v>0 for v in values),
              min=values[0],p10=empirical_quantile(values,"0.1"),q1=empirical_quantile(values,"0.25"),
              median=empirical_quantile(values,"0.5"),q3=empirical_quantile(values,"0.75"),
              p90=empirical_quantile(values,"0.9"),max=values[-1]))
    write_csv("gap_distributions",stats)
    switches=[]
    for (split,scope,method,lam),items in counts.items():
        full_choice={v[1] for v in items}
        assert len(full_choice)==1
        changed=sum(a!=ref for a,ref,old,n in items)
        switches.append(dict(split=split,scope=scope,method=method,lambda_=lam,n_folds=len(items),
            full_sample_winner=next(iter(full_choice)),folds_differ_from_full=changed,
            fold_change_rate=F(changed,len(items)),heldout_decisions=sum(n for a,ref,old,n in items),
            heldout_decisions_differ_from_full=sum(n for a,ref,old,n in items if a!=ref),
            folds_change_vs_previous_penalty=sum(a!=old for a,ref,old,n in items) if lam!=penalties[0] else "",
            **{"folds_select_"+a.replace("+","plus"):sum(i[0]==a for i in items) for a in arms}))
    write_csv("switches",switches)
    return indices,full,switches


def outcome_gap(outcomes,lam,i):
    return score_one(outcomes[i,"T+"],lam)-score_one(outcomes[i,"H"],lam)


def loo_identities(meta,outcomes,full,indices,frozen,penalties):
    rows=[]
    for i,m in meta.items():
        ld,g = m["load"],m["family"]
        n=full[ld]["T+"].n
        for lam in penalties:
            dfull=full[ld]["T+"].utility(lam)-full[ld]["H"].utility(lam)
            di=outcome_gap(outcomes,lam,i)
            identity=(n*dfull-di)/(n-1)
            hrow=indices["family",g,ld,lam,"H"]
            trow=indices["family",g,ld,lam,"T+"]
            rrow=indices["family",g,ld,lam,"R0"]
            measured=trow["train_utility"]-hrow["train_utility"]
            assert measured==identity
            choices=[frozen["family",g,i,lam,method] for method in METHODS]
            rows.append(dict(family=g,base=m["base"],instance=i,load=ld,lambda_=lam,N=n,
                Tplus_success=outcomes[i,"T+"][0],H_success=outcomes[i,"H"][0],
                R0_success=outcomes[i,"R0"][0],Tplus_tokens=outcomes[i,"T+"][1],H_tokens=outcomes[i,"H"][1],
                R0_tokens=outcomes[i,"R0"][1],d_full=dfull,exact_d_full=str(dfull),d_i=di,exact_d_i=str(di),
                identity=(n*dfull-di)/(n-1),exact_identity=str(identity),d_train=measured,exact_d_train=str(measured),
                train_utility_Tplus=trow["train_utility"],train_utility_H=hrow["train_utility"],
                train_utility_R0=rrow["train_utility"],load_only=choices[0],train_static=choices[1]))
    write_csv("leave_one_out_identities",rows)
    illustrative=[r for r in rows if r["lambda_"]==F("0.04") and
                  (r["load_only"]=="H" or (r["Tplus_success"]==1 and r["H_success"]==0))]
    write_csv("004_disagreements_and_H_choices",illustrative)
    return illustrative


def verify_saved_predictions(frozen, arms, penalties):
    """Replay arm selection using stored out-of-fold probabilities and costs only."""
    by_instance = defaultdict(dict)
    for row in read_csv(SOURCE / "predictions.csv"):
        key = row["split"], row["fold"], row["instance"]
        arm = row["action"]
        assert arm not in by_instance[key]
        by_instance[key][arm] = float(row["p"]), float(row["c_thousands"])
    decisions = {}
    for (split, group, instance), values in by_instance.items():
        assert set(values) == set(arms)
        for lam in penalties:
            scores = {a: p - float(lam) * max(0.0, c) for a, (p, c) in values.items()}
            decisions[split, group, instance, lam, "CSOP"] = ranking(scores)[0]
    assert decisions == {k: a for k, a in frozen.items() if k[-1] == "CSOP"}
    return len(decisions)


def decompose(meta,outcomes,frozen,intervals):
    # Deltas use archived policy decisions; no prediction, optimization or refit.
    series=defaultdict(list)
    heldout=[]
    for (s,g,i,lam,method),cs in frozen.items():
        if method!="CSOP": continue
        ld,m = meta[i]["load"],meta[i]
        actions = {"CSOP":cs, "Load":frozen[s,g,i,lam,"Load-only"],
                   "Static":frozen[s,g,i,lam,"Train-static"],"Tplus":REFERENCE}
        metrics = {k:score_one(outcomes[i,a],lam) for k,a in actions.items()}
        heldout.append(dict(split=s,heldout_group=g,base=m["base"],load=ld,instance=i,lambda_=lam,
            **{k+"_action":a for k,a in actions.items()},
            **{k+"_success":outcomes[i,a][0] for k,a in actions.items()},
            **{k+"_tokens":outcomes[i,a][1] for k,a in actions.items()},**{k+"_utility":metrics[k] for k in actions}))
        for strat,level in [("all","ALL"),("load",ld),("domain",m["domain"])]:
            series[s,lam,strat,level].append((actions,metrics))
    write_csv("heldout_actions",heldout)
    rows=[]
    for (s,lam,strat,level),records in series.items():
        n=len(records)
        means={k:sum(r[1][k] for r in records)/n for k in ("CSOP","Load","Static","Tplus")}
        policy=means["CSOP"]-means["Tplus"]
        baseline=means["Tplus"]-means["Load"]
        diff=means["CSOP"]-means["Load"]
        assert diff==policy+baseline
        row=dict(split=s,lambda_=lam,stratum=strat,level=level,n=n,
            CSOP_minus_Load=diff,CSOP_minus_Tplus=policy,Tplus_minus_Load=baseline,
            CSOP_minus_Static=means["CSOP"]-means["Static"], Static_minus_Tplus=means["Static"]-means["Tplus"],
            **{"mean_"+k:v for k,v in means.items()},
            **{"Load_select_"+a.replace("+","plus"):sum(pair[0]["Load"]==a for pair in records) for a in ("H","R0","T+")})
        for label,target in [("Load","Load-only"),("Tplus","Always T+"),("Static","Train-static")]:
            for bound in ("low","high"):
                row[f"CSOP_minus_{label}_frozen_ci_{bound}"]=intervals[s,lam,target][bound] if strat=="all" else ""
            if strat=="all":
                assert abs(float(means["CSOP"]-means[label])-float(intervals[s,lam,target]["delta"]))<1e-12
        rows.append(row)
    write_csv("decomposition",rows)
    return rows


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    spec=json.loads((SOURCE/"spec.json").read_text())
    arms=tuple(sorted(spec["candidates"]))
    assert set(arms)=={"T+","H","R0"} and spec["tie"]=="alphabetical first"
    penalties=[F(str(v)) for v in spec["lambdas"]]
    meta={r["instance"]:r for r in read_jsonl(ROOT/"results/packet_1/task_manifest.jsonl")}
    outcomes={}
    for r in read_jsonl(ROOT/"results/packet_1/results.jsonl"):
        if r["stage"]=="1A" and r["arm"] in arms:
            key=r["instance"],r["arm"]
            assert key not in outcomes and type(r["semantic_correct"]) is bool and type(r["e2e_tokens"]) is int
            outcomes[key]=int(r["semantic_correct"]),r["e2e_tokens"]
    assert set(outcomes)=={(i,a) for i in meta for a in arms}
    folds=read_csv(SOURCE/"folds.csv")
    candidates,choices=freeze_choices(meta,outcomes,folds,arms,penalties)
    frozen_rows=read_csv(SOURCE/"decisions.csv")
    frozen={(r["split"],r["fold"],r["instance"],F(r["penalty"]),r["method"]):r["action"] for r in frozen_rows}
    assert len(frozen)==len(frozen_rows)
    indices,full,switches=lookup_after_selection(candidates,choices,frozen,meta,outcomes,arms,penalties)
    illustrative=loo_identities(meta,outcomes,full,indices,frozen,penalties)
    intervals={(r["split"],F(r["penalty"]),r["control"]):r for r in read_csv(SOURCE/"utility_intervals.csv")
               if r["metric"]=="utility"}
    saved_model_choices = verify_saved_predictions(frozen, arms, penalties)
    components=decompose(meta,outcomes,frozen,intervals)
    print(f"Verified {len(choices):,} control decisions, {len(candidates):,} training candidate rows, "
          f"{len(meta)*len(penalties):,} exact identities and {len(components)} decomposition groups.")
    print(f"Reapplied all {saved_model_choices:,} frozen CSOP choices from stored out-of-fold predictions.")
    print("At 0.04",Counter((r["load"],r["load_only"],r["Tplus_success"],r["H_success"]) for r in illustrative))


if __name__=="__main__":
    main()
