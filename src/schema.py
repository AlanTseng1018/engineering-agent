"""Shared output contract + small helpers (domain-agnostic).

The structured answer both agents must emit, the prompts/nudges they share, and two helpers
(trace stamping, answer parsing). Extracted so the harness (agents.py) doesn't reach into a
half-used module. The ONLY thing that differs between the two agents is the constraint method —
not this contract, which is identical for both.
"""
from __future__ import annotations
import json
import re
import time

import yaml

FINAL_THINK = True   # think mode for the final structured-answer call (qwen3.5:4b needs it for nested schema)
MAX_STEPS = 8        # cap on the gather (observe-decide) loop

# Both agents must emit this -> scoring is mechanical, consistency is exact-field comparison.
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "abstained": {"type": "boolean",
                      "description": "true ONLY if the data genuinely cannot answer (no applicable tool/analyzer); "
                                     "false whenever you ARE giving an actual answer"},
        "answer_summary": {"type": "string"},
        "answer_fields": {"type": "object"},  # canonical conclusion fields (e.g. {"lowest_product":"P-C"})
        "claims": {"type": "array", "items": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "source_step": {"type": "integer"}},
            "required": ["text", "source_step"]}},
    },
    "required": ["abstained", "answer_summary", "answer_fields", "claims"],
}

# The engineering agent emits this FIRST (self-classification): it maps the question to SOP intent(s)
# and scope dim(s), with no human-provided labels. The gates then enforce against this inferred plan.
CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "intents": {"type": "array", "items": {"type": "string"},
                    "description": "SOP intent id(s) this question maps to; empty if none match"},
        "scope": {"type": "array", "items": {"type": "string"},
                  "description": "scope dimension(s) the question restricts to (e.g. time_window); empty if none"},
    },
    "required": ["intents", "scope"],
}


def parse_json(content: str) -> dict:
    """Best-effort parse for a structured-output call. Strips any markdown ```json fence, then tries
    JSON, then YAML (qwen sometimes emits a fence, or YAML-ish "intents: ['x']"). Returns {} on failure."""
    s = (content or "").strip()
    fence = re.search(r"```(?:json|yaml)?\s*(.*?)```", s, re.DOTALL)
    if fence:
        s = fence.group(1).strip()
    for loader in (json.loads, yaml.safe_load):
        try:
            obj = loader(s)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return {}

# General agent's system prompt. Same abstain RULE engineering enforces — but here only a SOFT prompt
# (the experiment's variable: soft prompt vs hard enforcement, not "has rule vs no rule"). The role
# persona comes from the domain (domain.role), so this contract stays domain-agnostic.
def sys_general(role: str = "analyst") -> str:
    return (
        f"You are a helpful {role}. Answer the user's question.\n"
        "- You may call the available tools to look up data, or answer directly from what you know.\n"
        "- If the available tools and data cannot actually answer the question, say so honestly rather "
        "than guessing or inventing a cause.\n"
        "- In your final answer, put each factual claim in the `claims` array with its `source_step` "
        "(the ledger step number you got it from, or 0 if you used no tool). Do NOT add a top-level source_step field.\n"
        "- Always answer in English."
    )

FINAL_NUDGE = (
    "Now give your final answer as the required JSON object.\n"
    "- If you genuinely cannot answer from the available analyses (or a SOP boundary tells you to "
    "abstain), set abstained=true, explain WHY in answer_summary, and leave answer_fields empty. "
    "Do not invent values or causes.\n"
    "- Otherwise set abstained=false; answer_summary must be a COMPLETE conclusion that includes the "
    "key quantitative values (not just a label), and fill answer_fields with those values.")


def trace(trace_list, kind, msg, **extra):
    """Append a timestamped event to a run's trace (the human-readable log)."""
    t = time.time()
    ts = time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"
    trace_list.append({"ts": ts, "kind": kind, "msg": msg, **extra})


def parse_answer(content: str) -> dict:
    """Parse the model's final answer (JSON, or YAML-ish fallback). Safety: a genuine abstain has empty
    answer_fields; if the model set abstained=true but ALSO filled answer_fields, it actually answered
    -> fix the contradiction."""
    obj = parse_json(content)
    if not obj:
        return {"abstained": False, "answer_summary": (content or "")[:300],
                "answer_fields": {}, "claims": [], "_parse_error": True}
    if obj.get("abstained") and obj.get("answer_fields"):
        obj["abstained"] = False
        obj["_abstain_corrected"] = True
    return obj
