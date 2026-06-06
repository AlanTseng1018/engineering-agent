"""Append-only ledger — every function call leaves an immutable record.

The ledger is the substrate for the traceability metric: a conclusion is "traceable"
iff each of its factual claims cites a ledger step whose returned data supports it.
"""
from __future__ import annotations
import json


class Ledger:
    def __init__(self):
        self._entries: list[dict] = []

    def record(self, function_called: str, params: dict, returned: dict) -> int:
        """Append one call. Returns the 1-based step index. No mutation of past entries."""
        step = len(self._entries) + 1
        self._entries.append({
            "step": step,
            "function_called": function_called,
            "params": params,
            "returned": returned,
        })
        return step

    def get(self, step: int) -> dict | None:
        if 1 <= step <= len(self._entries):
            return self._entries[step - 1]
        return None

    @property
    def entries(self) -> list[dict]:
        return list(self._entries)  # copy: callers can't mutate history

    def call_sequence(self) -> list[str]:
        """Ordered list of function names — used for consistency comparison."""
        return [e["function_called"] for e in self._entries]

    def to_jsonl(self) -> str:
        return "\n".join(json.dumps(e, ensure_ascii=False) for e in self._entries)
