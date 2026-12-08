"""Explicit opt-in fresh provider execution. Defaults to no paid action."""
import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
import tempfile
from reproduce import ROOT,restore,read,hashfile

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    options=parser.add_mutually_exclusive_group(required=True)
    options.add_argument('--execute',action='store_true',help='Enable provider calls using your own API credential.')
    options.add_argument('--dry-run',action='store_true',help='Simulate provider replies for an offline wiring check.')
    parser.add_argument('--budget-usd',required=True,type=Decimal)
    parser.add_argument('--max-jobs',type=int)
    a=parser.parse_args()
    if not a.budget_usd.is_finite() or a.budget_usd<=0 or a.max_jobs is not None and a.max_jobs<1:parser.error('Positive budget and job limit required')
    if a.execute and not os.environ.get('DEEPSEEK_API_KEY'):parser.error('Set your own DEEPSEEK_API_KEY')
    os.umask(0o077)
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    import fcntl
    lock=(out/'controller.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    cfg={'mode':'live' if a.execute else 'dry','budget_nusd':int(a.budget_usd*10**9),'inputs':hashfile(ROOT/'evidence/frozen.zip')}
    where=out/'run.json'
    if where.exists() and json.loads(where.read_text())!=cfg:raise ValueError('Existing run has another budget, mode or input archive')
    where.write_text(json.dumps(cfg))
    with tempfile.TemporaryDirectory() as td:
        w=restore(Path(td).resolve());sys.path.insert(0,str(w))
        from qtm_v2.transport import Ledger,send
        from formal.runtime import execute,dependency
        from qtm.common import encode
        from qtm_v2.scoring import score
        tasks={r['instance']:r for r in read(w/'results/packet_1/public_tasks.jsonl')}
        gold={r['instance']:r['value'] for r in read(w/'private/formal/oracles.jsonl')}
        queue=read(w/'results/formal_build/queue.jsonl')
        book=Ledger(out/'account',cfg['budget_nusd']);book.check_restart()
        def mock(tag,req):
            return {'id':'mock-'+tag,'choices':[{'message':{'role':'assistant','content':'{"answer":0}'},'finish_reason':'stop'}],
                    'usage':{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0,'prompt_cache_hit_tokens':0,'prompt_cache_miss_tokens':0}}
        emit=(lambda t,r:send(book,t,r)) if a.execute else mock
        ordered=[]
        for st in ('late','1A','early','1B','1C','1D','2A'):
            ordered.extend(j for j in queue if j['stage']==st)
        processed=0
        for pos,j in enumerate(ordered):
            with book.tx() as db:
                if db.execute('SELECT 1 FROM jobs WHERE tag=? AND result IS NOT NULL',(j['tag'],)).fetchone():continue
                summary=None
                if j['arm'] in ('S0','S+','S+Verify'):
                    summary=json.loads(db.execute('SELECT result FROM jobs WHERE tag=?',(dependency(j),)).fetchone()[0])
            outrow=execute(j,tasks[j['instance']],summary,emit)
            if j['kind']!='summary':outrow.update(score(outrow['final'],gold[j['instance']],outrow['terminal']))
            with book.tx() as db:db.execute('INSERT OR REPLACE INTO jobs VALUES(?,?,?,?)',(j['tag'],j['stage'],pos,encode(outrow)))
            processed+=1
            if processed==a.max_jobs:break
        print(json.dumps({'new_jobs':processed,'account':book.account(),'mock':a.dry_run}))
if __name__=='__main__':main()
