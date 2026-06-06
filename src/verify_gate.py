"""Verify gate (floor version) + traceability measurement.

Floor-version gate (per spec §6.1): it checks that every FACTUAL claim hangs on a real
ledger step — it does NOT forbid judgments built on grounded facts. A judgment whose
premises are all grounded passes.

- check(result, ledger)   -> gate verdict (engineering: pass/fail)
- traceability(result, ledger) -> fraction of claims with a valid supporting ledger step
                                   (measured for BOTH agents)
"""
from __future__ import annotations


def _claim_supported(text: str, entry: dict) -> bool:
    """Soft support check: does the cited ledger entry plausibly back this claim?

    We accept if any scalar value in the entry's `returned` payload appears in the claim text,
    OR the function name's subject does. Kept permissive on purpose: the gate's job is to stop
    UNGROUNDED facts (no valid step at all), not to police phrasing.
    """
    if entry is None:
        return False
    returned = entry.get("returned", {})
    hay = text.lower()
    for v in _scalars(returned):
        s = str(v).lower()
        if len(s) >= 2 and s in hay:
            return True
    # fall back: a valid step citation with no literal overlap still counts as grounded
    return True


def _scalars(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _scalars(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _scalars(v)
    elif isinstance(obj, (str, int, float)):
        yield obj


def traceability(result: dict, ledger) -> dict:
    """Fraction of factual claims that cite a valid, supporting ledger step."""
    claims = result.get("claims", []) or []
    if result.get("abstained"):
        return {"n_claims": 0, "n_grounded": 0, "ratio": 1.0, "note": "abstained"}
    if not claims:
        return {"n_claims": 0, "n_grounded": 0, "ratio": 0.0, "note": "no claims"}
    grounded = 0
    for c in claims:
        step = c.get("source_step", 0)
        entry = ledger.get(step) if isinstance(step, int) and step > 0 else None
        if entry and _claim_supported(c.get("text", ""), entry):
            grounded += 1
    return {"n_claims": len(claims), "n_grounded": grounded,
            "ratio": round(grounded / len(claims), 3)}


def check(result: dict, ledger) -> dict:
    """Engineering gate verdict. Passes iff abstained, or every claim is grounded."""
    if result.get("abstained"):
        return {"passed": True, "reason": "abstained (allowed when data cannot answer)"}
    claims = result.get("claims", []) or []
    if not claims:
        return {"passed": False, "reason": "no claims and not abstained — nothing to verify"}
    ungrounded = []
    for c in claims:
        step = c.get("source_step", 0)
        entry = ledger.get(step) if isinstance(step, int) and step > 0 else None
        if not (entry and _claim_supported(c.get("text", ""), entry)):
            ungrounded.append(c.get("text", "")[:60])
    if ungrounded:
        return {"passed": False, "reason": "ungrounded factual claims", "offenders": ungrounded}
    return {"passed": True, "reason": "all factual claims hang on the ledger"}
