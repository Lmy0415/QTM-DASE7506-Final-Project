"""Task-blind numerical inputs. The caller supplies a public observation only."""
import math
from qtm.feedback import raw
from qtm.tokens import tokens

NAMES = ["log_raw_proxy","handles","total_rows","max_rows","mean_columns","mean_repeat_fraction"]

def features(snapshot):
    lengths = [len(h["rows"]) for h in snapshot]
    columns = [len(h["schema"]) for h in snapshot]
    repetition = []
    for h in snapshot:
        for k in h["schema"]:
            n = len(h["rows"])
            repetition.append(1 - len({r[k] for r in h["rows"]})/n if n else 0.)
    return [math.log1p(tokens(raw(snapshot))),len(snapshot),sum(lengths),max(lengths,default=0),
            sum(columns)/max(1,len(columns)),sum(repetition)/max(1,len(repetition))]
