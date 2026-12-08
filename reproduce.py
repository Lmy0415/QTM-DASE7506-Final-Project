"""Offline course entry point. No provider transport is invoked in either mode."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parent
STAGES=('1A','1B','1C','1D','2A')
def read(path):
    with path.open(encoding='utf-8') as f:
        return list(csv.DictReader(f)) if path.suffix=='.csv' else [json.loads(x) for x in f]
def require(ok,message):
    if not ok:raise ValueError(message)
def hashfile(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def restore(w):
    shutil.copytree(ROOT/'src',w,dirs_exist_ok=True)
    shutil.copytree(ROOT/'reproduction/methods',w,dirs_exist_ok=True)
    with ZipFile(ROOT/'evidence/frozen.zip') as z:
        for m in z.infolist():
            name=m.filename
            if name.startswith('snapshots/'):name='state/formal_'+name
            if name.startswith('labels/'):name='private/formal/'+name.split('/',1)[1]
            target=w/name
            require(w in target.resolve().parents,'Invalid archive path')
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(m) as src,target.open('wb') as dst:shutil.copyfileobj(src,dst)
    for dr,src in [('results/packet_1','results/flash'),('results/packet_2','results/pro'),('analysis/packet_3/m1','analysis/csop')]:
        shutil.copytree(ROOT/src,w/dr,dirs_exist_ok=True)
    (w/'reports/diagnostic_d1').mkdir(parents=True,exist_ok=True)
    (w/'paper').mkdir(exist_ok=True)
    return w
def replay(w):
    sys.path.insert(0,str(w))
    from qtm_v2.scoring import score
    from qtm_v2.feedback import render_summary
    from qtm.common import sha,encode
    gold={r['instance']:r['value'] for r in read(w/'private/formal/oracles.jsonl')}
    archived={(r['stage'],r['instance'],r['arm']):r for r in read(ROOT/'results/outcomes.csv')}
    cache={}; commitment={(r['instance'],r['binding']):r for r in read(ROOT/'results/summary_commitments.csv')}
    for binding in ('late','early'):
        for r in read(w/f'results/packet_1/stages/{binding}.jsonl'):
            i=r['instance'];expected=commitment[i,binding]
            require(sha(r['raw'])==r['raw_hash']==expected['raw_hash'] and sha(r['text'])==r['initial_hash']==expected['initial_hash'],i)
            snap=json.loads((w/'state/formal_snapshots'/(i+'.json')).read_text())
            require(render_summary(snap,r['raw'])['text']==r['text'],i+' summary replay')
            cache[r['id']]=r['total_tokens']
    seen=set();total=0
    for st in STAGES:
        d=w/'results'/('packet_2' if st=='2A' else 'packet_1')
        rows=read(d/'stages'/(st+'.jsonl'))
        for r in rows:
            key=(st,r['instance'],r['arm'])
            require(key not in seen,'Duplicate outcome');seen.add(key)
            prev=archived[key]
            scores=score(r['final'],gold[r['instance']],r['terminal'])
            for name,val in scores.items():require(r[name]==val,'Archived score '+str(key))
            for name in ('semantic_correct','strict_correct'):require(str(scores[name])==prev[name],str(key))
            nt=sum(t['usage']['total_tokens'] for t in r['trace'])+cache.get(r['summary_id'],0)
            require(nt==int(prev['e2e_tokens'])==r['e2e_tokens'],'Token reconciliation '+str(key))
            total+=nt
        with (d/'results.jsonl').open('a') as f:
            for r in rows:f.write(encode(r)+'\n')
    require(len(seen)==2160 and len(cache)==270,'Cardinality')
    return {'trajectories':len(seen),'summaries':len(cache),'standalone_tokens':total}
def allocation_table(w,out):
    """Render Table I from the archived study population and the live tool permissions."""
    from qtm.store import schemas
    def names(arm):return {t['function']['name'] for t in schemas(arm)}
    design=[('Full records','R0','R+'),('Schema and head/tail preview','T0','T+'),('Shared Flash summary','S0','S+'),('Schema, handles and examples','---','H')]
    for _,off,on in design:
        require((off=='---' or names(off)=={'calculate'}) and len(names(on))==5,'Interface mismatch')
    rows=[r'\begin{tabular}{@{}lcc@{}}',r'\toprule',r'Initial representation & Context only & Query access\\',r'\midrule']
    rows+=[' & '.join(v)+r'\\' for v in design]+[r'\midrule',r'Study & Families & Trajectories\\',r'\midrule']
    for st,title in zip(STAGES,['Main factorial study plus H','Question-aware summaries (S0, S+)','Opaque handles and no aggregation','Verification reminder (S+)','Pro (R0, R+, T+, S+, H)']):
        r=read(w/'results'/('packet_2' if st=='2A' else 'packet_1')/'stages'/(st+'.jsonl'))
        rows.append(f'{title} & {len({x["base"] for x in r})} & {len(r):,}'+r'\\')
    text='\n'.join(rows+[r'\bottomrule',r'\end{tabular}'])
    require(text in (ROOT/'paper/main.tex').read_text(),'Table I disagrees with manuscript')
    (out/'table-I.tex').write_text(text+'\n')

def start(args):
    begin=time.monotonic()
    audit=ROOT/'evidence/public_inputs.sha256'
    for line in audit.read_text().splitlines():
        h,n=line.split('  ',1);require(hashfile(ROOT/n)==h,'File hash: '+n)
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    if (out/'receipt.json').exists():(out/'receipt.json').unlink()
    with tempfile.TemporaryDirectory(prefix='qtm-replay-') as td:
        w=restore(Path(td).resolve()); guard=w/'guard';guard.mkdir()
        (guard/'sitecustomize.py').write_text("import sys\ndef deny(event,args):\n    if event in ('socket.connect','socket.getaddrinfo','socket.sendto'):raise RuntimeError('Offline replay disallows network access')\nsys.addaudithook(deny)\n")
        def deny(event,args):
            if event in ('socket.connect','socket.sendto','socket.getaddrinfo'):raise RuntimeError('Offline replay disallows network access')
        sys.addaudithook(deny)
        env={k:v for k,v in os.environ.items() if k not in ('DEEPSEEK_API_KEY','OPENAI_API_KEY','PYTHONHOME','PYTHONPATH')}
        env.update(PYTHONPATH=os.pathsep.join(map(str,(guard,w))),PYTHONDONTWRITEBYTECODE='1',MPLCONFIGDIR=str(w/'mpl'),OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1')
        checks=[]
        def run(label,*cmd):
            ts=time.monotonic()
            with (out/(label+'.txt')).open('w') as log:
                r=subprocess.run([sys.executable,'-B',*map(str,cmd)],cwd=w,env=env,stdout=log,stderr=subprocess.STDOUT)
            require(r.returncode==0,label+' failed (see '+str(out/(label+'.txt'))+')')
            checks.append(dict(check=label,seconds=round(time.monotonic()-ts,2)))
        metrics=replay(w)
        allocation_table(w,out)
        run('paired-statistics',ROOT/'reproduction/verify.py')
        run('table-II',w/'analysis/packet_3_1/paper_tables.py')
        require((w/'paper/cells.tex').read_bytes()==(ROOT/'paper/cells.tex').read_bytes(),'Table II disagrees')
        shutil.copyfile(w/'paper/cells.tex',out/'table-II.tex')
        if args.mode=='full':
            from formal.truth import python_truth,sql_truth
            from qtm.common import sha,encode
            specs={r['base']:r for r in read(w/'private/formal/task_spec.jsonl')}
            truths={r['instance']:r['value'] for r in read(w/'private/formal/oracles.jsonl')}
            registry=read(w/'results/packet_1/public_tasks.jsonl')
            arc=w/'archive/formal/snapshots.tar.gz';arc.parent.mkdir(parents=True)
            with tarfile.open(arc,'w:gz') as t:
                for r in registry:
                    name='state/formal_snapshots/'+r['instance']+'.json';snap=json.loads((w/name).read_text())
                    require(sha(encode(snap))==r['snapshot_hash'],'Snapshot digest')
                    tb={h['table']:h['rows'] for h in snap}; s=specs[r['base']]
                    require(sql_truth(tb,s)==python_truth(tb,s)==truths[r['instance']],'Dual truth mismatch')
                    t.add(w/name,arcname=name)
            metrics['dual_truth_snapshots']=len(registry)
            run('csop-refit',w/'analysis/packet_3/m1/evaluate.py')
            import pandas as pd
            fit=w/'analysis/packet_3/m1'
            for n in ('decisions','predictions','folds','features','summary','utility_intervals'):
                left=pd.read_csv(fit/(n+'.csv'));right=pd.read_csv(ROOT/'analysis/csop'/(n+'.csv'))
                pd.testing.assert_frame_equal(left,right,check_exact=n in ('decisions','folds'),rtol=2e-6,atol=2e-7)
            metrics['refit_action_matches']=len(pd.read_csv(fit/'decisions.csv'))
            for step in ('context_checks','coverage','policy','strict','behavior','visibility_pairs','independent'):
                run('d1-'+step,w/('analysis/diagnostic_d1/'+step+'.py'),*(['--compare'] if step=='independent' else []))
            for p in sorted((ROOT/'analysis/d1').glob('*.csv')):
                pd.testing.assert_frame_equal(pd.read_csv(p),pd.read_csv(w/'reports/diagnostic_d1'/p.name),check_exact=False,rtol=1e-8,atol=1e-9)
            shutil.copyfile(w/'reports/diagnostic_d1/independent_results.json',out/'d1-recheck.json')
            run('figures',w/'analysis/packet_3_1/figures.py','--output',out/'figures')
            run('policy-figure',w/'analysis/packet_3_2/figure4.py','--output',out/'figures')
            require(all((out/'figures'/(n+'.pdf')).stat().st_size>1000 for n in ('main','timing','boundary','policy')),'Missing regenerated figure')
            run('engineering',ROOT/'reproduction/test_portable.py',w)
            from reproduction.extension.replay import replay as replay_extension
            metrics.update(replay_extension(ROOT,w,out/'extension'))
            run('public-appendix', ROOT/'reproduction/appendix.py', '--output', out/'appendix')
            metrics['cross_stage_pairs'] = json.loads((out/'appendix/appendix-receipt.json').read_text())['matched_pairs']
        report=dict(mode=args.mode,status='PASS',python=platform.python_version(),platform=platform.system(),seconds=round(time.monotonic()-begin,2),model_calls=0,metrics=metrics,checks=checks)
        (out/'receipt.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=('quick','full'),nargs='?',default='quick');p.add_argument('--output',type=Path,default=Path('reproduced'));start(p.parse_args())
