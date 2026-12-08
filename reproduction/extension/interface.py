"""Preview budget and capability controls. Selection follows the frozen head/tail renderer."""
from qtm.common import encode
from qtm.feedback import meta
from qtm.tokens import tokens
from qtm.store import Store, schemas

def preview(snapshot, cap):
    CAP = cap
    n=len(snapshot)
    counts=[0]*n
    def table(h,k):
        rows=h["rows"]; left=(k+1)//2; right=k//2
        retained=[*map(encode,rows[:left])]
        if k<len(rows):retained.append("[rows omitted]")
        if right:retained.extend(map(encode,rows[-right:]))
        return "\n".join([encode(meta(h)),*retained])
    pieces=[table(h,0) for h in snapshot]
    # Choose the eligible handle with least row-token allocation. Reclaim space from saturated handles.
    costs=[0]*n; blocked=set()
    while len(blocked)<n:
        j=min((i for i in range(n) if i not in blocked),key=lambda i:(costs[i],i))
        if counts[j]==snapshot[j]["row_count"]:
            blocked.add(j);continue
        candidate=table(snapshot[j],counts[j]+1)
        proposed=pieces.copy();proposed[j]=candidate
        if tokens("\n".join(proposed))>CAP:
            blocked.add(j);continue
        pieces=proposed;counts[j]+=1
        costs[j]=tokens(candidate)-tokens(encode(meta(snapshot[j])))
    text="\n".join(pieces)
    return text,dict(retained=counts,coverage=[k/h["row_count"] if h["row_count"] else 1 for k,h in zip(counts,snapshot)],remaining=CAP-tokens(text))


TOOLS = {"A0": ("calculate",), "A1": ("calculate","describe_obs","read_page"),
         "A2": ("calculate","describe_obs","read_page","query_obs"),
         "A3": ("calculate","describe_obs","read_page","query_obs","aggregate_obs")}

def tool_schema(level):
    return [tool for tool in schemas("T+") if tool["function"]["name"] in TOOLS[level]]

class LimitedStore(Store):
    def call(self, level, name, args):
        if name not in TOOLS[level]:
            raise ValueError("unavailable tool")
        return super().call("T+",name,args)

def metadata(snapshot):
    return "\n".join(encode(meta(h))+("\n[rows omitted]" if h["row_count"] else "") for h in snapshot)
