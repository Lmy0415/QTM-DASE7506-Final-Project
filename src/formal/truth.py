"""Independent SQL and Python truth and separate bounded reference tool paths."""
from collections import defaultdict
import sqlite3
from qtm.common import encode
from qtm.store import Store
from qtm.tokens import tokens


def sql_truth(tables,s):
    with sqlite3.connect(":memory:") as db:
        for name,rows in tables.items():
            cols=s["schemas"][name]
            db.execute(f'CREATE TABLE "{name}" ('+",".join(f'"{k}" {v}' for k,v in cols.items())+")")
            db.executemany(f'INSERT INTO "{name}" VALUES ('+",".join("?" for _ in cols)+")",
                           ([r[k] for k in cols] for r in rows))
        f,d,g,rev=s["names"]
        pk,fk,gk,x,y=s["pk"],s["fk"],s["group"],s["x"],s["y"]
        joins=""
        if s["route"]=="group":
            joins=f" JOIN {d} d ON d.{fk}=f.{fk} JOIN {g} g ON g.{gk}=d.{gk}"
            pred=f"g.{s['group_label']}=? AND d.{s['facet']}=?"
            bind=[s["anchor"],s["facet_value"]]
        elif s["route"]=="name":
            joins=f" JOIN {d} d ON d.{fk}=f.{fk}"
            pred=f"d.{s['label']}=?";bind=[s["anchor"]]
        else:
            pred=f"f.{fk}=?";bind=[s["anchor"]]
        pred+=f" AND f.{x} BETWEEN ? AND ?"
        bind.extend([s["lo"],s["hi"]])
        if s["kind"]=="C":
            where="";ordering="revision DESC"
            if s["rule"]=="version_cutoff":where=" AND revision<=?";bind.append(s["asof"])
            elif s["rule"]=="effective_day":where=" AND effective_day<=?";ordering="effective_day DESC,revision DESC";bind.append(s["day"])
            pred+=f" AND COALESCE((SELECT status FROM {rev} a WHERE a.{pk}=f.{pk}{where} ORDER BY {ordering} LIMIT 1),'active')='active'"
        query=f"SELECT {s['metric']}(f.{y}) FROM {f} f{joins} WHERE {pred}"
        return db.execute(query,bind).fetchone()[0]


def python_truth(tables,s):
    f,d,g,a=s["names"]
    known={s["anchor"]}
    if s["route"]=="group":
        groups={r[s["group"]] for r in tables[g] if r[s["group_label"]]==s["anchor"]}
        known={r[s["fk"]] for r in tables[d] if r[s["group"]] in groups and r[s["facet"]]==s["facet_value"]}
    elif s["route"]=="name":
        known={r[s["fk"]] for r in tables[d] if r[s["label"]]==s["anchor"]}
    effective={}
    for row in tables.get(a,[]):
        if s["rule"]=="version_cutoff" and row["revision"]>s["asof"]:continue
        if s["rule"]=="effective_day" and row["effective_day"]>s["day"]:continue
        key=row[s["pk"]]
        stamp=lambda z:(z.get("effective_day",0),z["revision"])
        if key not in effective or stamp(row)>stamp(effective[key]):effective[key]=row
    included=[r for r in tables[f] if r[s["fk"]] in known and s["lo"]<=r[s["x"]]<=s["hi"] and
              effective.get(r[s["pk"]],{}).get("status")!="withdrawn"]
    vals=[r[s["y"]] for r in included]
    if s["metric"]=="COUNT":return len(vals)
    if not vals:return None
    return {"MIN":min,"MAX":max,"SUM":sum}[s["metric"]](vals)


def reference(snapshot,s,arm="H"):
    db=Store(snapshot); calls=[];stage=0
    names={h["table"]:h["handle_id"] for h in snapshot}
    f,d,g,rev=s["names"];pk,fk=s["pk"],s["fk"]
    def call(round_,tool,**args):
        result=db.call(arm,tool,args)
        if result.get("has_more") or tokens(encode(result))>1000:raise ValueError("reference pagination/size")
        calls.append(dict(round=round_,tool=tool,args=args,result=result))
        return result
    def fl(col,op,v):return dict(col=col,op=op,value=v)
    def query(round_,tbl,filters,cols):
        return call(round_,"query_obs",handle_id=names[tbl],filters=filters,columns=cols,limit=25)["rows"]
    try:
        if arm=="H-Opaque":
            for i,h in enumerate(snapshot):call(i//2+1,"describe_obs",handle_id=h["handle_id"])
            stage=(len(snapshot)+1)//2
        keys=[s["anchor"]]
        if s["route"]=="group":
            stage+=1
            groups=[r[s["group"]] for r in query(stage,g,[fl(s["group_label"],"eq",s["anchor"])],[s["group"]])]
            stage+=1
            keys=[r[fk] for r in query(stage,d,[fl(s["group"],"in",groups),fl(s["facet"],"eq",s["facet_value"])],[fk])]
        elif s["route"]=="name":
            stage+=1;keys=[r[fk] for r in query(stage,d,[fl(s["label"],"eq",s["anchor"])],[fk])]
        filters=[fl(fk,"in",keys),fl(s["x"],"gte",s["lo"]),fl(s["x"],"lte",s["hi"])]
        stage+=1
        if s["kind"]!="C" and arm!="H-NoAgg":
            result=call(stage,"aggregate_obs",handle_id=names[f],filters=filters,metric=s["metric"],target_col=s["y"])["rows"][0]["value"]
        else:
            facts=query(stage,f,filters,[pk,s["y"]]);valid=facts
            if s["kind"]=="C":
                stage+=1
                ids=[r[pk] for r in facts]
                rf=[fl(pk,"in",ids)];cols=[pk,"revision","status"]
                if s["rule"]=="version_cutoff":rf.append(fl("revision","lte",s["asof"]))
                if s["rule"]=="effective_day":rf.append(fl("effective_day","lte",s["day"]));cols.append("effective_day")
                changes=query(stage,rev,rf,cols)
                applied={}
                for c in sorted(changes,key=lambda v:(v.get("effective_day",0),v["revision"])):applied[c[pk]]=c["status"]
                valid=[r for r in facts if applied.get(r[pk],"active")=="active"]
            nums=[1 if s["metric"]=="COUNT" else r[s["y"]] for r in valid]
            op={"COUNT":"sum","SUM":"sum","MIN":"min","MAX":"max"}[s["metric"]]
            stage+=1
            result=int(call(stage,"calculate",op=op,numbers=nums)["value"])
        counts=defaultdict(int)
        for e in calls:counts[e["round"]]+=1
        feasible=len(calls)<=10 and stage<=5 and max(counts.values())<=2
        return dict(value=result,feasible=feasible,requests=stage+1,rounds=stage,calls=calls)
    finally:db.db.close()
