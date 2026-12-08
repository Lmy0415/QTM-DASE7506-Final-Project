"""Pre-API allocation; uses only domain/type/handle count and predetermined diagnostic IDs."""
from collections import defaultdict
import random
from itertools import combinations
from qtm.common import SEED,sha

QUOTA=((6,7,7),(7,6,7),(7,7,6))
DIAG=((4,3,3),(3,4,3),(3,3,4))
DOMAINS=("aviation","baseball","food")


def allocate():
    rows=[];serial=0;seen=defaultdict(int)
    for di,dom in enumerate(DOMAINS):
        for ki,kind in enumerate("FJC"):
            cell=[]
            for j in range(QUOTA[di][ki]):
                serial+=1
                base=f"B{serial:02}"
                cell.append(dict(base=base,domain=dom,kind=kind,handles=1 if kind=="F" else 2+seen[kind]%2))
                seen[kind]+=1
            diagnostic={r['base'] for r in sorted(cell,key=lambda r:sha(str(SEED)+"|"+r["base"]))[:DIAG[di][ki]]}
            for r in cell:r["diagnostic"]=r["base"] in diagnostic
            rows.extend(cell)
    # Each of nine cells has either floor(n/2) or ceil(n/2) concentrated cases.
    # Give the extra concentrated case to one of the two odd-sized cells per row and column.
    extras={(0,1),(1,2),(2,0)}
    rng=random.Random(SEED)
    for di,domain in enumerate(DOMAINS):
        for ki,kind in enumerate("FJC"):
            cell=[r for r in rows if r["domain"]==domain and r["kind"]==kind]
            n=len(cell)//2+int((di,ki) in extras)
            candidates=list(combinations(range(len(cell)),n));rng.shuffle(candidates)
            def imbalance(indices):
                masks=[lambda r:r["diagnostic"]]
                if kind!="F":masks+= [lambda r:r["handles"]==2,lambda r:r["handles"]==2 and r["diagnostic"],lambda r:r["handles"]==3 and r["diagnostic"]]
                return sum((2*sum(mask(cell[j]) for j in indices)-sum(mask(r) for r in cell))**2 for mask in masks)
            selected=set(min(candidates,key=imbalance))
            for j,r in enumerate(cell):r["concentrated"]=j in selected
    return {r["base"]:r for r in rows}
