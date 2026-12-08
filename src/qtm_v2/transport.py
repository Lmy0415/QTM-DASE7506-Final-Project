"""Stage-wide durable account. Monetary quantities use integer nano-USD."""
import datetime as dt
import http.client
import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.request
from qtm.api import Journal, Paused, URL, tls_context
from qtm.common import ROOT,encode,sha

FLASH="deepseek-flash"
PRO="deepseek-v4-pro"
PEAK={FLASH:(6,300,1200),PRO:(44,1320,3960)}
CAP=25_000_000_000
STATE=ROOT/"state/v22"


def prices(model,stamp):
    date=dt.datetime.fromtimestamp(stamp,dt.timezone.utc)
    peak=date.weekday()<5 and (1<=date.hour<4 or 6<=date.hour<10)
    return tuple(v if peak else v//2 for v in PEAK[model])


def value(model,response):
    u=response["usage"]
    keys=("prompt_cache_hit_tokens","prompt_cache_miss_tokens","completion_tokens")
    counts=[u[k] for k in keys]
    if any(type(x) is not int or x<0 for x in counts) or sum(counts[:2])!=u["prompt_tokens"] or sum(counts)!=u["total_tokens"]:
        raise ValueError("usage reconciliation")
    return sum(n*p for n,p in zip(counts,prices(model,response["created"])))


def body(model,messages,tools,maximum):
    if model not in PEAK or not 0<maximum<=1000:raise ValueError("request outside protocol")
    result=dict(model=model,messages=messages,thinking={"type":"disabled"},temperature=1,stream=False,max_tokens=maximum)
    if tools:
        if any(t["type"]!="function" for t in tools):raise ValueError("local function tools only")
        result["tools"]=tools
    return result


def upper(request):
    # Token count bounded conservatively by UTF-8 body bytes plus provider framing.
    model=request["model"]
    return ((len(encode(request).encode())+4096+128*len(request["messages"]))*PEAK[model][1]
            +request["max_tokens"]*PEAK[model][2])


class Ledger(Journal):
    def __init__(self,root=STATE,cap=CAP):
        super().__init__(root)
        self.cap=cap
        with self.tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS requests(tag TEXT PRIMARY KEY,body TEXT,model TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS profiles(model TEXT PRIMARY KEY,alias TEXT,fingerprint TEXT)")
            db.execute("CREATE INDEX IF NOT EXISTS by_tag ON attempts(tag)")
            db.execute("CREATE TABLE IF NOT EXISTS response_ids(id TEXT PRIMARY KEY,tag TEXT UNIQUE)")

    def claim(self,tag,request):
        raw=encode(request);digest=sha(raw);reserve=upper(request)
        with self.tx() as db:
            last=db.execute("SELECT * FROM attempts WHERE tag=? ORDER BY seq DESC LIMIT 1",(tag,)).fetchone()
            if last and digest!=last["body_hash"]:raise Paused("body hash mismatch: "+tag)
            if last and last["status"]=="ok":return "cached",json.loads(last["response"])
            paused=db.execute("SELECT value FROM control WHERE name='paused'").fetchone()
            if paused:raise Paused(paused[0])
            if last and last["status"] in ("unknown","invalid","inflight"):
                raise Paused("unresolved request: "+tag)
            count=db.execute("SELECT count(*) FROM attempts WHERE tag=?",(tag,)).fetchone()[0]
            if count>=3 or last and last["status"]=="rejected":raise Paused("request retry limit or rejection: "+tag)
            exposure,active=db.execute("SELECT COALESCE(SUM(COALESCE(cash,reserved)),0),COUNT(CASE WHEN status='inflight' THEN 1 END) FROM attempts").fetchone()
            if exposure+reserve>self.cap:
                if active:return "wait",None
                db.execute("INSERT OR REPLACE INTO control VALUES('paused','USD hard limit: next reservation cannot fit')")
                db.commit();raise Paused("USD hard limit: next reservation cannot fit")
            db.execute("INSERT OR IGNORE INTO requests VALUES(?,?,?)",(tag,raw,request["model"]))
            seq=db.execute("INSERT INTO attempts(tag,body_hash,started,reserved,status) VALUES(?,?,?,?, 'inflight')",
                           (tag,digest,time.time(),reserve)).lastrowid
            return "send",seq

    def settle(self,seq,status,detail,response=None,cash=None,hold=None):
        with self.tx() as db:
            a=db.execute("SELECT * FROM attempts WHERE seq=?",(seq,)).fetchone()
            if not a or a["status"]!="inflight":raise Paused("attempt already settled")
            if response is not None and status=="ok":
                model=db.execute("SELECT model FROM requests WHERE tag=?",(a["tag"],)).fetchone()[0]
                identity=(response["model"],response.get("system_fingerprint"))
                prof=db.execute("SELECT alias,fingerprint FROM profiles WHERE model=?",(model,)).fetchone()
                if not identity[1] or identity[0]!=model or prof and tuple(prof)!=identity:
                    hold="provider identity drift"
                if db.execute("SELECT 1 FROM response_ids WHERE id=?",(response["id"],)).fetchone():
                    hold="duplicate provider response ID"
                else:db.execute("INSERT INTO response_ids VALUES(?,?)",(response["id"],a["tag"]))
                db.execute("INSERT OR IGNORE INTO profiles VALUES(?,?,?)",(model,*identity))
                if cash>a["reserved"]:hold="usage exceeded reservation"
            db.execute("UPDATE attempts SET ended=?,status=?,detail=?,response=?,cash=? WHERE seq=?",
                       (time.time(),status,detail,encode(response) if response is not None else None,cash,seq))
            if status in ("unknown","invalid"):hold=hold or "unresolved billing or response"
            recent=[r[0] for r in db.execute("SELECT status FROM attempts WHERE ended IS NOT NULL ORDER BY ended DESC LIMIT 5")]
            if recent==["infra"]*5:hold="five consecutive infrastructure failures"
            if hold:db.execute("INSERT OR REPLACE INTO control VALUES('paused',?)",(hold,))
        if hold:raise Paused(hold)

    def check_restart(self):
        with self.tx() as db:
            row=db.execute("SELECT tag FROM attempts WHERE status='inflight' LIMIT 1").fetchone()
            if row:raise Paused("unreconciled in-flight attempt from earlier process: "+row[0])
            paused=db.execute("SELECT value FROM control WHERE name='paused'").fetchone()
            if paused:raise Paused(paused[0])

    def account(self):
        with self.tx() as db:
            spent,pending,unknown=db.execute("""SELECT COALESCE(SUM(cash),0),
                COALESCE(SUM(CASE WHEN status='inflight' THEN reserved ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN status!='inflight' AND cash IS NULL THEN reserved ELSE 0 END),0) FROM attempts""").fetchone()
        return dict(spent_nusd=spent,inflight_nusd=pending,unresolved_nusd=unknown,cap_nusd=self.cap)


def credential():
    if not os.environ.get("DEEPSEEK_API_KEY"):raise Paused("DEEPSEEK_API_KEY absent")
    return os.environ["DEEPSEEK_API_KEY"]


def send(ledger,tag,request):
    key=credential()
    ctx=tls_context()
    for attempt in range(3):
        while True:
            mode,x=ledger.claim(tag,request)
            if mode=="cached":return x
            if mode=="send":break
            time.sleep(.15)
        req=urllib.request.Request(URL,data=encode(request).encode(),headers={"Content-Type":"application/json","Authorization":"Bearer "+key})
        delay=2**attempt
        try:
            with urllib.request.urlopen(req,timeout=120,context=ctx) as r:
                raw=r.read()
        except urllib.error.HTTPError as e:
            # An explicit 429 rejects admission. A server error without usage has ambiguous billing.
            if e.code==429:
                retry_after=e.headers.get("Retry-After","0")
                if retry_after.isdigit():delay=max(delay,min(int(retry_after),60))
                ledger.settle(x,"infra","HTTP 429",cash=0)
            elif e.code>=500:ledger.settle(x,"unknown","HTTP "+str(e.code)+"; no billing confirmation")
            else:ledger.settle(x,"rejected","HTTP "+str(e.code),cash=0,hold="provider rejected request HTTP "+str(e.code))
        except urllib.error.URLError as e:
            if isinstance(e.reason,(socket.gaierror,ConnectionRefusedError,ssl.SSLCertVerificationError)):
                ledger.settle(x,"infra",type(e.reason).__name__+" before HTTP dispatch",cash=0)
            else:ledger.settle(x,"unknown",type(e.reason).__name__)
        except (OSError,http.client.HTTPException) as e:
            ledger.settle(x,"unknown",type(e).__name__)
        else:
            data=None;charge=None
            try:
                data=json.loads(raw);charge=value(request["model"],data)
                m=data["choices"][0]["message"]
                if not data["id"] or m.get("reasoning_content") or (data["usage"].get("completion_tokens_details") or {}).get("reasoning_tokens",0):
                    raise ValueError("missing ID or unexpected thinking output")
            except (ValueError,KeyError,TypeError,IndexError) as e:
                if isinstance(data,dict):
                    for c in data.get("choices",[]):c.get("message",{}).pop("reasoning_content",None)
                ledger.settle(x,"invalid",type(e).__name__,data,charge)
            ledger.settle(x,"ok","",data,charge)
            return data
        if attempt<2:time.sleep(delay)
    raise Paused("three confirmed infrastructure failures on "+tag)
