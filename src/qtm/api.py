"""One fixed chat transport, durable per-attempt reservations and reply replay."""
import contextlib
import datetime as dt
import http.client
import json
import os
import socket
import ssl
from pathlib import Path
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from .common import ROOT, encode, save, sha

URL = "https://api.deepseek.com/chat/completions"
LIMIT = 3_000_000_000  # integer nano-USD
LOCK = threading.Lock()


class Paused(RuntimeError):
    pass


class ModelFailure(RuntimeError):
    pass


def rates(when):
    t = dt.datetime.fromtimestamp(when, dt.timezone.utc)
    # Packet 0 dates in December 2026 contain no Chinese public holidays.
    factor = 2 if t.weekday() < 5 and (1 <= t.hour < 4 or 6 <= t.hour < 10) else 1
    return (3 * factor, 150 * factor, 600 * factor)


def cost(usage, when):
    hit = usage["prompt_cache_hit_tokens"]
    miss = usage["prompt_cache_miss_tokens"]
    out = usage["completion_tokens"]
    if any(type(n) is not int or n < 0 for n in (hit, miss, out)) or hit + miss != usage["prompt_tokens"]:
        raise ValueError("cache counts do not reconcile")
    h, m, o = rates(when)
    return hit*h + miss*m + out*o


class Journal:
    def __init__(self, root=ROOT / "state"):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "journal.sqlite"
        with self.tx() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS attempts(
                  seq INTEGER PRIMARY KEY, tag TEXT, body_hash TEXT, started REAL, ended REAL,
                  reserved INTEGER, cash INTEGER, status TEXT, detail TEXT, response TEXT);
                CREATE TABLE IF NOT EXISTS control(name TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE IF NOT EXISTS jobs(tag TEXT PRIMARY KEY, kind TEXT, pos INTEGER, result TEXT);
            """)

    @contextlib.contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, timeout=60, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def reserve(self, tag, digest, amount):
        with self.tx() as db:
            last = db.execute("SELECT * FROM attempts WHERE tag=? ORDER BY seq DESC LIMIT 1", (tag,)).fetchone()
            paused = db.execute("SELECT value FROM control WHERE name='paused'").fetchone()
            if last and digest != last["body_hash"]:
                raise Paused("request changed under an existing id")
            if last and last["status"] == "ok":
                return None, json.loads(last["response"])
            if paused:
                raise Paused(paused[0])
            if last and last["status"] in ("inflight", "unknown", "invalid"):
                raise Paused("unreconciled attempt: " + tag)
            count = db.execute("SELECT count(*) FROM attempts WHERE tag=?", (tag,)).fetchone()[0]
            if last and last["status"] == "rejected":
                raise ModelFailure(tag+" "+last["detail"])
            if count >= 3:
                raise Paused(tag+" reached infrastructure retry limit")
            exposure = db.execute("SELECT COALESCE(SUM(COALESCE(cash,reserved)),0) FROM attempts").fetchone()[0]
            if exposure + amount >= LIMIT:
                db.execute("INSERT OR REPLACE INTO control VALUES('paused','budget reservation reached USD 3')")
                db.commit()
                raise Paused("budget reservation reached USD 3")
            seq = db.execute("INSERT INTO attempts(tag,body_hash,started,reserved,status) VALUES(?,?,?,?, 'inflight')",
                             (tag,digest,time.time(),amount)).lastrowid
            return seq, None

    def finish(self, seq, status, detail, response=None, cash=None):
        with self.tx() as db:
            db.execute("UPDATE attempts SET ended=?,status=?,detail=?,response=?,cash=? WHERE seq=?",
                       (time.time(),status,detail,encode(response) if response else None,cash,seq))
            recent = db.execute("SELECT status FROM attempts WHERE ended IS NOT NULL ORDER BY ended DESC,seq DESC LIMIT 5").fetchall()
            spent = db.execute("SELECT COALESCE(SUM(cash),0) FROM attempts").fetchone()[0]
            reason = None
            if len(recent) == 5 and all(r[0] in ("infra","unknown") for r in recent):
                reason = "five consecutive infrastructure failures"
            if status in ("unknown","invalid"):
                reason = "unreconciled billing or response"
            if spent >= LIMIT:
                reason = "USD 3 reached"
            if reason:
                db.execute("INSERT OR REPLACE INTO control VALUES('paused',?)",(reason,))
        if reason:
            raise Paused(reason)

    def export(self, path):
        with LOCK, self.tx() as db:
            rows = []
            for row in db.execute("SELECT * FROM attempts ORDER BY seq"):
                d = dict(row)
                reply = json.loads(d.pop("response") or "{}")
                d.update({k:reply.get(k) for k in ("id","model","system_fingerprint","usage","created")})
                rows.append(encode(d))
            save(path, "".join(r+"\n" for r in rows))


def tls_context():
    context=ssl.create_default_context()
    if not context.get_ca_certs() and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    if not context.get_ca_certs():
        raise Paused("No trusted TLS CA bundle available")
    return context


def chat(journal, tag, messages, tools=None, maximum=384, force=None):
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise Paused("DEEPSEEK_API_KEY missing")
    body = dict(model="deepseek-flash", thinking={"type":"disabled"}, temperature=0,
                stream=False, max_tokens=maximum, messages=messages)
    if tools:
        body["tools"] = tools
    if force:
        body["tool_choice"] = {"type":"function","function":{"name":force}}
    raw = encode(body).encode()
    digest = sha(raw.decode())
    # One token per UTF-8 byte plus generous bounds on provider message framing.
    amount = (len(raw) + 4096 + len(messages)*128) * 300 + maximum*1200
    context=tls_context()
    while True:
        seq, cached = journal.reserve(tag,digest,amount)
        if cached is not None:
            return cached
        req = urllib.request.Request(URL,data=raw,headers={"Authorization":"Bearer "+key,
                                                           "Content-Type":"application/json"})
        delay = 1
        try:
            with urllib.request.urlopen(req,timeout=120,context=context) as response:
                data = json.load(response)
        except urllib.error.HTTPError as e:
            retry = e.code == 429 or 500 <= e.code < 600
            delay = min(60,max(1,int(e.headers.get("Retry-After","1")))) if str(e.headers.get("Retry-After","1")).isdigit() else 2
            # No response usage for an HTTP failure. Retain worst-case exposure on 5xx.
            detail="HTTP "+str(e.code)
            try:
                err=json.loads(e.read(8192)).get("error",{})
                code=str(err.get("code") or err.get("type") or "")
                if code and len(code)<80 and all(c.isalnum() or c in "_-." for c in code):
                    detail+=" "+code
            except (ValueError,AttributeError):
                pass
            journal.finish(seq,"infra" if retry else "rejected",detail,
                           cash=None if e.code>=500 else 0)
            if e.code in (401,402,403):
                raise Paused(detail) from None
            if not retry:
                raise ModelFailure("HTTP "+str(e.code)) from None
        except urllib.error.URLError as e:
            if isinstance(e.reason,ssl.SSLCertVerificationError):
                journal.finish(seq,"infra","TLS certificate verification failed before request",cash=0)
                raise Paused("TLS certificate verification failed; inspect trusted CA configuration") from None
            known_unsent = isinstance(e.reason,(socket.gaierror,ConnectionRefusedError))
            journal.finish(seq,"infra","DNS/connect failed" if known_unsent else type(e.reason).__name__,
                           cash=0 if known_unsent else None)
        except (TimeoutError,http.client.HTTPException,OSError) as e:
            journal.finish(seq,"infra",type(e).__name__,cash=None)
        except ValueError:
            journal.finish(seq,"unknown","unparseable HTTP success")
        else:
            try:
                usage = data["usage"]
                charge = cost(usage,data["created"])
                msg = data["choices"][0]["message"]
                if msg.get("reasoning_content") or (usage.get("completion_tokens_details") or {}).get("reasoning_tokens",0):
                    raise ValueError("nonzero thinking output")
                if not data.get("model") or not data.get("id"):
                    raise ValueError("missing response identity")
            except (ValueError,KeyError,IndexError,TypeError) as e:
                # Never store reasoning text.
                for choice in data.get("choices",[]):
                    choice.get("message",{}).pop("reasoning_content",None)
                journal.finish(seq,"invalid",str(e),data)
            journal.finish(seq,"ok","",data,charge)
            return data
        time.sleep(delay)
