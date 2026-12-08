"""Formal-only recovery policy. Attempts are immutable after settlement."""
import json
import time
from qtm.api import Paused
from qtm.common import ROOT, encode, sha, load
from qtm_v2.transport import Ledger, upper
from .integrity import SEAL, digest

UNKNOWN_CAP = 500_000_000
MAX_ATTEMPTS = 3
INCIDENT = ROOT/"results/packet_1/hold-2517/checkpoint.json"


def stop(db, reason):
    db.execute("INSERT OR IGNORE INTO control VALUES('paused',?)",(reason,))
    db.commit()
    raise Paused(db.execute("SELECT value FROM control WHERE name='paused'").fetchone()[0])


def balances(db):
    return db.execute("""SELECT COALESCE(SUM(cash),0),
        COALESCE(SUM(CASE WHEN status='inflight' THEN reserved ELSE 0 END),0),
        COALESCE(SUM(CASE WHEN status!='inflight' AND cash IS NULL THEN reserved ELSE 0 END),0)
        FROM attempts""").fetchone()


def infrastructure_gate(db, tag):
    if balances(db)[2] > UNKNOWN_CAP:
        return "Unresolved upper bounds exceed USD 0.50"
    recent=db.execute("SELECT status FROM attempts WHERE ended IS NOT NULL ORDER BY ended DESC,seq DESC LIMIT 5").fetchall()
    if len(recent)==5 and all(r[0] in ("infra","unknown") for r in recent):
        return "Five consecutive infrastructure failures"
    n=db.execute("SELECT COUNT(*) FROM attempts WHERE tag=?",(tag,)).fetchone()[0]
    if n>=MAX_ATTEMPTS:
        return "Infrastructure retry budget exhausted: "+tag


class RecoveryLedger(Ledger):
    def check_restart(self):
        # Called only while the controller owns its exclusive process lock.
        incident=load(INCIDENT)
        version=digest(SEAL)
        with self.tx() as db:
            old=db.execute("SELECT value FROM control WHERE name='recovery_2517'").fetchone()
            blocked=db.execute("SELECT value FROM control WHERE name='paused'").fetchone()
            if old and old[0]!=version:
                raise Paused("Recovery authorization seal changed")
            if not old:
                entry=incident["detail"]
                record=db.execute("SELECT tag,body_hash,status,detail,reserved,cash,response FROM attempts WHERE seq=?",(entry["seq"],)).fetchone()
                expected=(entry["tag"],entry["body_hash"],"unknown","ConnectionResetError",entry["reserved"],None,None)
                if not blocked or blocked[0]!=incident["cause"] or not record or tuple(record)!=expected:
                    raise Paused("Initial recovery checkpoint does not match incident")
                account=incident["valuation"]
                if tuple(balances(db))!=tuple(account[k] for k in ("spent_nusd","inflight_nusd","unresolved_nusd")):
                    raise Paused("Initial checkpoint balance changed")
                db.execute("INSERT INTO control VALUES('recovery_2517',?)",(version,))
                db.execute("DELETE FROM control WHERE name='paused' AND value=?",(incident["cause"],))
            elif blocked:
                raise Paused(blocked[0])
            stranded=db.execute("SELECT seq,tag FROM attempts WHERE status='inflight' ORDER BY seq").fetchall()
            hold=None
            for seq,tag in stranded:
                db.execute("UPDATE attempts SET status='unknown',ended=?,detail='Controller interrupted before response persisted' WHERE seq=?",(time.time(),seq))
                hold=hold or infrastructure_gate(db,tag)
            if hold:stop(db,hold)

    def admission(self,db,tag):
        return True

    def after_network_failure(self,db,tag):
        why=infrastructure_gate(db,tag)
        if why:stop(db,why)

    def claim(self,tag,request):
        raw=encode(request)
        request_hash=sha(raw)
        reserve=upper(request)
        with self.tx() as db:
            saved=db.execute("SELECT body FROM requests WHERE tag=?",(tag,)).fetchone()
            if saved and saved[0]!=raw:stop(db,"Request bytes changed for "+tag)
            last=db.execute("SELECT status,response,body_hash FROM attempts WHERE tag=? ORDER BY seq DESC LIMIT 1",(tag,)).fetchone()
            if last and (not saved or last["body_hash"]!=request_hash):stop(db,"Request hash mismatch for "+tag)
            if last and last["status"]=="ok":return "cached",json.loads(last["response"])
            paused=db.execute("SELECT value FROM control WHERE name='paused'").fetchone()
            if paused:raise Paused(paused[0])
            if not self.admission(db,tag):return "wait",None
            if last and last["status"]=="inflight":return "wait",None
            if last and last["status"] not in ("unknown","infra"):stop(db,"Ineligible attempt for "+tag)
            n=db.execute("SELECT COUNT(*) FROM attempts WHERE tag=?",(tag,)).fetchone()[0]
            if n>=MAX_ATTEMPTS:stop(db,"Infrastructure retry budget exhausted: "+tag)
            spent,pending,unresolved=balances(db)
            if unresolved>UNKNOWN_CAP:stop(db,"Unresolved upper bounds exceed USD 0.50")
            if spent+pending+unresolved+reserve>self.cap:
                if pending:return "wait",None
                stop(db,"USD hard limit: next reservation cannot fit")
            db.execute("INSERT OR IGNORE INTO requests VALUES(?,?,?)",(tag,raw,request["model"]))
            seq=db.execute("INSERT INTO attempts(tag,body_hash,started,reserved,status) VALUES(?,?,?,?, 'inflight')",
                           (tag,request_hash,time.time(),reserve)).lastrowid
            return "send",seq

    def settle(self,seq,status,detail,response=None,cash=None,hold=None):
        if status not in ("unknown","infra"):
            # Reuse frozen success identity, deduplication, valuation and invalid-response checks.
            return super().settle(seq,status,detail,response,cash,hold)
        with self.tx() as db:
            row=db.execute("SELECT tag,status FROM attempts WHERE seq=?",(seq,)).fetchone()
            if not row or row["status"]!="inflight":raise Paused("Attempt already settled")
            if response is not None or (status=="unknown" and cash is not None) or (status=="infra" and cash!=0):
                raise Paused("Inconsistent infrastructure settlement")
            db.execute("UPDATE attempts SET ended=?,status=?,detail=?,cash=? WHERE seq=?",(time.time(),status,detail,cash,seq))
            if hold:stop(db,hold)
            self.after_network_failure(db,row["tag"])


def verify_accounting(ledger, account):
    """Independently sum event exposure, require one success per retried logical request at stage gates."""
    with ledger.tx() as db:
        settled,pending,uncertain=balances(db)
        failures=db.execute("""SELECT seq,tag,body_hash,reserved,detail FROM attempts
                               WHERE status='unknown' ORDER BY seq""").fetchall()
        missing=db.execute("""SELECT a.tag FROM attempts a WHERE a.tag NOT LIKE 'health/%' AND a.status IN ('unknown','infra')
            AND NOT EXISTS(SELECT 1 FROM attempts b WHERE b.tag=a.tag AND b.status='ok') LIMIT 1""").fetchone()
        invalid=db.execute("SELECT 1 FROM attempts WHERE cash IS NULL AND status!='unknown' LIMIT 1").fetchone()
        duplicate=db.execute("SELECT tag FROM attempts GROUP BY tag HAVING COUNT(*)>3 OR COUNT(DISTINCT body_hash)!=1 OR SUM(status='ok')>1 LIMIT 1").fetchone()
    if missing or invalid or duplicate or pending or uncertain>UNKNOWN_CAP or settled+uncertain>ledger.cap:
        raise Paused("Stage billing/retry reconciliation failed")
    if (settled,pending,uncertain)!=tuple(account[k] for k in ("spent_nusd","inflight_nusd","unresolved_nusd")):
        raise Paused("Stage accounting snapshot changed")
    return [dict(r) for r in failures]
