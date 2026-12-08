"""Verify the additive recovery seal against the original Gate 1F hash."""
from hashlib import sha256
from qtm.api import Paused
from qtm.common import ROOT, load

ORIGINAL = "712a9912c2ec0827cb97a6cdc4bd9542ee8209b5ec18b2bef5121f382d52d0ee"
SEAL = ROOT / "results/recovery/authorization.json"
REPLACED = {"formal/control.py", "formal/freeze.py"}
ADDED = {"DECISIONS_v2_RECOVERY.md", "recovery/__init__.py", "recovery/integrity.py", "recovery/ledger.py",
         "tests_recovery/test_account.py", "reports/recovery-2517/authorization.md"}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(original, current):
    seal = load(SEAL)
    if digest(ROOT/"formal_lock.json") != ORIGINAL or seal["original_lock"] != ORIGINAL:
        raise Paused("Original Gate 1F seal differs")
    if set(seal["amended"]) != REPLACED or set(seal["added"]) != ADDED:
        raise Paused("Recovery amendment paths differ")
    if set(original) != set(current):
        raise Paused("Formal input inventory changed")
    for path, old in original.items():
        if path in REPLACED:
            entry = seal["amended"][path]
            if entry["before"] != old or entry["after"] != current[path]:
                raise Paused("Recovery integration differs: "+path)
        elif current[path] != old:
            raise Paused("Frozen input differs: "+path)
    for path, expected in seal["added"].items():
        if digest(ROOT/path) != expected:
            raise Paused("Recovery seal differs: "+path)
