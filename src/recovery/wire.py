"""Use the fixed formal request body, recording the physical route of every new attempt."""
import http.client
import json
import time
import urllib.error
import urllib.request
from qtm.api import URL,Paused
from qtm.common import encode
from qtm_v2.transport import credential,value
from .network import new_trace,transfer


def one_attempt(book,tag,req):
    key=credential()
    while True:
        how,seq=book.claim(tag,req)
        if how=="cached":return seq,0
        if how=="send":break
        time.sleep(.15)
    trace=new_trace()
    request=urllib.request.Request(URL,data=encode(req).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    response=cash=hold=None;delay=1
    try:
        payload=transfer(request,trace)
    except (OSError,http.client.HTTPException) as exc:
        code=trace["origin_http"]
        detail="HTTP "+str(code) if code else type(exc).__name__+" at "+trace["phase"]
        if not trace["api_write_attempted"] or code==429:
            status="infra";cash=0
        elif code is not None and 400<=code<500 and code not in (408,425):
            status="infra" if tag.startswith("health/") else "rejected";cash=0
            if status=="rejected":hold="Provider request/configuration integrity: "+detail
        else:status="unknown"
        if isinstance(exc,urllib.error.HTTPError):
            retry=exc.headers.get("Retry-After","")
            if retry.isdigit():delay=max(1,min(60,int(retry)))
            exc.close()
    else:
        status="ok";detail=""
        try:
            response=json.loads(payload);cash=value(req["model"],response)
            msg=response["choices"][0]["message"]
            if not response["id"] or msg.get("reasoning_content") or (response["usage"].get("completion_tokens_details") or {}).get("reasoning_tokens",0):
                raise ValueError("Invalid provider envelope")
        except (ValueError,KeyError,IndexError,TypeError,AttributeError) as e:
            status="invalid";detail=type(e).__name__;hold="Provider response integrity"
            if isinstance(response,dict):
                for c in response.get("choices",[]):c.get("message",{}).pop("reasoning_content",None)
    with book.tx() as db:
        db.execute("INSERT INTO network_attempts VALUES(?,?)",(seq,encode(trace)))
        count=db.execute("SELECT COUNT(*) FROM attempts WHERE tag=?",(tag,)).fetchone()[0]
    book.settle(seq,status,detail,response,cash,hold)
    return (response if status=="ok" else None),max(delay,2**(count-1))


def send(book,tag,request):
    while True:
        res,delay=one_attempt(book,tag,request)
        if res is not None:return res
        time.sleep(delay)
