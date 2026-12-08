"""Optional POSIX follow-up generation with the evaluator's own key and explicit budget."""
import argparse
import fcntl
import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
import sys
import tempfile
from reproduce import ROOT, restore


def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run',action='store_true')
    mode.add_argument('--execute',action='store_true')
    p.add_argument('--budget-usd',type=Decimal,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--max-jobs',type=int,default=360)
    a=p.parse_args()
    if not a.budget_usd.is_finite() or a.budget_usd<=0 or a.max_jobs<1:p.error('Positive budget and job count required')
    if a.execute and not os.environ.get('DEEPSEEK_API_KEY'):p.error('Set your own DEEPSEEK_API_KEY')
    os.umask(0o077)
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    ext=ROOT/'reproduction/extension'
    schedule=ext/'queue_manifest.json'
    jobs=json.loads(schedule.read_text())
    if len(jobs)!=360 or len({j['tag'] for j in jobs})!=360:raise ValueError('Invalid schedule')
    with (out/'controller.lock').open('a') as lock,tempfile.TemporaryDirectory() as work:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        w=restore(Path(work).resolve());sys.path.insert(0,str(w))
        from qtm.common import sha,encode,jsonfile,load
        from qtm.feedback import raw
        from qtm_v2.transport import FLASH,Ledger,body,send
        from reproduction.extension.executor import trajectory
        from reproduction.extension.interface import metadata,preview
        cfg=dict(budget_nusd=int(a.budget_usd*10**9),mode='live' if a.execute else 'dry',queue_sha256=hashlib.sha256(schedule.read_bytes()).hexdigest())
        config=out/'run.json'
        if config.exists() and load(config)!=cfg:raise ValueError('The previous run uses different settings')
        jsonfile(config,cfg)
        book=Ledger(out/'account',cfg['budget_nusd']);book.check_restart()
        tasks={t['instance']:t for t in load(ext/'task_manifest.json')}
        def reply(tag,req):
            if a.execute:return send(book,tag,req)
            return dict(id='mock-'+tag,choices=[dict(finish_reason='stop',message=dict(role='assistant',content='{"answer":0}'))],
                        usage=dict(prompt_tokens=0,completion_tokens=0,total_tokens=0))
        processed=0
        for pos,j in enumerate(jobs):
            with book.tx() as db:
                if db.execute('SELECT 1 FROM jobs WHERE tag=? AND result IS NOT NULL',(j['tag'],)).fetchone():continue
            snap=load(w/'state/formal_snapshots'/(j['instance']+'.json'));task=tasks[j['instance']]
            if sha(encode(snap))!=task['snapshot_hash']:raise ValueError('Snapshot mismatch')
            cap=j['cap']
            initial=raw(snap) if cap=='raw' else metadata(snap) if cap=='0' else preview(snap,int(cap))[0]
            if sha(initial)!=j['initial_hash']:raise ValueError('Initial feedback mismatch')
            def step(n,m,t):return reply(j['tag']+'/'+str(n),body(FLASH,m,t,512))
            r=trajectory(snap,task['question'],j['level'],initial,step)
            with book.tx() as db:db.execute('INSERT OR REPLACE INTO jobs VALUES (?,?,?,?)',(j['tag'],j['stage'],pos,encode(r)))
            processed+=1
            if processed>=a.max_jobs:break
        print(json.dumps(dict(new_jobs=processed,mock=a.dry_run,account=book.account())))

if __name__=='__main__':
    main()
