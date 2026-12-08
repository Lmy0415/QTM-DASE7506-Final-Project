"""Strict decoder excerpt from the tagged qtm/agent.py."""
import json


def parse_answer(text):
    def unique(pairs):
        if len(pairs)!=len(dict(pairs)): raise ValueError("duplicate fields")
        return dict(pairs)
    try:
        d=json.loads(text,object_pairs_hook=unique)
        if type(d) is dict and set(d)=={"answer"} and type(d["answer"]) is int:
            return d["answer"]
    except (ValueError,TypeError,RecursionError):
        pass
    return None
