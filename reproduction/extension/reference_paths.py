"""Frozen feasibility calculations for the subsequent interface and preview controls."""
from formal.truth import python_truth, sql_truth
from qtm.common import encode, sha
from qtm.tokens import tokens
from .interface import LimitedStore

def vals(tb,s):
    f,d,g,rev=s['names']; fk=s['fk']; pk=s['pk']; keys={s['anchor']}
    if s['route']=='group':
        groups={r[s['group']] for r in tb[g] if r[s['group_label']]==s['anchor']}
        keys={r[fk] for r in tb[d] if r[s['group']] in groups and r[s['facet']]==s['facet_value']}
    if s['route']=='name':keys={r[fk] for r in tb[d] if r[s['label']]==s['anchor']}
    changes={}
    for r in tb.get(rev,[]):
        if s['rule']=='effective_day' and r['effective_day']>s['day']:continue
        if s['rule']=='version_cutoff' and r['revision']>s['asof']:continue
        changes.setdefault(r[pk],[]).append(r)
    eligible=[]
    for r in tb[f]:
        if r[fk] not in keys or not s['lo']<=r[s['x']]<=s['hi']:continue
        if r[pk] in changes and max(changes[r[pk]],key=lambda x:(x.get('effective_day',0),x['revision']))['status']=='withdrawn':continue
        eligible.append(1 if s['metric']=='COUNT' else r[s['y']])
    return eligible
def solve(snap,s,truth):
    db=LimitedStore(snap); candidates=[]
    try:
        for width in (20,16,14,12,10,8,6,4):
            calls=[];tables={};ok=True
            for h in snap:
                records=[]
                for offset in range(0,h['row_count'],width):
                    args={'handle_id':h['handle_id'],'offset':offset,'limit':width}
                    r=db.call('A1','read_page',args)
                    if len(r['rows'])!=min(width,h['row_count']-offset) or tokens(encode(r))>1000:ok=False;break
                    calls.append(dict(round=len(calls)//2+1,tool='read_page',args=args,return_tokens=tokens(encode(r))))
                    records+=r['rows']
                if not ok:break
                tables[h['table']]=records
            if not ok:continue
            nums=vals(tables,s); op={'MAX':'max','MIN':'min','COUNT':'sum','SUM':'sum'}[s['metric']]
            calc=db.call('A1','calculate',{'op':op,'numbers':nums})
            assert int(calc['value'])==truth==sql_truth(tables,s)==python_truth(tables,s)
            calls.append(dict(round=calls[-1]['round']+1,tool='calculate',args={'op':op,'numbers':nums},return_tokens=tokens(encode(calc))))
            candidates.append(dict(calls=calls,rounds=calls[-1]['round'],requests=1+calls[-1]['round'],value=truth,width=width))
        if not candidates:return dict(feasible=False,reason='No tested full-scan width recovered all rows and calculator operands.')
        best=min(candidates,key=lambda p:(p['rounds'],len(p['calls'])))
        best['feasible']=best['rounds']<=5 and len(best['calls'])<=10
        best['reason']='demonstrated full scan and arithmetic' if best['feasible'] else 'full-scan reference exceeds call or round cap'
        return best
    finally:db.db.close()
def selection(snap,counts,spec):
    result=set(); revisions=set()
    for h,n in zip(snap,counts):
        left=(n+1)//2;right=n//2
        for row in h['rows'][:left]+(h['rows'][-right:] if right else []):
            key=sha(encode(row)); result.add((h['table'],key))
            if key in spec['protected_hashes'].get(h['table'],[]) and h['table']==spec['names'][3]:revisions.add(key)
    gold={(t,k) for t,ks in spec['protected_hashes'].items() for k in ks}
    return result,len(result&gold),len(gold),len(revisions)
