"""Grouped offline routing. Test outcomes enter only the scoring pass."""
import hashlib
import json
try:
    import resource
except ImportError:
    resource = None
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.preprocessing import StandardScaler

from formal.statistics import draws, interval
DIR=Path(__file__).resolve().parent
sys.path.insert(0,str(DIR))
from features import NAMES,features

def save(name,rows):
    pd.DataFrame(rows).to_csv(DIR/(name+'.csv'),index=False)
def jsonl(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]
def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def choose(scores):
    return max(sorted(scores),key=scores.get)
def utility(r,penalty):
    return r['semantic_correct']-penalty*r['e2e_tokens']/1000

def route(train, xtrain, xtest, meta, cfg, split, group, fallbacks):
    scaler=StandardScaler().fit(xtrain)
    train_x=scaler.transform(xtrain)
    test_x=scaler.transform(xtest)
    predictions={i:{} for i in xtest.index}
    start=perf_counter()
    fit_time=prediction_time=0
    for arm in cfg['candidates']:
        y=train[train.arm==arm].set_index('instance').loc[xtrain.index]
        prob=y.semantic_correct.to_numpy(dtype=int)
        cost=y.e2e_tokens.to_numpy()/1000
        pair=[]
        for outcome,target,model in [('prob',prob,LogisticRegression(C=1,solver='lbfgs',max_iter=1000,random_state=cfg['seed'])),('cost',cost,Ridge(alpha=1))]:
            before=perf_counter()
            try:
                if outcome=='prob' and len(set(target))==1:
                    predicted=np.full(len(test_x),(target.sum()+1)/(len(target)+2))
                    fallbacks.append([split,group,arm,outcome,'constant label; Laplace'])
                else:
                    model.fit(train_x,target)
                    fitted=perf_counter()
                    fit_time+=fitted-before
                    predicted=model.predict_proba(test_x)[:,1] if outcome=='prob' else np.maximum(0,model.predict(test_x))
                    prediction_time+=perf_counter()-fitted
                    if not np.isfinite(predicted).all(): raise ValueError('nonfinite')
            except (ValueError,FloatingPointError,np.linalg.LinAlgError) as err:
                predicted=np.full(len(test_x),target.mean())
                fallbacks.append([split,group,arm,outcome,type(err).__name__])
            pair.append(predicted)
        for i,p,c in zip(xtest.index,*pair):
            predictions[i][arm]=(p,c)
    decisions=[];eligible=train[train.arm.isin(cfg['candidates'])].copy()
    for lam in cfg['lambdas']:
        eligible['u']=eligible.semantic_correct.astype(float)-lam*eligible.e2e_tokens/1000
        best=choose(eligible.groupby('arm').u.mean().to_dict())
        by_tier={ld:choose(g.groupby('arm').u.mean().to_dict()) for ld,g in eligible.groupby('load')}
        for i in xtest.index:
            scores={a:p-lam*c for a,(p,c) in predictions[i].items()}
            for method,arm in [('CSOP',choose(scores)),('Train-static',best),('Load-only',by_tier[meta.at[i,'load']])]:
                decisions.append(dict(split=split,fold=group,instance=i,penalty=lam,method=method,action=arm))
    return predictions,decisions,(fit_time,prediction_time,perf_counter()-start)

def main():
    cfg=json.loads((DIR/'spec.json').read_text())
    # The portable entry point verifies the projected archive and frozen tables before fitting.
    if set(cfg['candidates']) != {'R0','H','T+'}: raise ValueError('Unexpected candidates')
    registry=pd.DataFrame(jsonl('results/packet_1/task_manifest.jsonl')).set_index('instance').sort_index()
    start=perf_counter(); features_out=[]
    for i,r in registry.iterrows():
        path=Path('state/formal_snapshots',i+'.json')
        vector=features(json.loads(path.read_text()))
        assert np.isclose(vector[0],np.log1p(r.raw_tokens))
        features_out.append(dict(instance=i,snapshot_hash=r.snapshot_hash,**dict(zip(NAMES,vector))))
    extraction=perf_counter()-start
    save('features',features_out); x=pd.DataFrame(features_out).set_index('instance')[NAMES]
    assert np.isfinite(x.to_numpy()).all()
    cols=['instance','arm','base','domain','load','type','family','semantic_correct','strict_correct','e2e_tokens']
    outcomes=pd.DataFrame([{k:r[k] for k in cols} for r in jsonl('results/packet_1/results.jsonl') if r['stage']=='1A'])
    assert len(outcomes)==1260 and not outcomes.duplicated(['instance','arm']).any()
    assert registry.family.nunique()==60 and len(outcomes[outcomes.arm.isin(cfg['candidates'])])==540
    output=[]; predictions_out=[]; fold_rows=[]; fallbacks=[]; overhead=np.zeros(3)
    for split in ['family','domain']:
        for group,test in registry.groupby(split):
            held=set(test.index); itrain=sorted(set(registry.index)-held); itest=sorted(held)
            train=outcomes[outcomes.instance.isin(itrain)]
            assert set(train.family).isdisjoint(test.family)
            pred,choices,times=route(train,x.loc[itrain],x.loc[itest],registry,cfg,split,group,fallbacks)
            overhead+=times
            fold_rows.append(dict(split=split,group=group,train_ids=' '.join(itrain),test_ids=' '.join(itest)))
            for i,by_arm in pred.items():
                for a,(p,c) in by_arm.items():
                    predictions_out.append(dict(split=split,fold=group,instance=i,action=a,p=p,c_thousands=c))
            output.extend(choices)
    save('folds',fold_rows);save('predictions',predictions_out);save('decisions',output)
    # Predictions and decisions are complete before looking up held-out outcomes.
    keyed=outcomes.set_index(['instance','arm']).to_dict('index')
    evaluated=[]
    for row in output:
        i=row['instance']; lam=row['penalty']
        more=[(row['method'],row['action'])]
        if row['method']=='CSOP':
            more.extend(('Always '+a,a) for a in sorted(outcomes.arm.unique()))
            more.append(('Oracle',choose({a:utility(keyed[i,a],lam) for a in cfg['candidates']})))
        for method,a in more:
            v=keyed[i,a]
            evaluated.append(row|v|dict(method=method,action=a,utility=utility(v,lam),strict_utility=v['strict_correct']-lam*v['e2e_tokens']/1000))
    e=pd.DataFrame(evaluated)
    save('selected_outcomes',e)
    def summarize(grouping):
        result=[]
        for keys,g in e.groupby(grouping):
            freqs=g.action.value_counts(normalize=True)
            result.append(dict(zip(grouping,keys))|dict(n=len(g),correct=g.semantic_correct.sum(),strict=g.strict_correct.sum(),
                        mean_tokens=g.e2e_tokens.mean(),mean_utility=g.utility.mean(),strict_utility=g.strict_utility.mean())|
                        {'frac_'+a:freqs.get(a,0.) for a in sorted(outcomes.arm.unique())})
        return result
    fields=['split','method','penalty'];save('summary',summarize(fields))
    for by in ['type','domain','load']:save('by_'+by,summarize(fields+[by]))
    ci=[]
    for (split,lam),g in e.groupby(['split','penalty']):
        for metric in ['utility','strict_utility']:
            wide=g.pivot(index=['base','domain','type','load'],columns='method',values=metric)
            bybase=wide.groupby(level=['base','domain','type']).mean().sort_index()
            ix=draws(tuple((d,t) for _,d,t in bybase.index))
            for ctrl in ['Train-static','Load-only','Always T+','Always H','Always R0']:
                delta=(bybase['CSOP']-bybase[ctrl]).to_numpy()
                lo,hi=interval(delta[ix].mean(1))
                ci.append(dict(split=split,penalty=lam,metric=metric,control=ctrl,delta=delta.mean(),low=lo,high=hi))
    save('utility_intervals',ci)
    pd.DataFrame(fallbacks,columns=['split','fold','arm','target','reason']).to_csv(DIR/'fallbacks.csv',index=False)
    info=dict(feature_seconds=extraction,fit_seconds=overhead[0],prediction_seconds=overhead[1],routing_seconds_including_controls=overhead[2],
              process_peak_rss_bytes_macos=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource is not None else None,feature_csv_bytes=(DIR/'features.csv').stat().st_size,
              folds=len(fold_rows),fallbacks=len(fallbacks),api_requests=0)
    (DIR/'overhead.json').write_text(json.dumps(info,indent=2)+'\n')
    print(info)
if __name__=='__main__':main()
