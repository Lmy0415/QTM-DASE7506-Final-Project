"""Offline conservative evidence audit. No labels or paths enter any provider message."""
import json
from collections import defaultdict
from qtm.common import encode,sha


def satisfies(row,filters):
    for f in filters:
        k,op,v=f["col"],f["op"],f["value"];x=row[k]
        # SQLite affinity for comparisons on integer and text snapshot fields.
        if op=="in":
            if not any(str(x)==str(a) for a in v):return False
            continue
        try:v=type(x)(v)
        except (TypeError,ValueError):return False
        if not {"eq":x==v,"ne":x!=v,"lt":x<v,"lte":x<=v,"gt":x>v,"gte":x>=v}.get(op,False):return False
    return True


def audit(trace,snap,s):
    protected={t:set(hs) for t,hs in s["protected_hashes"].items()}
    tables={h["handle_id"]:h for h in snap}
    rows=[e for turn in trace for e in turn["events"]]
    covered=defaultdict(set);anyread=0;empty=0;partial_page=0
    exact_agg=False;failed=sum(e['attempted'] and not e['succeeded'] for e in rows)
    for e in rows:
        if not e["succeeded"] or e["name"] not in ("read_page","query_obs","aggregate_obs"):continue
        args=json.loads(e["arguments"]);handle=tables[args["handle_id"]];t=handle["table"]
        seen=e["result"].get("rows",[])
        if not seen:empty+=1;continue
        filt=args.get("filters",[])
        matches=[r for r in handle["rows"] if satisfies(r,filt)]
        if not matches:empty+=1;continue
        anyread+=1
        if e["result"].get("has_more"):partial_page+=1
        if e["name"]=="aggregate_obs":
            if s["kind"]!="C" and t==s["names"][0] and {sha(encode(r)) for r in matches}==protected[t] and not args.get("group_by") and args.get("metric")==s["metric"] and (args.get("target_col")==s["y"] or s["metric"]=="COUNT" and args.get("target_col") in (None,*handle["schema"])):
                covered[t].update(protected[t]);exact_agg=True
            continue
        # Reconstruct which rows were returned, respecting stable sort and offset, then check that decisive fields were visible.
        for term in reversed(args.get("sort_by",[])):
            matches.sort(key=lambda r:r[term["col"]],reverse=term["direction"]=="desc")
        offset=args.get("offset",0)
        primary,dim,group,revision=s["names"]
        identity= s["pk"] if t in (primary,revision) else s["fk"] if t==dim else s["group"]
        for original,projection in zip(matches[offset:offset+len(seen)],seen):
            h=sha(encode(original))
            if h not in protected[t]:continue
            if t==primary:
                needed={s["y"]} if s["metric"]!="COUNT" else set()
                if s["kind"]=="C":needed.add(s["pk"])
                # Without an exact target-level filter, the user must see the relationship and interval keys as well.
                if {sha(encode(r)) for r in matches}!=protected[t]:needed.update((s["fk"],s["x"]))
            elif t==dim:needed={s["fk"]}
            elif t==group:needed={s["group"]}
            else:needed={s["pk"],"revision","status"} | ({"effective_day"} if s["rule"]=="effective_day" else set())
            if set(projection)>=needed and all(original[k]==v for k,v in projection.items()):
                covered[t].add(h)
    n=sum(map(len,covered.values()));total=sum(map(len,protected.values()))
    return dict(nonempty_reads=anyread,related_reads_present=n>0,protected_rows_supported=n,
                protected_rows_total=total,sufficient_read=n==total,empty_reads=empty,
                unfinished_page_flags=partial_page,failed_dispatched=failed,exact_fact_aggregate=exact_agg)
