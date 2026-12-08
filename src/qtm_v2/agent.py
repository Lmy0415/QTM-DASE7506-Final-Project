"""Bounded executor and round-trip protocol. Private labels are inaccessible here."""
import json
import sqlite3
from decimal import DecimalException
from qtm.common import encode,sha
from qtm.store import Store,schemas
from .feedback import initial, INSTRUCTION,VERIFY
from .scoring import parse

OVERFLOW={"error":"Max 2 tool calls per turn; issue remaining calls next turn"}
EXHAUSTED={"error":"budget_exhausted"}
INVALID={"error":"invalid or unavailable operation"}


def dispatch(store,arm,calls,used):
    events=[]
    for index,c in enumerate(calls):
        fn=c.get("function") if isinstance(c.get("function"),dict) else {}
        name=fn.get("name"); args=fn.get("arguments")
        attempted=False
        if used>=10: result=EXHAUSTED
        elif index>=2: result=OVERFLOW
        else:
            attempted=True
            used+=1
            try:
                result=store.call(arm,name,json.loads(args))
            except (TypeError,KeyError,ValueError,sqlite3.Error,DecimalException,ArithmeticError):
                result=INVALID
        events.append(dict(id=c["id"],name=name,arguments=args,result=result,attempted=attempted,
                           succeeded=attempted and "error" not in result))
    return events


def trajectory(snapshot,question,arm,summary,send):
    feedback=initial(snapshot,arm,summary)
    messages=[dict(role="system",content=INSTRUCTION+("\n"+VERIFY if arm=="S+Verify" else "")),
              dict(role="user",content=feedback+"\nQuestion: "+question)]
    db=Store(snapshot); trace=[]; proposed=attempted=succeeded=rounds=0; final=None; reason="final"
    try:
        for step in range(6):
            last=step==5 or attempted>=10
            if last: messages.append(dict(role="user",content="Return the final JSON answer now."))
            tools=None if last else schemas(arm)
            r=send(step,messages,tools)
            choice=r["choices"][0];m=choice["message"]
            calls=m.get("tool_calls") or []
            turn=dict(id=r["id"],body_message_hash=sha(encode(messages)),assistant=m,
                      finish_reason=choice.get("finish_reason"),usage=r["usage"],events=[])
            trace.append(turn);proposed+=len(calls)
            if not calls:
                final=m.get("content");break
            ids=[c.get("id") if isinstance(c,dict) else None for c in calls]
            if not all(isinstance(i,str) and i for i in ids) or len(set(ids))!=len(ids):
                reason="invalid_tool_call_id";break
            messages.append(m.copy())
            if last:
                reason="unexpected_calls_on_final"
                turn["events"]=[dict(id=c["id"],name=(c.get("function") or {}).get("name"),
                     arguments=(c.get("function") or {}).get("arguments"),attempted=False,succeeded=False,result=EXHAUSTED) for c in calls]
            else:
                rounds+=1
                turn["events"]=dispatch(db,arm,calls,attempted)
            for e in turn["events"]:
                attempted+=int(e["attempted"]);succeeded+=int(e["succeeded"])
                messages.append(dict(role="tool",tool_call_id=e["id"],content=encode(e["result"])))
            if last:break
    finally:db.db.close()
    strict_value,semantic_value,fmt=parse(final)
    return dict(initial_hash=sha(feedback),final=final,terminal=reason,requests=len(trace),rounds=rounds,
                proposed=proposed,attempted=attempted,succeeded=succeeded,rejected=proposed-attempted,
                format_class=fmt,strict_value=strict_value,semantic_value=semantic_value,trace=trace)
