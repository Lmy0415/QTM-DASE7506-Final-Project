"""Frozen development construction. All answer-bearing artifacts live outside public snapshots."""
import csv
from decimal import Decimal
import random
import sqlite3
from .common import ROOT, SEED, encode, sha, save, jsonfile
from .feedback import raw
from .tokens import tokens

def csvrows(name):
    with (ROOT/("data/source/"+name+".csv")).open() as f:
        return list(csv.DictReader(f))


def dev(domain,entity):
    return int(sha(domain+"|"+entity)[:8],16)%5<3


def catalogs():
    g=csvrows("gapminder"); countries=sorted({r["country"] for r in g})
    ids={c:"C%03d"%(i+1) for i,c in enumerate(countries)}
    world=[dict(record_id=int(r["rownames"]),country_key=ids[r["country"]],year=int(r["year"]),
                population=int(r["pop"]),life_milliyears=int(Decimal(r["lifeExp"])*1000),
                gdp_per_capita_usd=r["gdpPercap"]) for r in g if dev("world",r["country"])]
    wc={r["country"]:dict(country_key=ids[r["country"]],name=r["country"],continent=r["continent"])
        for r in g if dev("world",r["country"])}
    baseball=[dict(record_id=int(r["rownames"]),franchise_id=r["franchID"],year=int(r["yearID"]),
                  league=r["lgID"],team_id=r["teamID"],wins=int(r["W"]),losses=int(r["L"]),
                  games=int(r["G"]),runs=int(r["R"])) for r in csvrows("teams")
              if dev("ball",r["franchID"]) and all(r[k] for k in ("W","L","G","R"))]
    bc={r["franchName"]:dict(franchise_id=r["franchID"],name=r["franchName"],active=r["active"])
        for r in csvrows("franchises") if dev("ball",r["franchID"])}
    airports=[dict(record_id=int(r["id"]),region_code=r["iso_region"],ident=r["ident"],name=r["name"],
                   facility_type=r["type"],municipality=r["municipality"],elevation_ft=int(r["elevation_ft"]),
                   scheduled_service=r["scheduled_service"]) for r in csvrows("airports")
              if dev("air",r["iso_region"]) and r["elevation_ft"]]
    ac={r["code"]:dict(region_code=r["code"],name=r["name"],country=r["iso_country"])
        for r in csvrows("regions") if dev("air",r["code"])}
    return {"world":(world,list(wc.values()),"country_key","country_estimates","countries"),
            "ball":(baseball,list(bc.values()),"franchise_id","team_seasons","franchises"),
            "air":(airports,list(ac.values()),"region_code","airfields","regions")},ids


def cases(ids):
    # Each tuple fixes its natural entity and template instance before the first outcome.
    return [
      ("world","F",ids["Argentina"],"year",1972,1997,"SUM","population"),
      ("world","F",ids["Denmark"],"year",1962,1987,"MAX","life_milliyears"),
      ("world","J","Bolivia","year",1977,2002,"MIN","population"),
      ("world","C",ids["Ghana"],"year",1967,1997,"SUM","population"),
      ("ball","F","CHC","year",1991,1998,"SUM","runs"),
      ("ball","J","Toronto Blue Jays","year",1986,1994,"SUM","wins"),
      ("ball","J","San Diego Padres","year",1997,2004,"MAX","losses"),
      ("ball","C","BOS","year",1999,2006,"SUM","wins"),
      ("air","F","US-WY","elevation_ft",4500,5800,"COUNT","record_id"),
      ("air","J","New Mexico","elevation_ft",4000,7500,"MAX","elevation_ft"),
      ("air","C","US-WV","elevation_ft",700,2200,"COUNT","record_id"),
      ("air","C","US-NV","elevation_ft",4800,6000,"SUM","elevation_ft"),
    ]


def handle(hid,name,rows):
    schema={k:("INTEGER" if type(v) is int else "TEXT") for k,v in rows[0].items()}
    return dict(handle_id=hid,table=name,schema=schema,row_count=len(rows),sha256=sha(encode(rows)),rows=rows)


def positioned(evidence,background,ordinal):
    # Allocate evidence across thirds; rotate the singleton's third across bases.
    n=len(evidence)+len(background)
    rng=random.Random(SEED+ordinal)
    if n<9: 
        allrows=evidence+background
        rng.shuffle(allrows)
        return allrows
    places={}
    for third in range(3):
        es=[r for i,r in enumerate(evidence) if (ordinal+i)%3==third]
        slots=sorted(rng.sample(range((n*third+2)//3,(n*(third+1)+2)//3),len(es)))
        places.update(zip(slots,es))
    rest=iter(background)
    return [places[i] if i in places else next(rest) for i in range(n)]


def build():
    import hashlib
    from .common import load
    for m in load(ROOT/"data/source/manifest.json"):
        if hashlib.sha256((ROOT/("data/source/"+m["key"]+".csv")).read_bytes()).hexdigest()!=m["sha256"]:
            raise ValueError("source hash mismatch")
    from .truth import answers, reference
    cats,ids=catalogs()
    public=[]; private=[]; join_index=0
    for i,(dom,kind,anchor,field,lo,hi,metric,value) in enumerate(cases(ids),1):
        facts,dims,key,ft,dt=cats[dom]
        if kind=="J": join_index+=1
        matches=[r for r in dims if r["name"]==anchor] if kind=="J" else []
        if kind=="J" and len(matches)!=1: raise ValueError(anchor)
        entity=matches[0][key] if matches else anchor
        evidence=[r for r in facts if r[key]==entity and lo<=r[field]<=hi]
        if not 2<=len(evidence)<=20: raise ValueError((anchor,len(evidence)))
        bg=[r for r in facts if r not in evidence]
        # Some same-entity out-of-window records are intentionally permitted as credible distractors.
        rng=random.Random(SEED+i); rng.shuffle(bg); rng.shuffle(evidence)
        tables=[(ft,evidence,bg)]
        if kind=="J":
            bgd=[r for r in dims if r["name"]!=anchor]; rng.shuffle(bgd)
            tables.append((dt,matches,bgd))
        if kind=="C":
            # Frozen audit overlay on real rows; two revisions can supersede one another.
            # Include a fixed set of background-entity changes at BOTH loads.
            changes=[]
            decoys=[r for r in bg if r[key]!=entity][:4]
            for n,r in enumerate([*evidence[:3],*decoys]):
                changes.append(dict(record_id=r["record_id"],revision=1,state="withdrawn"))
                if n%3==0:
                    changes.append(dict(record_id=r["record_id"],revision=2,state="active"))
            rng.shuffle(changes)
            tables.append(("audit_revisions",[r for r in changes if r["record_id"] in
                           {v["record_id"] for v in evidence}], [r for r in changes if r["record_id"] not in
                           {v["record_id"] for v in evidence}]))
        operation={"SUM":"sum of "+value,"MAX":"maximum "+value,"MIN":"minimum "+value,"COUNT":"number of records"}[metric]
        who=("the entity named "+anchor+" in "+dt) if kind=="J" else (key+" = "+anchor)
        question=f"In this snapshot, for {who} and {field} from {lo} through {hi} inclusive, what is the {operation} in {ft}?"
        if kind=="C":
            question+=" Apply audit_revisions first. For each record_id use its highest revision. Omit withdrawn records. Records without a revision are active."
        base=f"D{i:02d}"
        for loadname,target in (("2K",2000),("24K",24000)):
            inst=base+"-"+loadname
            obs=[]
            for j,(table,es,others) in enumerate(tables):
                hid="h_"+sha(inst+"|"+str(j))[:12]
                obs.append(handle(hid,table,es))
            indices=[0]*len(tables)
            if kind=="C": indices[1]=len(tables[1][2])
            available=target-tokens(raw(obs))
            if kind=="C": available-=sum(tokens(encode(r))+1 for r in tables[1][2])
            # Fixed weighted round-robin. Once a small dimension is exhausted, use facts.
            pattern=[0,0,0,1] if kind=="J" else [0]
            step=0
            while available>0:
                j=pattern[step%len(pattern)]; step+=1
                if indices[j]>=len(tables[j][2]): j=0
                if indices[j]>=len(tables[j][2]): break
                available-=tokens(encode(tables[j][2][indices[j]]))+1; indices[j]+=1
            ann={}
            for j,(table,es,others) in enumerate(tables):
                rotation=join_index-1 if kind=="J" and j==1 else i+j
                rows=positioned(es,others[:indices[j]],rotation)
                obs[j]=handle(obs[j]["handle_id"],table,rows)
                ann[table]=[sha(encode(r)) for r in es]
            text=raw(obs); counted=tokens(text)
            if not .85*target<=counted<=1.15*target: raise ValueError((inst,counted))
            spec=dict(domain=dom,kind=kind,anchor=anchor,key=key,field=field,lo=lo,hi=hi,metric=metric,
                      value=value,fact=ft,dimension=dt,evidence=ann)
            sql,py=answers(obs,spec)
            ans,trace=reference(obs,spec)
            if sql!=py or ans!=py: raise ValueError((inst,sql,py,ans))
            jsonfile(ROOT/("snapshots/"+inst+".json"),obs)
            public.append(dict(instance=inst,base=base,domain=dom,type=kind,load=loadname,question=question,
                      snapshot_hash=sha(encode(obs)),raw_hash=sha(text),tokens=counted,bytes=len(text.encode()),
                      rows=sum(h["row_count"] for h in obs)))
            private.append(dict(instance=inst,spec=spec,answer=py,reference=trace))
    save(ROOT/"results/tasks.jsonl","".join(encode(t)+"\n" for t in public))
    save(ROOT/"private/oracles.jsonl","".join(encode(t)+"\n" for t in private))
    return public
