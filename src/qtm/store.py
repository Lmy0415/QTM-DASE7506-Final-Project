"""One immutable capability per observation instance. Rows are copied into private SQLite tables."""
from decimal import Decimal, InvalidOperation
import json
import math
import sqlite3
from .common import encode, sha
from .tokens import tokens

TOOLS = ("calculate","describe_obs","read_page","query_obs","aggregate_obs")
OPS = {"eq":"=","ne":"!=","gt":">","gte":">=","lt":"<","lte":"<="}
METRICS = ("COUNT","SUM","AVG","MIN","MAX")
RETURN_CAP = 1000


def permissions(arm):
    if arm in ("R0","T0","S0"):
        return TOOLS[:1]
    if arm == "H-NoAgg":
        return TOOLS[:-1]
    if arm in ("R+","T+","S+","H","H-Opaque","S+Verify"):
        return TOOLS
    raise ValueError("unknown arm")


def props(t, **kw):
    return dict(type=t,**kw)


def schemas(arm):
    name = props("string")
    atom = {"anyOf":[props("string"),props("integer")]}
    filt = props("array",items=props("object",properties={
        "col":name,"op":props("string",enum=[*OPS,"in"]),
        "value":{"anyOf":[*atom["anyOf"],props("array",items=atom)]}},
        required=["col","op","value"],additionalProperties=False))
    names = props("array",items=name)
    base = {"handle_id":name}
    choices = {
      "calculate":("Compute arithmetic over explicit numbers. Difference and division are ordered.",
              {"op":props("string",enum=["sum","difference","product","quotient","min","max","mean"]),
               "numbers":props("array",items={"anyOf":[props("number"),name]})},["op","numbers"]),
      "describe_obs":("Return one handle's schema, hash and row count.",base,["handle_id"]),
      "read_page":("Read complete rows in snapshot order, starting at zero-based offset.",
             {**base,"offset":props("integer",minimum=0),"limit":props("integer",minimum=1,maximum=20)},["handle_id"]),
      "query_obs":("Filter with AND, project columns, optionally sort and page within one handle.",
             {**base,"filters":filt,"columns":names,"sort_by":props("array",items=props("object",
               properties={"col":name,"direction":props("string",enum=["asc","desc"])},required=["col","direction"])),
              "offset":props("integer",minimum=0),"limit":props("integer",minimum=1,maximum=25)},["handle_id"]),
      "aggregate_obs":("Filter with AND, then aggregate. AVG returns an exact numerator and denominator.",
             {**base,"filters":filt,"group_by":names,"metric":props("string",enum=list(METRICS)),
              "target_col":name,"offset":props("integer",minimum=0)},["handle_id","metric"])}
    return [{"type":"function","function":{"name":n,"description":choices[n][0],
           "parameters":props("object",properties=choices[n][1],required=choices[n][2],additionalProperties=False)}}
            for n in permissions(arm)]


def calculate(op,numbers):
    if not isinstance(numbers,list) or not 1 <= len(numbers) <= 100:
        raise ValueError("expected 1–100 explicit numbers")
    vals = [Decimal(str(v)) for v in numbers]
    if any(not x.is_finite() or abs(x.adjusted())>60 or len(x.as_tuple().digits)>40 for x in vals):
        raise ValueError("unsupported number")
    if op=="sum": ans=sum(vals)
    elif op=="difference": ans=vals[0]-sum(vals[1:])
    elif op=="product": ans=math.prod(vals)
    elif op=="quotient" and len(vals)==2: ans=vals[0]/vals[1]
    elif op=="mean": ans=sum(vals)/len(vals)
    elif op=="min": ans=min(vals)
    elif op=="max": ans=max(vals)
    else: raise ValueError("unsupported operation")
    return {"value":format(ans,"f")}


def checked_int(value, low, high):
    if type(value) is not int or not low<=value<=high:
        raise ValueError("integer out of range")
    return value


class Store:
    def __init__(self,snapshot):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.handles = {}
        for i,h in enumerate(snapshot):
            table = "obs"+str(i)
            schema=h["schema"]
            if any(not c.isidentifier() or not c.isascii() or t not in ("TEXT","INTEGER") for c,t in schema.items()):
                raise ValueError("bad frozen schema")
            if sha(encode(h["rows"]))!=h["sha256"] or len(h["rows"])!=h["row_count"]:
                raise ValueError("corrupt snapshot")
            self.db.execute("CREATE TABLE "+table+"("+",".join('"'+c+'" '+t for c,t in schema.items())+")")
            self.db.executemany("INSERT INTO "+table+" VALUES("+",".join("?" for _ in schema)+")",
                                ([r[c] for c in schema] for r in h["rows"]))
            self.handles[h["handle_id"]] = (table,{k:v for k,v in h.items() if k!="rows"})
        self.db.commit()
        self.db.execute("PRAGMA query_only=ON")

    def call(self,arm,name,args):
        if name not in permissions(arm):
            raise ValueError("tool unavailable")
        spec = next(s["function"]["parameters"] for s in schemas(arm) if s["function"]["name"]==name)
        if not isinstance(args,dict) or set(args)-set(spec["properties"]) or not set(spec["required"])<=set(args):
            raise ValueError("invalid arguments")
        if name=="calculate":
            return calculate(**args)
        if args["handle_id"] not in self.handles:
            raise ValueError("unknown handle")
        table,h = self.handles[args["handle_id"]]
        if name=="describe_obs":
            return h
        def col(c):
            if c not in h["schema"]:
                raise ValueError("unknown column")
            return '"'+c+'"'
        filters=[]; values=[]
        for f in args.get("filters",[]):
            if set(f)!={"col","op","value"}:
                raise ValueError("invalid filter")
            c=col(f["col"]); op=f["op"]; value=f["value"]
            if op=="in" and isinstance(value,list) and 1<=len(value)<=100:
                filters.append(c+" IN ("+",".join("?" for _ in value)+")"); values.extend(value)
            elif op in OPS and type(value) in (int,str):
                filters.append(c+OPS[op]+"?"); values.append(value)
            else:
                raise ValueError("invalid filter")
        where = (" WHERE "+" AND ".join(filters)) if filters else ""
        offset = checked_int(args.get("offset",0),0,10**9)
        if name=="aggregate_obs":
            metric=args["metric"]; target=args.get("target_col")
            if metric not in METRICS:
                raise ValueError("unsupported metric")
            target=col(target) if target is not None else "*"
            if target=="*" and metric!="COUNT":
                raise ValueError("target_col required")
            if metric in ("SUM","AVG") and h["schema"][args["target_col"]]!="INTEGER":
                raise ValueError("numeric column required")
            groups=[col(c) for c in args.get("group_by",[])]
            cols = (["SUM("+target+") AS numerator","COUNT("+target+") AS denominator"] if metric=="AVG"
                    else [metric+"("+target+") AS value"])
            order = (" GROUP BY "+",".join(groups)+" ORDER BY "+",".join(groups)) if groups else ""
            sql="SELECT "+",".join(groups+cols)+" FROM "+table+where+order
            limit=25
        else:
            limit=checked_int(args.get("limit",20 if name=="read_page" else 25),1,20 if name=="read_page" else 25)
            cols=[col(c) for c in args.get("columns",list(h["schema"]))]
            if not cols or len(set(cols))!=len(cols):
                raise ValueError("invalid projection")
            order=[]
            for s in args.get("sort_by",[]):
                if s["direction"] not in ("asc","desc"):
                    raise ValueError("invalid sort")
                order.append(col(s["col"])+" "+s["direction"])
            sql="SELECT "+",".join(cols)+" FROM "+table+where+" ORDER BY "+",".join([*order,"rowid"])
        rows=[dict(r) for r in self.db.execute(sql+" LIMIT ? OFFSET ?",[*values,limit+1,offset])]
        out={"rows":rows[:limit],"offset":offset,"next_offset":None,"has_more":False,"length_truncated":False}
        while True:
            used=len(out["rows"]); more=used<len(rows)
            out.update(has_more=more,next_offset=(offset+used if more and used else None))
            if tokens(encode(out))<=RETURN_CAP:
                return out
            if not out["rows"]:
                raise ValueError("row exceeds return cap")
            out["rows"].pop()
            out["length_truncated"]=True
