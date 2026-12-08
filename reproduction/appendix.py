"""Generate or check the paper's descriptive appendix against the public frozen records."""
import argparse
import csv
import io
import json
from math import isclose
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from qtm.common import encode, sha
from qtm.store import schemas
from qtm.tokens import tokens
from qtm_v2.feedback import INSTRUCTION, head_tail, initial
from qtm_v2.scoring import score
from reproduction.extension.interface import metadata, tool_schema

MATCHES = [("36K", "T+", "B", "B3"), ("2K", "T+", "A1", "A3"), ("36K", "R+", "A2", "R+")]
CAPABILITIES = ["Calculator", "+ Schema and pagination", "+ Filter, project and sort", "+ Aggregation"]
ARMS = ["R0", "T0", "S0", "R+", "T+", "S+", "H"]
ENDPOINTS = ["semantic_correct", "strict_correct"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def csv_rows(name):
    with (ROOT / name).open() as f:
        return list(csv.DictReader(f))


def projected(archive, name):
    with archive.open(name) as f:
        return [json.loads(line) for line in f]


def indexed(rows, fields):
    result = {tuple(r[k] for k in fields): r for r in rows}
    require(len(rows) == len(result), f"Nonunique key {fields}")
    return result


def as_csv(rows):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def tabrows(rows):
    return "".join(" & ".join(map(str, r)) + r" \\" + "\n" for r in rows)


def accuracy(records, endpoint):
    return sum(r[endpoint] == "True" for r in records)


def diagnostic(z, new, main, follow, ids):
    target = {t["instance"]: t for t in json.loads((ROOT / "reproduction/extension/task_manifest.json").read_text())}
    gold = {g["instance"]: g["value"] for g in projected(z, "labels/oracles.jsonl")}
    history = indexed(projected(z, "results/packet_1/stages/1A.jsonl"), ("instance", "arm"))
    tasks = indexed(projected(z, "results/packet_1/public_tasks.jsonl"), ("instance",))
    paired = []
    for tier, arm, stage, variant in MATCHES:
        fresh = {r["tag"]: r["result"] for r in projected(new, stage + ".jsonl")}
        rows = [r for r in follow if r["stage"] == stage and r["arm"] == variant]
        require(len(rows) == len(ids) == 30 and {r["base"] for r in rows} == ids, "Follow-up cohort")
        require(schemas(arm) == tool_schema("A3"), "Function schemas differ")
        for r in sorted(rows, key=lambda k: k["base"]):
            task = r["instance"]
            old = history[task, arm]
            new_record = fresh[f"e1/{stage}/{task}/{variant}"]
            public = tasks[(task,)]
            require(task == r["base"] + "-" + tier and old["family"] == r["family"], task)
            require(all(public[k] == target[task][k] for k in public), "Task manifest mismatch")
            snap = json.loads(z.read("snapshots/" + task + ".json"))
            require(sha(encode(snap)) == public["snapshot_hash"] == old["snapshot_hash"], task)
            view = initial(snap, arm)
            require(sha(view) == old["initial_hash"] == new_record["initial_hash"] == r["initial_hash"], task)
            messages = [dict(role="system", content=INSTRUCTION), dict(role="user", content=view+"\nQuestion: "+public["question"])]
            require(sha(encode(messages)) == old["trace"][0]["body_message_hash"], "First message mismatch")
            entry = dict(load=tier, arm=arm, followup_arm=variant, instance=task)
            for prefix, record, scores in [("old",old,main[("1A",task,arm)]),("new",new_record,r)]:
                parsed = score(record["final"], gold[task], record["terminal"])
                for key in ENDPOINTS:
                    require(str(parsed[key]) == scores[key], "Score mismatch")
                    entry[prefix+"_"+key] = int(parsed[key])
            paired.append(entry)
    comparisons = []
    for tier, arm, _, variant in MATCHES:
        subset = [r for r in paired if (r["load"],r["arm"]) == (tier,arm)]
        for endpoint in ENDPOINTS:
            pairs = [(r["old_"+endpoint],r["new_"+endpoint]) for r in subset]
            comparisons.append(dict(load=tier,arm=arm,followup=variant,endpoint=endpoint,n=len(pairs),
                                    old=sum(a for a,b in pairs),new=sum(b for a,b in pairs),
                                    gains=pairs.count((0,1)),losses=pairs.count((1,0)),agreement=sum(a==b for a,b in pairs)))
    groups = []
    for member, label in [(True,"Diagnostic"),(False,"Remaining")]:
        for arm in ["H","T+"]:
            rows = [r for r in main.values() if r["stage"]=="1A" and r["load"]=="36K" and r["arm"]==arm and (r["base"] in ids)==member]
            require(len(rows)==len({r["family"] for r in rows})==30, "Subgroup denominator")
            groups.append(dict(subset=label,arm=arm,n=len(rows),semantic=accuracy(rows,ENDPOINTS[0]),strict=accuracy(rows,ENDPOINTS[1])))
    return paired,comparisons,groups


def example(z,new, ids):
    key=min(ids)+"-36K"
    snap=json.loads(z.read("snapshots/"+key+".json"))
    task=next(r for r in projected(z,"results/packet_1/public_tasks.jsonl") if r["instance"]==key)
    parts=[r"\noindent\textbf{"+key+r".} "+task["question"].replace("_",r"\_")+"\n"]
    for arm,stage in [("T+","1A"),("H","1A"),("H-Opaque","1C"),("Meta","B")]:
        if arm=="Meta":
            view=metadata(snap); count=0
            rec=next(r["result"] for r in projected(new,"B.jsonl") if r["tag"]==f"e1/B/{key}/B0")
        else:
            view=initial(snap,arm)
            rec=next(r for r in projected(z,"results/packet_1/stages/"+stage+".jsonl") if r["instance"]==key and r["arm"]==arm)
            count=sum(head_tail(snap)[1]["retained"]) if arm=="T+" else sum(len(json.loads(l).get("samples",[])) for l in view.splitlines())
        require(sha(view)==rec["initial_hash"], "Example mismatch "+arm)
        parts.append(r"\smallskip\noindent\textbf{"+arm+"}: "+str(tokens(view))+" proxy tokens, "+str(count)+" visible rows.\n"+r"\begin{verbatim}")
        lines=view.splitlines()
        if arm=="H":
            marker=view.index('"samples"')
            excerpts=[view[:min(marker,85)],view[marker:marker+85]]
        elif arm=="T+":
            excerpts=[lines[0][:85],lines[1][:85],lines[-1][:85]]
        else:
            excerpts=[l[:85] for l in lines[:2]]
        for line in excerpts:
            if line not in lines and "," in line:
                line = line.rsplit(",", 1)[0] + ","
            require(line in view,"Invalid excerpt")
            parts.append(line+(" ..." if line not in lines else ""))
        if arm=="T+":parts.insert(-1,"... intermediate rows omitted ...")
        parts.append(r"\end{verbatim}")
    return "\n".join(parts)+"\n"


def generate():
    main=indexed(csv_rows("results/outcomes.csv"), ("stage","instance","arm"))
    follow=csv_rows("results/extension/outcomes.csv")
    require(len(main)==2160 and len(indexed(follow,("stage","instance","arm")))==360,"Population mismatch")
    with ZipFile(ROOT/"evidence/frozen.zip") as z, ZipFile(ROOT/"evidence/extension.zip") as new:
        ids=set(json.loads(z.read("results/packet_1/diagnostic_ids.json")))
        pairs,comparisons,groups=diagnostic(z,new,main,follow,ids)
        view=example(z,new,ids)
    cells=csv_rows("results/extension/cells.csv")
    contrasts=csv_rows("results/extension/contrasts.csv")
    require(len(cells)==12 and len(contrasts)==24,"Follow-up inventory")
    files={"paper/generated/example.tex":view, "results/consistency/pairs.csv":as_csv(pairs),
           "results/consistency/controls.csv":as_csv(comparisons), "results/consistency/subgroups.csv":as_csv(groups)}
    tables={}
    a1=sorted((r for r in cells if r["stage"]=="A1"),key=lambda r:r["arm"])
    require([r["arm"] for r in a1]==["A0","A1","A2","A3"],"Capability order")
    tables["capability"]=[(label,r["semantic"]+"/"+r["n"],r["strict"]+"/"+r["n"],f"{float(r['mean_e2e_tokens']):,.0f}") for label,r in zip(CAPABILITIES,a1)]
    capability_md = "| Cumulative capabilities | Semantic | Strict | Mean E2E tokens |\n|---|---:|---:|---:|\n" + "".join("| " + " | ".join(row) + " |\n" for row in tables["capability"])
    files["paper/generated/capability.md"] = capability_md
    tables["controls"]=[(r["load"],r["arm"],r["followup"],r["endpoint"].split("_")[0].title(),r["n"],r["old"],r["new"],r["gains"],r["losses"],r["agreement"]) for r in comparisons]
    tables["subgroups"]=[tuple(r.values()) for r in groups]
    tables["cells"]=[(r["stage"],r["arm"],r["n"],r["semantic"],r["strict"],f"{float(r['mean_e2e_tokens']):,.2f}",f"{float(r['mean_requests']):.2f}",f"{float(r['mean_tool_calls']):.2f}") for r in cells]
    for endpoint in ENDPOINTS:
        rows=[]
        for r in (c for c in contrasts if c["endpoint"]==endpoint):
            a,b=r["contrast"].split(" minus ")
            effect=f"${float(r['difference_pp']):+.2f}\\;[{float(r['ci_low']):+.2f},{float(r['ci_high']):+.2f}]$"
            ratio=f"${float(r['tokens_ratio']):.3f}\\;[{float(r['ratio_low']):.3f},{float(r['ratio_high']):.3f}]$"
            def probability(key):
                if not r[key]:return "---"
                num=float(r[key])
                if 0<num<0.001:
                    coeff,exp=f"{num:.2e}".split("e")
                    return "$"+coeff+r"\times10^{"+str(int(exp))+"}$"
                return f"{num:.4g}"
            rows.append((a+" / "+b,r["n"],r["first_correct"]+"/"+r["second_correct"],r["gain"],r["loss"],effect,ratio,probability("p"),probability("holm_p")))
        tables[endpoint]=rows
    tables["static"]=[]
    summary=csv_rows("analysis/csop/summary.csv")
    for arm in ARMS:
        r,=[s for s in summary if s["split"]=="family" and s["method"]=="Always "+arm and float(s["penalty"])==0.02]
        rows=[s for s in main.values() if s["arm"]==arm and s["stage"]=="1A"]
        mean=sum(int(s["e2e_tokens"]) for s in rows)/len(rows)
        require(len(rows)==int(r["n"])==180 and accuracy(rows,ENDPOINTS[0])==int(r["correct"]) and accuracy(rows,ENDPOINTS[1])==int(r["strict"]) and isclose(mean,float(r["mean_tokens"])),"Static summary "+arm)
        tables["static"].append((arm,r["n"],r["correct"],r["strict"],f"{mean:,.2f}",f"{float(r['mean_utility']):.4f}"))
    files.update({"paper/generated/"+name+".tex":tabrows(rows) + "\\bottomrule\n" for name,rows in tables.items()})
    return files


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--generate",action="store_true",help="Write generated sources and tables without comparing them to the release.")
    args=parser.parse_args()
    files=generate()
    for name,data in files.items():
        if not args.generate:
            if name.endswith("/capability.md"):
                require(data in (ROOT/"README.md").read_text(), "README capability table differs")
            require((ROOT/name).read_bytes()==data.encode(),"Published file differs: "+name)
        path=args.output/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data.encode())
    receipt=dict(status="PASS",model_calls=0,matched_pairs=90,paired_summaries=6,subgroup_rows=4,static_interfaces=7,extension_cells=12,paired_contrasts=24)
    (args.output/"appendix-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    print(json.dumps(receipt))

if __name__=="__main__":
    main()
