"""Build the formal matrix from objective eligibility rules before any formal API call."""
from collections import Counter, defaultdict
import random
from qtm.common import ROOT, SEED, encode, sha, jsonfile, save
from qtm.dataset import handle
from qtm.feedback import raw
from qtm.tokens import tokens
from .catalog import catalogs
from .truth import sql_truth, python_truth, reference

OUT=ROOT/"results/packet_1"
PRIVATE=ROOT/"private/formal"
SNAPS=ROOT/"state/formal_snapshots"
from .design import QUOTA, DIAG, allocate
LOADS=(2000,12000,36000)


def check(ok,msg):
    if not ok:raise ValueError(msg)


def schema(row):
    return {k:"INTEGER" if type(v) is int else "TEXT" for k,v in row.items()}


def ordered(seed,values):
    return sorted(values,key=lambda v:sha(str(SEED)+"|"+seed+"|"+encode(v)))


def key_for(i):return f"B{i:02}"


def window(rows,x,y,kind,seed,keys,fk):
    values=sorted({r[x] for r in rows})
    options=[]
    for i,lo in enumerate(values):
        for hi in values[i:i+7]:
            selected=[r for r in rows if lo<=r[x]<=hi]
            minimum=4 if kind=="C" else 2
            if minimum<=len(selected)<=7 and len({r[y] for r in selected})>=2 and {r[fk] for r in selected}==set(keys):
                options.append((lo,hi))
    if options:return ordered(seed,options)[0]


def choose(c,by,used,s):
    labels=Counter(r[c.label] for r in c.dims.values())
    glabels=Counter(r[c.group_label] for r in c.groups.values())
    group_members=defaultdict(list)
    for k in by:
        d=c.dims[k]
        group_members[d[c.group],d[c.facet]].append(k)
    for k in ordered(s["base"],list(by)):
        d=c.dims[k];group=d[c.group]
        if group in used or labels[d[c.label]]!=1 or glabels[c.groups[group][c.group_label]]!=1:continue
        keys=[k]
        if s["route"]=="group":
            others=[j for j in group_members[group,d[c.facet]] if j!=k]
            if not others:continue
            keys.append(ordered(s["base"]+str(k),others)[0])
        candidates=[r for u in keys for r in by[u]]
        bounds=window(candidates,c.x,c.y,s["kind"],s["base"],keys,c.fk)
        if bounds:
            lo,hi=bounds
            used.add(group)
            return keys,lo,hi,[r for r in candidates if lo<=r[c.x]<=hi]
    raise ValueError("No independent eligible entity cluster in "+s["base"])


def revisions(c,s,target):
    rows=sorted(target,key=lambda r:r[c.y],reverse=s["metric"]!="MIN")
    def rev(r,v,status):
        entry={c.pk:r[c.pk],"revision":v,"status":status}
        if s["rule"]=="effective_day":
            entry["effective_day"]=s["day"]+1 if v>s["asof"] else s["day"] if v==s["asof"] else s["day"]-1
        return entry
    # Withdraw every tie for the target extreme, restore one other record and include a later, as-yet ineffective reversal.
    value=rows[0][c.y]
    withdrawn=[r for r in rows if r[c.y]==value]
    active=[r for r in rows if r[c.y]!=value]
    a=s["asof"]
    changes=[rev(r,1,"active") for r in withdrawn]+[rev(r,a,"withdrawn") for r in withdrawn]
    changes += [rev(active[0],1,"withdrawn"),rev(active[0],a,"active"),rev(withdrawn[0],a+1,"withdrawn" if s["rule"]=="latest" else "active")]
    if s["rule"]=="effective_day":
        # A later version with an earlier effective date cannot overturn the most recent effective date.
        changes.append({c.pk:withdrawn[0][c.pk],"revision":a+2,"effective_day":s["day"]-1,"status":"active"})
    return changes


def question(c,s):
    if s["route"]=="group":
        selection=(f"Look up {c.group_label} {encode(s['anchor'])} in {c.groups_name}. In {c.dims_name}, "
                   f"select the associated records with {c.facet} equal to {encode(s['facet_value'])}. Use their {c.fk} values")
    elif s["route"]=="name":
        selection=f"Resolve {c.label} {encode(s['anchor'])} in {c.dims_name}. Use its {c.fk}"
    else:selection=f"Use {c.fk} equal to {encode(s['anchor'])}"
    op={"COUNT":"number of surviving rows","SUM":"sum of "+c.y,"MAX":"maximum "+c.y,"MIN":"minimum "+c.y}[s["metric"]]
    adjustment=""
    if s["kind"]=="C":
        rule={"version_cutoff":f"Use the largest revision at or below {s['asof']}",
              "latest":"Use the largest revision",
              "effective_day":f"Ignore changes after effective_day {s['day']}. Use the largest effective_day, breaking ties by the largest revision"}[s["rule"]]
        adjustment=f" Reconcile the synthetic audit_revisions by {c.pk}. {rule} per record, default to active, and exclude withdrawn records."
    return (f"In this snapshot, {selection[0].lower()+selection[1:]} to filter {c.facts_name}. "
            f"Keep rows with {c.x} between {s['lo']} and {s['hi']} inclusive.{adjustment} What is the {op}?")


def construct(c,by,used,base,kind,num_handles,concentrated):
    index=int(base[1:])
    route="group" if kind=="J" and num_handles==3 else ("name" if kind=="J" or kind=="C" and num_handles==3 else "direct")
    metric=("MIN","MAX")[(index//2)%2] if concentrated else ("COUNT","SUM")[(index//2)%2]
    names=[c.facts_name,c.dims_name,c.groups_name,"audit_revisions"]
    s=dict(base=base,domain=c.domain,kind=kind,handles=num_handles,metric=metric,route=route,
           names=names,pk=c.pk,fk=c.fk,group=c.group,label=c.label,group_label=c.group_label,facet=c.facet,
           x=c.x,y=c.y,asof=2+index%2,rule=("latest","effective_day","version_cutoff")[index%3],day=20+index%7,concentration="concentrated" if concentrated else "dispersed")
    keys,lo,hi,target=choose(c,by,used,s)
    origin=c.dims[keys[0]]
    gid=origin[c.group]
    anchor=keys[0] if route=="direct" else origin[c.label] if route=="name" else c.groups[gid][c.group_label]
    s.update(anchor=anchor,facet_value=origin[c.facet],lo=lo,hi=hi,family_id=c.domain+":"+str(gid))
    private={names[0]:target}
    if route!="direct":private[names[1]]=[c.dims[k] for k in keys]
    if route=="group":private[names[2]]=[c.groups[gid]]
    if kind=="C":private[names[3]]=revisions(c,s,target)
    s["schemas"]={t:schema(rows[0]) for t,rows in private.items()}
    s["question"]=question(c,s)
    bg=[r for r in c.facts if r[c.fk] not in keys and (route!="group" or
        (c.dims[r[c.fk]][c.group],c.dims[r[c.fk]][c.facet])!=(gid,origin[c.facet]))]
    random.Random(SEED+index).shuffle(bg)
    return s,private,bg


def make_snap(c,s,private,bg):
    names=s["names"];fn,dn,gn,rn=names
    tables={t:list(rows) for t,rows in private.items()}
    known={t:{encode(r) for r in rows} for t,rows in tables.items()}
    hid={t:"h_"+sha(s["base"]+"|"+t)[:12] for t in tables}
    # Allocate protected records evenly across thirds, rotating singleton position across bases.
    # Background order is stable across all three sizes. All ranking keys are frozen before feedback construction.
    rank={}
    for t,rs in private.items():
        es=ordered(s["base"]+t,rs);n=len(es)
        for j,r in enumerate(es):
            rank[t,encode(r)]=((j+.5)/n+int(s["base"][1:])%3/3)%1
    def snapshot():
        out=[]
        for t,rows in tables.items():
            def priority(r):
                key=encode(r)
                if (t,key) not in rank:rank[t,key]=int(sha(s["base"]+t+key)[:13],16)/16**13
                return rank[t,key],key
            out.append(handle(hid[t],t,sorted(rows,key=priority)))
        return out
    def append(t,r):
        v=encode(r)
        if v not in known[t]:tables[t].append(r);known[t].add(v)
    consumed=set()
    result=[]
    for target_load,group_cap in zip(LOADS,(4,14,35)):
        before=tokens(raw(snapshot()))
        estimate=before
        for r in bg:
            if r[c.pk] in consumed:continue
            d=c.dims[r[c.fk]]
            if gn in tables and encode(c.groups[d[c.group]]) not in known[gn] and len(tables[gn])>=group_cap:continue
            consumed.add(r[c.pk])
            package=[(fn,r)]
            if dn in tables:package.append((dn,d))
            if gn in tables:package.append((gn,c.groups[d[c.group]]))
            if rn in tables and len(consumed)%3==0 and len(tables[rn])<118:
                entry={c.pk:r[c.pk],"revision":1+(len(consumed)//3)%3,"status":"active" if len(consumed)%2 else "withdrawn"}
                if s["rule"]=="effective_day":entry["effective_day"]=s["day"]+len(consumed)%5-2
                package.append((rn,entry))
            for t,row in package:
                if encode(row) not in known[t]:
                    estimate+=tokens(encode(row))+1
                    append(t,row)
            if estimate>=target_load:
                snap=snapshot();actual=tokens(raw(snap))
                if actual>=target_load*.985:break
                estimate=actual
        snap=snapshot();size=tokens(raw(snap))
        check(.85*target_load<=size<=1.15*target_load, f"Payload volume {s['base']} {target_load} {size}")
        result.append(snap)
    if rn in tables:check(60<=len(tables[rn])<=150,"36K revision capacity "+s["base"])
    for t in tables:
        ns=[next(h["row_count"] for h in snap if h["table"]==t) for snap in result]
        check(ns[0]<ns[1]<ns[2],f"Relation did not grow {s['base']} {t} {ns}")
    return result


def validate(c,s,protected,snap,previous,expected):
    tables={h["table"]:h["rows"] for h in snap}
    answer=sql_truth(tables,s)
    check(type(answer) is int and answer==python_truth(tables,s)==expected,"SQL/Python or background mismatch")
    for t,rows in tables.items():
        keys={encode(r) for r in rows}
        check(len(keys)==len(rows) and all(encode(r) in keys for r in protected[t]),"Missing protected or duplicate row")
        if previous:
            prev=next(h["rows"] for h in previous if h["table"]==t)
            prevset=set(map(encode,prev))
            check([r for r in rows if encode(r) in prevset]==prev,"Nested order or values changed")
    f,d,g,a=s["names"]
    if d in tables:check(set(r[c.fk] for r in tables[f])<=set(r[c.fk] for r in tables[d]),"Broken unit reference")
    if g in tables:check(set(r[c.group] for r in tables[d])<=set(r[c.group] for r in tables[g]),"Broken group reference")
    if a in tables:
        check(set(r[c.pk] for r in tables[a])<=set(r[c.pk] for r in tables[f]),"Unlinked revision")
        check(len({(r[c.pk],r["revision"]) for r in tables[a]})==len(tables[a]),"Ambiguous revision")
    effects={}
    for t,rows in protected.items():
        # Remove protected rows of one handle while keeping all other tables and background rows unchanged.
        omit=set(map(encode,rows)); cf=dict(tables)
        cf[t]=[r for r in tables[t] if encode(r) not in omit]
        v=sql_truth(cf,s);check(v==python_truth(cf,s) and v!=expected,"Counterfactual did not identify a required handle: "+t)
        effects[t]=v
    refs={arm:reference(snap,s,arm) for arm in ("H","H-NoAgg","H-Opaque")}
    check(refs["H"]["feasible"] and all(v["value"]==answer for v in refs.values()),"Bounded reference")
    # Individual deletion sensitivity distinguishes indispensable rows from corroborating candidates.
    sensitivity={}
    for t,rs in protected.items():
        for row in rs:
            cf=dict(tables);cf[t]=[r for r in tables[t] if r!=row]
            v=python_truth(cf,s)
            check(v==sql_truth(cf,s),"Individual evidence counterfactual mismatch")
            sensitivity[sha(encode(row))]=v!=answer
    return refs,dict(table_removal=effects,individual_deletion_changes=sensitivity)


def main():
    allocation=allocate()
    out=[]; specs=[];oracles=[];stats=Counter();counter=0
    for di,c in enumerate(catalogs()):
        used=set();by=defaultdict(list)
        for r in c.facts:by[r[c.fk]].append(r)
        for ki,kind in enumerate("FJC"):
            for _ in range(QUOTA[di][ki]):
                counter+=1
                handles=1 if kind=="F" else 2+(stats[kind]%2)
                stats[kind]+=1
                s,protected,bg=construct(c,by,used,key_for(counter),kind,handles,allocation[key_for(counter)]["concentrated"])
                expected=sql_truth(protected,s)
                check(expected==python_truth(protected,s),"Protected oracle")
                s["protected_hashes"]={t:[sha(encode(r)) for r in rs] for t,rs in protected.items()}
                specs.append(s)
                previous=None
                for size,snap in zip(LOADS,make_snap(c,s,protected,bg)):
                    refs,effects=validate(c,s,protected,snap,previous,expected)
                    previous=snap;instance=f"{s['base']}-{size//1000}K"
                    jsonfile(SNAPS/(instance+".json"),snap)
                    oracles.append(dict(instance=instance,base=s["base"],value=expected,reference=refs,table_removal=effects))
                    meta=[]
                    for h in snap:
                        t=h["table"];hashes=set(s["protected_hashes"][t])
                        pos=[i for i,r in enumerate(h["rows"]) if sha(encode(r)) in hashes]
                        meta.append(dict(table=t,rows=h["row_count"],row_tokens=tokens("\n".join(map(encode,h["rows"]))),
                            protected=len(pos),positions=pos))
                    out.append(dict(instance=instance,base=s["base"],load=f"{size//1000}K",type=kind,domain=c.domain,
                                    family=s["family_id"],handles=handles,concentration=s["concentration"],
                                    question=s["question"],snapshot_hash=sha(encode(snap)),raw_hash=sha(raw(snap)),
                                    raw_tokens=tokens(raw(snap)),raw_bytes=len(raw(snap).encode()),tables=meta,
                                    noagg_feasible=refs["H-NoAgg"]["feasible"],opaque_feasible=refs["H-Opaque"]["feasible"]))
    diag=[]
    for di,domain in enumerate(("aviation","baseball","food")):
        for ki,kind in enumerate("FJC"):
            ids=[s["base"] for s in specs if (s["domain"],s["kind"])==(domain,kind)]
            diag+=sorted(ids,key=lambda b:sha(str(SEED)+"|"+b))[:DIAG[di][ki]]
    check(len(diag)==len(set(diag))==30 and len({s['family_id'] for s in specs})==60,"Family or diagnostic quota")
    jsonfile(OUT/"diagnostic_ids.json",sorted(diag))
    save(OUT/"public_tasks.jsonl","".join(encode({k:r[k] for k in ("instance","base","domain","type","load","question","snapshot_hash")})+"\n" for r in out))
    for name,rows in [(OUT/"task_manifest.jsonl",out),(PRIVATE/"task_spec.jsonl",specs),(PRIVATE/"oracles.jsonl",oracles)]:
        save(name,"".join(encode(r)+"\n" for r in rows))
    print(f"Verified {len(specs)} bases, {len(out)} snapshots and {len(diag)} common diagnostic bases.")


if __name__=="__main__":main()
