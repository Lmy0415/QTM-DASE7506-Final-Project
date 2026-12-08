"""Compute the prespecified study tables from completed stage exports without calling a model."""
import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path
import json
from statistics import mean

from qtm.common import ROOT, load, encode, sha
from qtm_v2.scoring import score
from formal.evidence import audit
from formal.statistics import pair

DESIGN = {
    'A1': [('A1','A0'), ('A2','A1'), ('A3','A2'), ('A3','A0')],
    'B': [('B1','B0'), ('B2','B1'), ('B3','B2'), ('B4','B3'), ('B3','B0'), ('B3','B1')],
    'A2': [('R+','R+-NoAgg'), ('B3','T+-NoAgg')],
}


def jsonlines(path):
    with path.open(encoding='utf8') as f:
        for line in f:
            yield json.loads(line)


def dump_csv(path, rows):
    if not rows:
        raise ValueError('Empty table '+path.name)
    with path.open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def project(root):
    study=root/'extensions/e1'
    tasks={x['instance']:x for x in load(study/'task_manifest.json')}
    jobs={j['tag']:j for j in load(study/'queue_manifest.json')}
    specs={s['base']:s for s in jsonlines(root/'private/formal/task_spec.jsonl')}
    gold={s['instance']:s['value'] for s in jsonlines(root/'private/formal/oracles.jsonl')}
    audit_records={a['instance']:a for a in load(study/'feasibility_report.json')['instances']}
    seen=set()
    rows=[]
    for stage in DESIGN:
        for entry in jsonlines(root/'results/extension_e1'/(stage+'.jsonl')):
            tag=entry['tag']
            if tag in seen:raise ValueError('Duplicate trajectory '+tag)
            seen.add(tag)
            j=jobs[tag];i=j['instance'];t=tasks[i];r=entry['result'];trace=r['trace']
            snapshot=load(root/'state/formal_snapshots'/(i+'.json'))
            if j['stage']!=stage or r['initial_hash']!=j['initial_hash'] or sha(encode(snapshot))!=t['snapshot_hash']:
                raise ValueError('Allocation or snapshot mismatch '+tag)
            if not 1<=len(trace)==r['requests']<=6 or not 0<=r['attempted']<=10 or r['rounds']>5:
                raise ValueError('Execution limits '+tag)
            spec=specs[t['base']];scores=score(r['final'],gold[i],r['terminal'])
            for key in ('strict_value','semantic_value','format_class'):
                if scores[key]!=r[key]:raise ValueError('Scorer mismatch '+tag)
            evidence=audit(trace,snapshot,spec)
            feasibility=audit_records[i]
            if j['cap']=='raw':
                n=sum(h['row_count'] for h in snapshot);covered=required=sum(len(v) for v in spec['protected_hashes'].values());rev=len(spec['protected_hashes'].get(spec['names'][3],[]))
            else:
                v=feasibility['previews'][j['cap']]
                n,covered,required,rev=[v[k] for k in ('rows','protected_records','required_records','protected_revision_records')]
            usage=[a['usage'] for a in trace]
            tokens=sum(u['total_tokens'] for u in usage)
            if tokens!=sum(u['prompt_tokens']+u['completion_tokens'] for u in usage):raise ValueError('Provider token accounting '+tag)
            rows.append(dict(stage=stage,arm=j['arm'],instance=i,base=t['base'],family=spec['family_id'],domain=t['domain'],type=t['type'],load=t['load'],
                semantic_correct=scores['semantic_correct'],strict_correct=scores['strict_correct'],failure_reason=scores['failure_reason'] or 'correct',
                format_class=scores['format_class'],e2e_tokens=tokens,requests=len(trace),tool_calls=r['attempted'],successful_calls=r['succeeded'],
                cap=j['cap'],initial_proxy=j['initial_proxy'],initial_hash=j['initial_hash'],initial_rows=n,initial_covered=covered,required_records=required,
                visible_revisions=rev,first_request_tokens=usage[0]['prompt_tokens'],sufficient_read=evidence['sufficient_read'],nonempty_reads=evidence['nonempty_reads'],
                reference_feasible=(feasibility.get('read_reference') or feasibility['noagg_reference'])['feasible']))
    if seen!=set(jobs) or len(rows)!=360:raise ValueError('Incomplete frozen extension population')
    return rows


def tables(rows):
    by_arm=defaultdict(dict)
    for r in rows:
        by_arm[r['stage'],r['arm']][r['base']]=r
    cells=[]
    for (stage,arm),rr in by_arm.items():
        vs=list(rr.values());n=len(vs)
        if n!=30:raise ValueError('Missing family')
        s=dict(stage=stage,arm=arm,n=n,semantic=sum(r['semantic_correct'] for r in vs),strict=sum(r['strict_correct'] for r in vs))
        for k in ('e2e_tokens','requests','tool_calls','initial_rows','initial_covered','first_request_tokens'):
            s['mean_'+k]=mean(r[k] for r in vs)
        s['families_reference_feasible']=sum(r['reference_feasible'] for r in vs)
        s['errors_after_certified_read']=sum(r['sufficient_read'] and not r['semantic_correct'] for r in vs)
        cells.append(s)
    contrasts=[]
    for stage,comparisons in DESIGN.items():
        for endpoint in ('semantic_correct','strict_correct'):
            group=[]
            for left,right in comparisons:
                arms=[]
                for arm in (left,right):
                    source='B' if stage=='A2' and arm=='B3' else stage
                    arms.append({i:dict(r,semantic_correct=r[endpoint]) for i,r in by_arm[source,arm].items()})
                if set(arms[0])!=set(arms[1]) or len(arms[0])!=30:raise ValueError('Missing matched pair')
                if stage=='A2' and any(arms[0][i]['initial_hash']!=arms[1][i]['initial_hash'] for i in arms[0]):raise ValueError('Ablation feedback mismatch')
                out=pair(left+' minus '+right,'2K' if stage=='A1' else '36K',arms)
                out.update(stage=stage,endpoint=endpoint,reference_feasible_n=sum(arms[0][i]['reference_feasible'] and arms[1][i]['reference_feasible'] for i in arms[0]))
                contrasts.append(out)
                if stage!='A1' or (left,right)!=('A3','A0'):group.append(out)
            highest=0
            for idx,r in enumerate(sorted(group,key=lambda r:r['p'])):
                highest=max(highest,min(1,(len(group)-idx)*r['p']));r['holm_p']=highest
    return sorted(cells,key=lambda s:(list(DESIGN).index(s['stage']),s['arm'])),contrasts


def render(cells, path):
    import matplotlib
    matplotlib.use('Agg')
    matplotlib.rcParams.update({'font.family':'STIXGeneral','mathtext.fontset':'stix','pdf.fonttype':42})
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    b=[s for s in cells if s['stage']=='B']
    x=list(range(5));fig,ax=plt.subplots(1,2,figsize=(7.1,2.55),layout='constrained')
    ax[0].plot(x,[s['semantic']/s['n'] for s in b],'-o',label='Semantic',color='#176075')
    ax[0].plot(x,[s['strict']/s['n'] for s in b],'--s',label='Strict',color='#a45a30')
    ax[0].set_ylim(-.02,1.04);ax[0].yaxis.set_major_formatter(PercentFormatter(1));ax[0].set_ylabel('Accuracy');ax[0].legend(fontsize=8)
    ax[1].plot(x,[s['mean_e2e_tokens']/1000 for s in b],'-D',color='#176075');ax[1].set_ylabel('Mean end-to-end tokens (thousands)')
    ax[1].set_yticks([6, 8, 10, 12, 14])
    ax[1].set_ylim(5.7, 14.3)
    for a in ax:
        a.set_xticks(x,['Meta','300','600','1,200','2,400']);a.set_xlabel('Initial preview budget (proxy tokens)');a.grid(axis='y',alpha=.2)
    fig.savefig(path, metadata={'CreationDate': None, 'ModDate': None});plt.close(fig)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--out',type=Path,required=True)
    a=parser.parse_args();rows=project(a.root);cells,contrasts=tables(rows);a.out.mkdir(exist_ok=True,parents=True)
    dump_csv(a.out/'outcomes.csv',rows);dump_csv(a.out/'cells.csv',cells);dump_csv(a.out/'contrasts.csv',contrasts)
    counts=Counter((r['stage'],r['arm'],r['failure_reason'],r['sufficient_read']) for r in rows)
    dump_csv(a.out/'error_counts.csv',[dict(stage=s,arm=arm,terminal=cls,sufficient_read=ev,n=n) for (s,arm,cls,ev),n in sorted(counts.items())])
    render(cells,a.out/'budget-response.pdf')
    print(json.dumps(dict(status='PASS',trajectories=len(rows),cells=len(cells),paired_rows=len(contrasts),model_calls=0)))


if __name__=='__main__':main()
