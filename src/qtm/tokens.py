"""Frozen GPT-2 byte-pair ranks with a stdlib Unicode pre-tokenizer (proxy)."""
import base64
from functools import lru_cache
import re
from .common import ROOT

RANK = {base64.b64decode(s):int(n) for s,n in (line.split() for line in
        (ROOT/"data/gpt2.tiktoken").read_bytes().splitlines())}
PIECES = re.compile(r"'(?:s|t|re|ve|m|ll|d)| ?[^\W\d_]+| ?\d+| ?[^\s\w]+|_+|\s+(?!\S)|\s+|.", re.UNICODE)


@lru_cache(maxsize=50000)
def piece_count(s):
    data = s.encode()
    if data in RANK:
        return 1
    parts = [bytes([b]) for b in data]
    while len(parts)>1:
        pairs = [RANK.get(a+b,10**9) for a,b in zip(parts,parts[1:])]
        k = min(pairs)
        if k == 10**9:
            break
        i = pairs.index(k)
        parts[i:i+2] = [parts[i]+parts[i+1]]
    return len(parts)


def tokens(s):
    return sum(piece_count(x.group()) for x in PIECES.finditer(s))
