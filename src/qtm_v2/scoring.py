"""Frozen output decoders. Only the terminal assistant message can supply an answer."""
import json
import re

from qtm.agent import parse_answer


class Pairs(list):
    """Distinguish JSON objects from arrays without collapsing duplicate keys."""


DECODER = json.JSONDecoder(object_pairs_hook=Pairs)
FIELD = re.compile(r'"answer"\s*:')
DANGLING = re.compile(r'(?:[\[{]|"[^"\n]+"\s*:)\s*$')


def parse(text):
    strict = parse_answer(text)
    if strict is not None:
        return strict, strict, "strict_json"
    if not isinstance(text, str):
        return None, None, "missing_final"

    value = text.rstrip()
    candidates = []
    for start, char in enumerate(value):
        if char != "{":
            continue
        try:
            obj, end = DECODER.raw_decode(value, start)
        except (ValueError, RecursionError):
            continue
        if isinstance(obj, Pairs) and any(k == "answer" for k, _ in obj):
            candidates.append((start, end, obj))

    if len(candidates) != 1:
        return None, None, "ambiguous_json" if candidates else "invalid_json"
    start, end, obj = candidates[0]
    if end != len(value) or len(obj) != 1 or type(obj[0][1]) is not int:
        return None, None, "invalid_answer_object"
    prefix = value[:start]
    if FIELD.search(prefix) or DANGLING.search(prefix):
        return None, None, "invalid_container"
    return None, obj[0][1], "prose_wrapped_json"


def score(text, gold, terminal="final"):
    strict, semantic, fmt = parse(text)
    failure = None
    if semantic != gold:
        failure = terminal if terminal != "final" else ("wrong_value" if semantic is not None else fmt)
    return dict(strict_value=strict, semantic_value=semantic, strict_correct=strict == gold,
                semantic_correct=semantic == gold, format_class=fmt, failure_reason=failure)
