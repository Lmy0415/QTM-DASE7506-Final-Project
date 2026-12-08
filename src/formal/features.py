"""Descriptive strata computed offline once from frozen snapshots and reference annotations."""
from collections import Counter,defaultdict
from statistics import median
import json
from qtm.common import ROOT, encode, sha, load, save
from qtm.runner import lines
from qtm_v2.feedback import head_tail,initial
from .runtime import snapshot


def main():
    specs={s["base"]:s for s in lines(ROOT/"private/formal/task_spec.jsonl")}
    oracle={o["instance"]:o for o in lines(ROOT/"private/formal/oracles.jsonl")}
    out=[]
    for m in lines(ROOT/"results/packet_1/task_manifest.jsonl"):
        snap=snapshot(m);spec=specs[m["base"]];refs=oracle[m["instance"]]
        labels=spec["protected_hashes"];ids={h for hs in labels.values() for h in hs}
        projected=head_tail(snap);trunc=projected[0].splitlines()
        kept_t={sha(v) for v in trunc if v.startswith("{") and sha(v) in ids}
        kept_h={sha(encode(row)) for line in initial(snap,"H").splitlines() for row in json.loads(line)["samples"] if sha(encode(row)) in ids}
        table_info={};pos=[]
        for h in snap:
            required=set(labels[h["table"]])
            slots=[(i+.5)/h["row_count"] for i,r in enumerate(h["rows"]) if sha(encode(r)) in required]
            pos+=slots
            key=spec["fk"] if h["table"]==spec["names"][0] else spec["group"] if spec["group"] in h["schema"] else spec["pk"]
            counts=Counter(r[key] for r in h["rows"])
            table_info[h["table"]]=dict(key=key,key_distinct=len(counts),rows=h["row_count"],unique=len(counts)==len(h["rows"]),
                                        max_fanout=max(counts.values()))
        facts=[r for r in snap[0]["rows"] if sha(encode(r)) in labels[snap[0]["table"]]]
        out.append(dict(instance=m["instance"],target_fact_fanout=len(facts),fanout_bin="2–3" if len(facts)<=3 else "4–7",
                        evidence_median_position=median(pos),position_bin=("early","middle","late")[min(2,int(3*median(pos)))],
                        t_protected_coverage=len(kept_t)/len(ids),h_protected_coverage=len(kept_h)/len(ids),
                        protected_records=len(ids),individual_essential_count=sum(refs["table_removal"]["individual_deletion_changes"].values()),
                        reference_calls=len(refs["reference"]["H"]["calls"]),reference_rounds=refs["reference"]["H"]["rounds"],
                        t_hash=sha(projected[0]),h_hash=sha(initial(snap,"H")),truncation=projected[1],table_keys=table_info))
    save(ROOT/"results/formal_build/instance_features.jsonl","".join(encode(r)+"\n" for r in out))


if __name__=="__main__":main()
