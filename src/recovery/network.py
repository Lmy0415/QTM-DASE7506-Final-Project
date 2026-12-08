"""Trace the standard urllib HTTPS route without retaining headers, URLs, bodies or secrets."""
import errno
import http.client
import json
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from qtm.api import URL,tls_context
from qtm.common import ROOT,encode,jsonfile
from qtm_v2.transport import Ledger

HOST=urllib.parse.urlsplit(URL).hostname


def exception_chain(exc):
    result=[];pending=[exc];seen=set()
    while pending:
        e=pending.pop(0)
        if not isinstance(e, BaseException) or id(e) in seen:continue
        seen.add(id(e))
        number=getattr(e,"errno",None)
        code=getattr(e,"code",None)
        entry={"type":type(e).__name__,"errno":number if isinstance(number,int) else None,
               "errno_name":errno.errorcode.get(number),"http_status":code if isinstance(code,int) else None}
        # HTTPConnection exposes a proxy CONNECT status only inside the exception text.
        match=re.search(r"Tunnel connection failed:\s*(\d{3})",str(e))
        if match:entry["connect_status"]=int(match.group(1))
        if isinstance(e,ssl.SSLCertVerificationError):entry["verify_code"]=e.verify_code
        result.append(entry)
        pending.extend([getattr(e,"reason",None),e.__cause__,e.__context__])
    return result


def new_trace():
    proxy=urllib.request.getproxies().get("https")
    bypass=urllib.request.proxy_bypass(HOST)
    return dict(python=sys.version.split()[0],endpoint_host=HOST,https_proxy_configured=bool(proxy),
        proxy_bypassed=bypass,route="system_https_proxy" if proxy and not bypass else "direct",phase="init",
        dns="not_observed",tcp="not_observed",tls="not_observed",connect_http=None,origin_http=None,
        api_write_attempted=False,started=time.time())


class TracedConnection(http.client.HTTPSConnection):
    def __init__(self,*a,trace,**kw):
        super().__init__(*a,**kw)
        self.trace=trace
        self._create_connection=self.connect_socket
        self.verified=False

    def connect_socket(self,address,timeout,source_address):
        d=self.trace
        d["phase"]="dns";d["dns_scope"]="proxy" if self._tunnel_host else "provider"
        try:
            addresses=socket.getaddrinfo(*address,0,socket.SOCK_STREAM)
        except OSError:
            d["dns"]="failed";raise
        d.update(phase="tcp",dns="ok",address_count=len(addresses))
        d["address_families"]=sorted({a[0].name for a in addresses})
        last=None
        for fam,typ,proto,_,addr in addresses:
            sock=None
            try:
                sock=socket.socket(fam,typ,proto)
                if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:sock.settimeout(timeout)
                if source_address:sock.bind(source_address)
                sock.connect(addr);d["tcp"]="ok"
                return sock
            except OSError as exc:
                last=exc
                if sock:sock.close()
        d["tcp"]="failed"
        if last:raise last
        raise OSError("No address candidate")

    def _tunnel(self):
        d=self.trace;d["phase"]="proxy_connect"
        try:super()._tunnel()
        except OSError as e:
            status=next((x["connect_status"] for x in exception_chain(e) if "connect_status" in x),None)
            d["connect_http"]=status;raise
        d["connect_http"]=200;d["phase"]="tls"

    def connect(self):
        # Use the stdlib connection and CONNECT implementation, retaining CA validation and SNI.
        http.client.HTTPConnection.connect(self)
        self.trace["phase"]="tls"
        try:self.sock=self._context.wrap_socket(self.sock,server_hostname=self._tunnel_host or self.host)
        except OSError:
            self.trace["tls"]="failed";raise
        self.verified=True
        self.trace.update(tls="ok",tls_version=self.sock.version(),phase="request")

    def getresponse(self):
        self.trace["phase"]="response_headers"
        return super().getresponse()

    def send(self,data):
        if self.sock is None and self.auto_open:self.connect()
        if self.verified:self.trace["api_write_attempted"]=True
        super().send(data)


class Handler(urllib.request.HTTPSHandler):
    def __init__(self,trace):
        super().__init__(context=tls_context());self.trace=trace
    def https_open(self,req):
        def factory(*args,**kwargs):return TracedConnection(*args,trace=self.trace,**kwargs)
        return self.do_open(factory,req,context=self._context,check_hostname=self._check_hostname)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None


def transfer(req,d,timeout=120):
    try:
        opener=urllib.request.build_opener(Handler(d),NoRedirect())
        with opener.open(req,timeout=timeout) as res:
            d.update(origin_http=res.status,phase="body")
            raw=res.read();d["phase"]="complete"
            return raw
    except (OSError,http.client.HTTPException) as e:
        if isinstance(e,urllib.error.HTTPError):d["origin_http"]=e.code
        d["exception_chain"]=exception_chain(e)
        raise
    finally:d["ended"]=time.time()


def diagnostic(book,label):
    with book.tx() as db:
        db.execute("CREATE TABLE IF NOT EXISTS network_diagnostics(id INTEGER PRIMARY KEY,label TEXT,trace TEXT,cash_nusd INTEGER)")
        row=db.execute("SELECT trace FROM network_diagnostics WHERE label=? ORDER BY id DESC LIMIT 1",(label,)).fetchone()
        if row and row[0]:return json.loads(row[0])
        seq=db.execute("INSERT INTO network_diagnostics(label,cash_nusd) VALUES(?,0)",(label,)).lastrowid
    d=new_trace()
    try:transfer(urllib.request.Request("https://"+HOST+"/user/balance"),d,12)
    except (OSError,http.client.HTTPException):pass
    with book.tx() as db:db.execute("UPDATE network_diagnostics SET trace=? WHERE id=?",(encode(d),seq))
    return d


if __name__=="__main__":
    d=diagnostic(Ledger(),"pre-recovery-2567")
    jsonfile(ROOT/"results/recovery_v2/route_diagnostic.json",d)
    print(encode(d))
