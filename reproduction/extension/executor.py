from qtm.common import encode,sha
from qtm_v2.agent import dispatch, EXHAUSTED
from qtm_v2.feedback import INSTRUCTION,VERIFY
from qtm_v2.scoring import parse
from .interface import LimitedStore,tool_schema

def trajectory(snapshot, question, arm, feedback, send):
    messages=[dict(role="system",content=INSTRUCTION+("\n"+VERIFY if arm=="S+Verify" else "")),
              dict(role="user",content=feedback+"\nQuestion: "+question)]
    db=LimitedStore(snapshot); trace=[]; proposed=attempted=succeeded=rounds=0; final=None; reason="final"
    try:
        for step in range(6):
            last=step==5 or attempted>=10
            if last: messages.append(dict(role="user",content="Return the final JSON answer now."))
            tools=None if last else tool_schema(arm)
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
