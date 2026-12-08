"""Inference worker. Only the public registry, frozen snapshots and cached model observations enter it."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import closing
import json
import sqlite3
import time

from qtm.common import ROOT, load, encode, sha
from qtm.runner import lines
from qtm.api import Paused
from qtm_v2.agent import trajectory
from qtm_v2.feedback import summary_messages, render_summary
from qtm_v2.transport import FLASH, body
from recovery.wire import send
from recovery.circuit import CircuitOpen

PUBLIC=ROOT/"results/packet_1/public_tasks.jsonl"
SOURCE=ROOT/"state/formal_snapshots"
QUEUE=ROOT/"results/formal_build/queue.jsonl"


def snapshot(task):
    snap=load(SOURCE/(task["instance"]+".json"))
    if sha(encode(snap))!=task["snapshot_hash"]:raise Paused("Formal public snapshot hash mismatch")
    return snap


def readonly(ledger):
    db=sqlite3.connect(ledger.path.as_uri()+"?mode=ro",uri=True,timeout=60)
    db.row_factory=sqlite3.Row
    return closing(db)


def result_for(ledger,tag):
    with readonly(ledger) as db:
        row=db.execute("SELECT result FROM jobs WHERE tag=?",(tag,)).fetchone()
    if not row or not row[0]:raise Paused("Missing dependency "+tag)
    return json.loads(row[0])


def reply_for(ledger,tag):
    with readonly(ledger) as db:
        row=db.execute("SELECT q.body,a.response,a.started,a.ended,a.cash FROM requests q JOIN attempts a ON q.tag=a.tag WHERE a.tag=? AND a.status='ok'",(tag,)).fetchone()
    if not row:raise Paused("Missing archived reply "+tag)
    return json.loads(row[0]),json.loads(row[1]),row[2],row[3],row[4]


def dependency(job):
    b=job["binding"]
    return f"formal/{b}/{job['instance']}/{b}"


def execute(job,task,summary,send_request):
    snap=snapshot(task)
    if job["kind"]=="summary":
        msgs=summary_messages(snap,task["question"] if job["binding"]=="early" else None)
        resp=send_request(job["tag"],body(FLASH,msgs,None,1000));c=resp["choices"][0]
        raw=c["message"].get("content") or ""
        return dict(instance=job["instance"],binding=job["binding"],raw=raw,raw_hash=sha(raw),id=resp["id"],
                    usage=resp["usage"],finish_reason=c["finish_reason"],**render_summary(snap,raw))
    def step(n,msgs,tools):
        return send_request(job["tag"]+"/"+str(n),body(job["model"],msgs,tools,512))
    result=trajectory(snap,task["question"],job["arm"],summary,step)
    return dict(result, tag=job["tag"], stage=job["stage"], model=job["model"], instance=job["instance"],
                arm=job["arm"],binding=job["binding"],snapshot_hash=task["snapshot_hash"],
                summary_id=summary["id"] if summary else None)


def work(ledger,job,task):
    summary=result_for(ledger,dependency(job)) if job["arm"] in ("S0","S+","S+Verify") else None
    record=execute(job,task,summary,lambda tag,req:send(ledger,tag,req))
    with ledger.tx() as db:
        db.execute("UPDATE jobs SET result=? WHERE tag=? AND result IS NULL",(encode(record),job["tag"]))


def batch(ledger,stage):
    while True:
        ledger.recover()
        try:
            return _batch(ledger,stage)
        except CircuitOpen:
            # All pool workers drain before any recovery probe or resumed job.
            continue


def _batch(ledger,stage):
    tasks={t["instance"]:t for t in lines(PUBLIC)}
    queue=[j for j in lines(QUEUE) if j["stage"]==stage]
    with readonly(ledger) as db:
        done={r[0] for r in db.execute("SELECT tag FROM jobs WHERE kind=? AND result IS NOT NULL",("formal-"+stage,))}
    remaining=iter(j for j in queue if j["tag"] not in done)
    limit=ledger.workers()
    with ThreadPoolExecutor(max_workers=8) as pool:
        pending=set()
        while True:
            while len(pending)<limit:
                job=next(remaining,None)
                if job is None:break
                pending.add(pool.submit(work,ledger,job,tasks[job["instance"]]))
            if not pending:break
            ready,pending=wait(pending,return_when=FIRST_COMPLETED)
            for f in ready:f.result()
            with readonly(ledger) as db:
                limited=db.execute("SELECT count(*) FROM attempts WHERE detail='HTTP 429' AND started>?",(time.time()-30,)).fetchone()[0]
            limit=min(ledger.workers(),max(1,limit//2) if limited else limit+1)
            if not limit:raise CircuitOpen()
