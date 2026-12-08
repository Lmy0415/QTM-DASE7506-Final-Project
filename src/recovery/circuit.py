"""Durable circuit state. Every transition and admission occurs under the ledger write lock."""
import json
import time
from qtm.api import Paused
from qtm.common import ROOT, encode, load
from qtm_v2.transport import body, FLASH
from .integrity import digest
from .ledger import RecoveryLedger, balances, stop, UNKNOWN_CAP, MAX_ATTEMPTS

DELAYS=(60,120,300)
SEAL=ROOT/"results/recovery_v2/authorization.json"
CHECKPOINT=ROOT/"results/packet_1/hold-2567/checkpoint.json"


class CircuitOpen(Exception):
    pass


def event(db,name,**data):
    db.execute("INSERT INTO breaker_events(stamp,name,data) VALUES(?,?,?)",(time.time(),name,encode(data)))


def state(db):
    return db.execute("SELECT * FROM breaker WHERE id=1").fetchone()


def health_tag(s):
    return f"health/v2/{s['round_no']}/{s['passes']+1}/{s['model']}"


def next_round(db,why,model):
    n=state(db)["round_no"]+1
    if n>len(DELAYS):
        event(db,"exhausted",reason=why)
        stop(db,"Three automatic recovery rounds exhausted")
    when=time.time()+DELAYS[n-1]
    db.execute("UPDATE breaker SET mode='open',round_no=?,due=?,passes=0,workers=0,model=? WHERE id=1",(n,when,model))
    event(db,"open",round=n,delay=DELAYS[n-1],reason=why,model=model)


class CircuitLedger(RecoveryLedger):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        with self.tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS breaker(id INTEGER PRIMARY KEY,mode TEXT,round_no INTEGER,
                        due REAL,passes INTEGER,workers INTEGER,stable_after REAL,model TEXT,seal TEXT)""")
            db.execute("CREATE TABLE IF NOT EXISTS breaker_events(id INTEGER PRIMARY KEY,stamp REAL,name TEXT,data TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS network_attempts(seq INTEGER PRIMARY KEY,trace TEXT)")
            db.execute("CREATE INDEX IF NOT EXISTS by_end_recovery ON attempts(ended)")

    def check_restart(self):
        with self.tx() as db:
            version=digest(SEAL)
            old=state(db)
            p=db.execute("SELECT value FROM control WHERE name='paused'").fetchone()
            if not old:
                cp=load(CHECKPOINT); ac=cp["account"]
                if not p or p[0]!=cp["reason"] or tuple(balances(db))!=tuple(ac[k] for k in ("spent_nusd","inflight_nusd","unresolved_nusd")):
                    raise Paused("Checkpoint accounting integrity mismatch")
                if (db.execute("SELECT MAX(seq) FROM attempts").fetchone()[0]!=2567 or
                    db.execute("SELECT COUNT(result) FROM jobs WHERE kind='formal-1A'").fetchone()[0]!=624 or
                    db.execute("SELECT COUNT(result) FROM jobs WHERE kind='formal-late'").fetchone()[0]!=180):
                    raise Paused("Initial job inventory mismatch")
                db.execute("INSERT INTO breaker VALUES(1,'normal',0,0,0,8,0,?,?)",(FLASH,version))
                db.execute("DELETE FROM control WHERE name='paused' AND value=?",(cp["reason"],))
                next_round(db,"PI release of incident 2567",FLASH)
            elif old["seal"]!=version:raise Paused("Circuit seal changed")
            elif p:raise Paused(p[0])
            stranded=db.execute("SELECT seq,tag FROM attempts WHERE status='inflight' ORDER BY seq").fetchall()
            # The caller owns the exclusive controller lock. Unpersisted replies retain the full reserve.
            for seq,tag in stranded:
                db.execute("UPDATE attempts SET status='unknown',ended=?,detail='Controller interrupted before persistence' WHERE seq=?",(time.time(),seq))
                event(db,"orphan",seq=seq,tag=tag)
            for seq,tag in stranded:self.after_network_failure(db,tag)

    def admission(self,db,tag):
        s=state(db)
        if not s:raise Paused("Uninitialized circuit")
        if s["mode"]=="open":
            if tag!=health_tag(s) or time.time()<s["due"]:raise CircuitOpen()
        elif tag.startswith("health/"):raise Paused("Unexpected health probe")
        else:
            cap=self.capacity(db)
            active=db.execute("SELECT COUNT(*) FROM attempts WHERE status='inflight'").fetchone()[0]
            if active>=cap:return False
        return True

    def capacity(self,db):
        s=state(db)
        if s["mode"]!="ramp":return s["workers"]
        count=db.execute("SELECT COUNT(*) FROM attempts WHERE status='ok' AND ended>? AND tag LIKE 'formal/%'",(s["stable_after"],)).fetchone()[0]
        n=(1,2,4,8)[min(3,count//8)]
        if n!=s["workers"]:
            db.execute("UPDATE breaker SET workers=?,mode=? WHERE id=1",(n,"normal" if n==8 else "ramp"))
            event(db,"capacity",workers=n,consecutive_successes=count)
        return n

    def workers(self):
        with self.tx() as db:return self.capacity(db)

    def after_network_failure(self,db,tag):
        if balances(db)[2]>UNKNOWN_CAP:stop(db,"Unresolved upper bounds exceed USD 0.50")
        n=db.execute("SELECT COUNT(*) FROM attempts WHERE tag=?",(tag,)).fetchone()[0]
        if n>=MAX_ATTEMPTS:stop(db,"Infrastructure retry budget exhausted: "+tag)
        s=state(db)
        if s["mode"]=="open":return
        recent=db.execute("""SELECT status FROM attempts WHERE ended>? AND tag LIKE 'formal/%'
                              ORDER BY ended DESC,seq DESC LIMIT 5""",(s["due"],)).fetchall()
        if len(recent)==5 and all(r[0] in ("unknown","infra") for r in recent):
            model=db.execute("SELECT model FROM requests WHERE tag=?",(tag,)).fetchone()[0]
            next_round(db,"Five consecutive infrastructure failures",model)
        elif s["mode"]=="ramp":
            db.execute("UPDATE breaker SET stable_after=?,workers=1 WHERE id=1",(time.time(),))
            event(db,"ramp_reset",workers=1)

    def resolve_probe(self):
        with self.tx() as db:
            p=db.execute("SELECT value FROM control WHERE name='paused'").fetchone()
            if p:raise Paused(p[0])
            s=state(db)
            if s["mode"]!="open":return False
            tag=health_tag(s)
            a=db.execute("SELECT seq,status FROM attempts WHERE tag=? ORDER BY seq DESC LIMIT 1",(tag,)).fetchone()
            if not a:return True
            if a["status"]=="inflight":raise Paused("Health attempt still in flight under exclusive controller")
            if a["status"]=="ok":
                passes=s["passes"]+1
                event(db,"health_ok",seq=a["seq"],round=s["round_no"],passes=passes)
                if passes==3:
                    now=time.time()
                    db.execute("UPDATE breaker SET mode='ramp',passes=3,workers=1,stable_after=?,due=? WHERE id=1",(now,now))
                    event(db,"resumed",workers=1,round=s["round_no"])
                else:db.execute("UPDATE breaker SET passes=? WHERE id=1",(passes,))
            else:
                next_round(db,"Unsuccessful health attempt "+str(a["seq"]),s["model"])
            return True

    def verify_tariff(self,verify,model):
        from .network import exception_chain
        from http.client import HTTPException
        while True:
            self.recover()
            try:
                return verify("2a")
            except (OSError,HTTPException) as exc:
                with self.tx() as db:
                    event(db,"tariff_network_error",cash_nusd=0,exception_chain=exception_chain(exc))
                    next_round(db,"Official tariff retrieval unavailable",model)

    def recover(self):
        from .wire import one_attempt
        while self.resolve_probe():
            with self.tx() as db:s=dict(state(db))
            if s["mode"]!="open":continue
            delay=s["due"]-time.time()
            if delay>0:
                time.sleep(min(30,delay));continue
            check_body=body(s["model"],[{"role":"user","content":"Reply with the digit 1."}],None,8)
            # Exactly one physical attempt per slot. A failed slot advances the recovery round.
            one_attempt(self,health_tag(s),check_body)
