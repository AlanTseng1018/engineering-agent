"""Generic pipeline ENGINE — domain-agnostic. Knows nothing about wafers.

The DATA-SHARING (inheritance) principle is enforced HERE and only here: the engine owns the
single working set and threads it through every step. A filter receives the current set and
returns the narrowed set; the engine stores it back. An analyzer receives the current (already
narrowed) set and returns a result. Domains provide only STATELESS pure functions — they never
hold state, so they can never break inheritance.

To switch domains, write a Domain (filters + analyzers + loader + sop). The engine, the two-agent
harness, SOP/compliance, ledger and logging do not change.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field
from typing import Callable

import yaml


@dataclass
class Filter:
    name: str
    dim: str            # the active_filters key this filter sets (e.g. "time_window", "product")
    description: str
    params: dict        # ollama param properties
    required: list
    apply: Callable     # (records, **params) -> narrowed records   [STATELESS, pure]


@dataclass
class Analyzer:
    name: str
    description: str
    run: Callable       # (records) -> dict   [STATELESS, pure]


@dataclass
class Domain:
    name: str
    load_records: Callable      # () -> list[dict]
    filters: list = field(default_factory=list)
    analyzers: list = field(default_factory=list)
    sop_path: str = ""
    role: str = "analyst"       # persona used in the agents' system prompts (e.g. "wafer-yield analyst")


class Pipeline:
    """Owns the single working set. Filters narrow it; analyzers read it. (Per-question instance.)"""

    def __init__(self, domain: Domain):
        self.domain = domain
        self.records = domain.load_records()   # the carried working set (starts = full dataset)
        self.applied: dict = {}                # which dims have been narrowed (-> active_filters)
        self._fmap = {f.name: f for f in domain.filters}
        self._amap = {a.name: a for a in domain.analyzers}

    def is_filter(self, name: str) -> bool:
        return name in self._fmap

    def _meta(self, base: dict) -> dict:
        base["active_filters"] = dict(self.applied)
        base["working_set_size"] = len(self.records)
        return base

    def call(self, name: str, **params):
        """Unified dispatch — same interface for filters and analyzers."""
        if name in self._fmap:
            f = self._fmap[name]
            self.records = f.apply(self.records, **params)   # engine threads the single working set
            val = next(iter(params.values())) if params else True
            self.applied[f.dim] = val
            return self._meta({"applied": {f.dim: val}})
        if name in self._amap:
            return self._meta(dict(self._amap[name].run(self.records)))
        raise ValueError(f"unknown op {name!r}")


def build_tools(domain: Domain) -> list:
    """Generate ollama tool schemas from the domain's filters + analyzers (no hardcoding)."""
    tools = []
    for f in domain.filters:
        tools.append({"type": "function", "function": {
            "name": f.name, "description": f.description,
            "parameters": {"type": "object", "properties": f.params, "required": f.required}}})
    for a in domain.analyzers:
        tools.append({"type": "function", "function": {
            "name": a.name, "description": a.description,
            "parameters": {"type": "object", "properties": {}}}})
    return tools


# ---- SOP template engine (generic; content comes from the domain's sop yaml) ----
_SOP_CACHE: dict = {}


def load_sop(domain: Domain) -> dict:
    if domain.name not in _SOP_CACHE:
        with open(domain.sop_path, encoding="utf-8") as fh:
            _SOP_CACHE[domain.name] = {e["id"]: e for e in yaml.safe_load(fh)["intents"]}
    return _SOP_CACHE[domain.name]


def render_manual(domain: Domain) -> str:
    sop = load_sop(domain)
    filt_names = " / ".join(f.name for f in domain.filters)
    lines = [
        "[ENGINEERING SOP MANUAL (pipeline-template version) — you MUST operate by this]",
        f"Two tool kinds: {filt_names} narrow the working set (the effect is INHERITED); analyze_* analyze the CURRENT working set.",
        "Mandatory rules:",
        "  1. If a question has a scope, you MUST apply the matching filter BEFORE analyzing — scope is inherited, never analyze first then filter.",
        "  2. Do compound questions stage by stage: solve one part -> use its result to filter -> solve the next (existing scope keeps inheriting).",
        "  3. No matching analyzer -> abstain.",
        "Pipeline template per intent:",
    ]
    for i, e in enumerate(sop.values(), 1):
        rf = e.get("requires_filters") or []
        az = e.get("analyzer") or "(no analyzer -> abstain)"
        scope = (f"filter {'+'.join(rf)} first, then ") if rf else ""
        lines.append(f"  [P{i}] {e['id']}: {e['when']} -> {scope}{az}")
        if e.get("boundary"):
            lines.append(f"        boundary: {str(e['boundary']).strip()}")
    lines.append("General rule: every factual claim must hang on some analyze's ledger step; scope = that step's active_filters.")
    return "\n".join(lines)


def compliance(domain: Domain, question: dict, ledger) -> list:
    """POST-HOC report (used by eval/run.py to grade a finished run): read each analyze step's
    active_filters and check the SOP template's required dims were present. The LIVE enforcement
    used by the engineering agent is precondition() (per-analyze, call-time) + completeness()
    (at submit) below — this function is the after-the-fact equivalent for scoring/reporting."""
    sop = load_sop(domain)
    issues = []
    for iid in question.get("intents", []):
        tmpl = sop.get(iid)
        if not tmpl:
            issues.append(f"unknown intent {iid}")
            continue
        az = tmpl.get("analyzer")
        if az is None:
            continue
        entry = next((e for e in ledger.entries if e["function_called"] == az), None)
        if entry is None:
            issues.append(f"missing analysis step {az}")
            continue
        af = entry["returned"].get("active_filters", {})
        for dim in (tmpl.get("requires_filters") or []):
            if dim not in af:
                issues.append(f"{az} ran without first filtering {dim} (active_filters={af})")
        for dim in question.get("scope", []):
            if dim not in af:
                issues.append(f"{az} ran without inheriting scope dim {dim} (active_filters={af})")
    return issues


def _required_dims(domain: Domain, question: dict, analyzer: str) -> list:
    """Scope dims that MUST be in the working set when this analyzer runs (the analyzer's
    precondition, derived from the SOP). = the requires_filters of the question's intent(s) that
    use this analyzer, + any per-question scope dims (question['scope'], e.g. ['time_window']).
    No dimension name is hardcoded here — the engine stays domain-agnostic."""
    sop = load_sop(domain)
    req = []
    for iid in question.get("intents", []):
        t = sop.get(iid)
        if t and t.get("analyzer") == analyzer:
            for d in (t.get("requires_filters") or []):
                if d not in req:
                    req.append(d)
    for d in question.get("scope", []):
        if d not in req:
            req.append(d)
    return req


def precondition(domain: Domain, question: dict, analyzer: str, active_filters: dict) -> list:
    """CALL-TIME guard: the scope dims this analyzer needs but that are NOT yet in the working set.
    Empty list = OK to run; non-empty = block this analyze and ask the agent to filter first."""
    return [d for d in _required_dims(domain, question, analyzer) if d not in active_filters]


def completeness(domain: Domain, question: dict, ledger) -> list:
    """SUBMIT-TIME guard: required analyzers (per the question's intents) that have NOT run yet.
    Empty = the agent may finalize. (Scope is already guaranteed by the call-time precondition.)"""
    sop = load_sop(domain)
    ran = set(ledger.call_sequence())
    missing = []
    for iid in question.get("intents", []):
        t = sop.get(iid)
        az = t.get("analyzer") if t else None
        if az and az not in ran and az not in missing:
            missing.append(az)
    return missing


def boundaries(domain: Domain, question: dict) -> list:
    """The SOP boundary rules for this question's intents (incl. abstain conditions). Delivered into
    the engineering FINAL answer context so it knows when to abstain rather than fabricate."""
    sop = load_sop(domain)
    out = []
    for iid in question.get("intents", []):
        e = sop.get(iid)
        if not e:
            continue
        if e.get("analyzer") is None:
            out.append(f"· {iid}: no matching analyzer -> must abstain (do not fabricate causation)")
        if e.get("boundary"):
            out.append(f"· {iid}: {str(e['boundary']).strip()}")
    return out


def summ(name: str, r: dict, is_filter: bool) -> str:
    """Generic one-line log summary (domain-agnostic)."""
    if "error" in r:
        return f"ERROR: {r['error']}"
    af = r.get("active_filters", {})
    if is_filter:
        return f"applied={r.get('applied')} → active_filters={af} working_set={r.get('working_set_size')}"
    body = {k: v for k, v in r.items() if k not in ("active_filters", "working_set_size")}
    return f"[scope {af}] {json.dumps(body, ensure_ascii=False)[:150]}"
