"""Preregistered family-paired stratified estimates. All input rows have already been replayed."""
from collections import defaultdict
from functools import lru_cache
from math import comb
import numpy as np
from qtm.common import SEED


@lru_cache(maxsize=50)
def draws(strata):
    groups=defaultdict(list)
    for i,s in enumerate(strata):groups[s].append(i)
    rng=np.random.default_rng(SEED)
    return np.concatenate([rng.choice(indices,(10000,len(indices)),replace=True) for _,indices in sorted(groups.items())],axis=1)


def values(rows,field):
    return np.array([r[field] for r in rows],dtype=float)


def interval(distribution):
    lo,hi=np.quantile(distribution,[.025,.975])
    return float(lo),float(hi)


def exact_mcnemar(gain,loss):
    n=gain+loss
    return min(1,2*sum(comb(n,j) for j in range(min(gain,loss)+1))/2**n) if n else 1.


def pair(name,load,arms):
    # Each member is ordered by the same base; a 4-cell contrast means (A-B)-(C-D).
    ids=sorted(set.intersection(*(set(a) for a in arms)))
    if not ids:return None
    rr=[[arm[i] for i in ids] for arm in arms]
    if len({r["family"] for r in rr[0]})!=len(ids):raise ValueError("Nonunique primary families require cluster resampling")
    ix=draws(tuple((r["domain"],r["type"]) for r in rr[0]))
    acc=[values(z,"semantic_correct") for z in rr]
    tok=[values(z,"e2e_tokens") for z in rr]
    delta=(acc[0]-acc[1])*100
    ratio=tok[0].mean()/tok[1].mean()
    boot=tok[0][ix].sum(1)/tok[1][ix].sum(1)
    if len(arms)==4:
        delta-=(acc[2]-acc[3])*100
        ratio/=tok[2].mean()/tok[3].mean()
        boot/=tok[2][ix].sum(1)/tok[3][ix].sum(1)
    lo,hi=interval(delta[ix].mean(1));tlo,thi=interval(boot)
    gain=int((delta>0).sum());loss=int((delta<0).sum())
    return dict(contrast=name,load=load,n=len(ids),first_correct=int(acc[0].sum()),second_correct=int(acc[1].sum()),
                gain=gain if len(arms)==2 else None,loss=loss if len(arms)==2 else None,
                difference_pp=float(delta.mean()),ci_low=lo,ci_high=hi,tokens_ratio=float(ratio),
                ratio_low=tlo,ratio_high=thi,p=exact_mcnemar(gain,loss) if len(arms)==2 else None,holm_p=None)


def analyses(rows,diagnostic,pro=False):
    lookup=defaultdict(dict);out=[]
    for r in rows:lookup[r["stage"],r["arm"],r["load"]][r["base"]]=r
    for ld in ("2K","12K","36K"):
        sub=lambda stage,arm:lookup[stage,arm,ld]
        def add(name,*items):
            res=pair(name,ld,items)
            if res:out.append(res)
        for ref in ("T+","R+","S+"):add("H vs "+ref,sub("1A","H"),sub("1A",ref))
        for arm,control in (("R+","R0"),("T+","T0"),("S+","S0")):
            add(arm+" vs "+control,sub("1A",arm),sub("1A",control))
        for a in ("S0","S+"):add(a+" Early vs Late",sub("1B",a),sub("1A",a))
        add("Early-Late interaction S+ minus S0",sub("1B","S+"),sub("1A","S+"),sub("1B","S0"),sub("1A","S0"))
        for a in ("H-Opaque","H-NoAgg"):add("H vs "+a,sub("1A","H"),sub("1C",a))
        feasible={i:r for i,r in sub("1C","H-NoAgg").items() if r["noagg_feasible"]}
        add("H vs H-NoAgg feasible",sub("1A","H"),feasible)
        add("Verify vs S+",sub("1D","S+Verify"),sub("1A","S+"))
        if pro:
            flash=lambda a:{i:r for i,r in sub("1A",a).items() if i in diagnostic}
            for a in ("R0","R+","T+","S+","H"):
                add("Pro vs Flash "+a,sub("2A",a),flash(a))
            for a in ("T+","R+","S+","R0"):
                add("Flash matched H vs "+a,flash("H"),flash(a))
                add("Pro matched H vs "+a,sub("2A","H"),sub("2A",a))
                add("Model interaction H vs "+a,sub("2A","H"),sub("2A",a),flash("H"),flash(a))
    for a,b in (("R+","R0"),("T+","T0"),("S+","S0")):
        z=pair("Load interaction "+a+" vs "+b,"36K–2K",[lookup["1A",a,"36K"],lookup["1A",b,"36K"],
                                                       lookup["1A",a,"2K"],lookup["1A",b,"2K"]])
        if z:out.append(z)
    family=sorted([r for r in out if r["load"]=="36K" and r["contrast"] in ("R+ vs R0","T+ vs T0","S+ vs S0")],key=lambda r:r["p"])
    highest=0
    for i,r in enumerate(family):
        highest=max(highest,min(1.,r["p"]*(len(family)-i)));r["holm_p"]=highest
    return out
