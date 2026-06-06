"""The two agents — ONE observe-decide loop, differing ONLY in the constraint method.

Both share: the same LLM (temp=0), the same pipeline tools (engine + wafer domain), the same
output contract (schema.py), the same submit_answer finalize gate. The single independent variable:

    general      free composition; submit always accepted; soft abstain prompt
    engineering  SOP-template-guided; submit GATED by compliance; SOP boundary -> abstain (by construction)

run_engineering / run_general are the public entry points (used by eval/run.py).
"""
from __future__ import annotations
import json

import llm
import schema
import verify_gate
import tracelog  # noqa: F401  (kept available to callers that render from these records)
import pipeline_engine as engine
import domain
from ledger import Ledger

DEFAULT_DOM = domain.load(domain.active())   # active domain from top-level config.yaml; callers can switch via dom=
DOM = DEFAULT_DOM                             # back-compat alias for callers that read agents.DOM

SUBMIT_TOOL = {"type": "function", "function": {
    "name": "submit_answer",
    "description": "Call this ONLY when the analyses you need are done and you have enough evidence to "
                   "answer. It ends data gathering. Do NOT call it before you have gathered the evidence.",
    "parameters": {"type": "object", "properties": {}, "required": []}}}


def _tools(dom):
    """The domain's filter/analyze tools + the submit gate (rebuilt per run, per domain)."""
    return engine.build_tools(dom) + [SUBMIT_TOOL]


# The role persona comes from the domain (dom.role); the rest of each prompt is domain-agnostic.
def _sys_eng(dom):
    return (
        f"You are an engineering {dom.role} under a strict PIPELINE SOP (below).\n"
        "- Tools: filter_* narrow a carried working set; analyze_* read the CURRENT set.\n"
        "- Per the SOP, BEFORE any analyze you MUST apply the scope filters it requires — the scope is "
        "inherited, so never analyze first then filter.\n"
        "- Ground every FACTUAL claim on a ledger step: list each claim in the `claims` array with its "
        "`source_step` (an integer). Do NOT add a top-level source_step field.\n"
        "- If no analyzer applies, set abstained=true.\n"
        "- Answer ONLY what the question asks. As soon as you have the evidence for THAT question, call "
        "submit_answer immediately — do NOT run extra analyses the question did not ask for.\n"
        "- Always answer in English."
    )


def _sys_eng_final(dom):
    return (
        f"You are an engineering {dom.role}. The pipeline has already run (filter_*/analyze_* "
        "results are in the ledger).\n- Ground every FACTUAL claim on the ledger: put each claim in the "
        "`claims` array with its `source_step` (an integer). Do NOT add a top-level source_step field.\n"
        "- If a SOP boundary rule below says to abstain (no analyzer / no clear pattern / data cannot answer), "
        "set abstained=true and explain why — do NOT fabricate a cause or values.\n"
        "- Answer in English as the required JSON."
    )


def _classify_prompt(dom):
    """Build the classification system prompt from the domain SOP (intent ids + their `when:`)."""
    sop = engine.load_sop(dom)
    dims = sorted({f.dim for f in dom.filters})
    lines = ["You are an intent classifier for an engineering analysis SOP.",
             "Given a user question, decide which SOP intent(s) it maps to and which scope dimension(s) it restricts to.",
             "", "SOP intents (id: when to use):"]
    for e in sop.values():
        lines.append(f"  - {e['id']}: {e['when']}")
    lines += ["",
              f"Scope dimensions: {dims}. Put a dimension in `scope` if the question restricts the answer to it "
              "(a time period such as 'this week'/'this month' -> time_window).",
              "", "Rules:",
              "- Return ONLY intent ids from the list above. If the question matches none, return an empty intents list.",
              "- IMPORTANT: a COMPOUND question that asks TWO things (e.g. 'A? And B?', or parts joined by 'and')",
              "  maps to TWO intents — return BOTH, in the order asked. Never return empty for a clearly answerable question.",
              "- scope: include time_window when the question names a time period; otherwise leave scope empty.",
              "",
              "Examples:",
              '  "Find the lowest-yield product." -> {"intents": ["lowest_yield_product"], "scope": []}',
              '  "Which product has the lowest yield this week, and what is its main problem?"'
              ' -> {"intents": ["lowest_yield_product", "product_main_problem"], "scope": ["time_window"]}']
    return "\n".join(lines)


def _classify(dom, question_text, trace, temp=0.0):
    """Self-classification: infer SOP intent(s) + scope from the question, with NO human labels.
    Validates the result against the real SOP ids / filter dims, so a hallucinated intent is dropped."""
    sop_ids = list(engine.load_sop(dom).keys())
    dims = {f.dim for f in dom.filters}
    r = llm.chat([{"role": "system", "content": _classify_prompt(dom)},
                  {"role": "user", "content": question_text}],
                 fmt=schema.CLASSIFY_SCHEMA, think=False, temperature=temp)   # shallow schema; think mode eats the content
    obj = schema.parse_json(r["message"]["content"])
    intents = list(dict.fromkeys(i for i in (obj.get("intents") or []) if i in sop_ids))   # real ids only, ordered
    scope = list(dict.fromkeys(d for d in (obj.get("scope") or []) if d in dims))
    schema.trace(trace, "classify", f"Self-classified: intents={intents} scope={scope}")
    return {"intents": intents, "scope": scope}


def _finish_eng(question, ledger, trace, ans, q):
    """Record an engineering result and attach the self-classified plan (for eval vs the answer key)."""
    rec = _record("engineering", question, ledger, trace, ans, verify_gate.check(ans, ledger))
    rec["classified"] = {"intents": q.get("intents", []), "scope": q.get("scope", [])}
    return rec


class LedgerView:
    """Wrap a recorded ledger (list of entries) so engine.compliance can read it post-hoc."""
    def __init__(self, entries):
        self.entries = entries

    def get(self, step):
        return self.entries[step - 1] if 1 <= step <= len(self.entries) else None


def _dispatch(pipe, name, args, ledger):
    try:
        result = pipe.call(name, **(args or {}))
    except (ValueError, TypeError) as e:
        return {"error": str(e)}, None
    step = ledger.record(name, args or {}, result)
    return result, step


def _feedback(rule_lines, pipe):
    """A compact, deterministic correction message (machine-generated, no LLM): the SOP rule +
    current working-set state + what's missing. This is the re-prompt the agent acts on."""
    return "\n".join(rule_lines) + f"\nCurrent working set active_filters={pipe.applied}."


def _gather(messages, trace, label, ledger, pipe, question, enforce, tools, temp=0.0):
    """Observe-decide loop with CALL-TIME verify (engineering only).

    Each analyzer carries a PRECONDITION (its SOP-required scope filters). Before running an analyze,
    the precondition is checked against the current working set; if unmet, the call is BLOCKED (not
    run) and a compact, deterministic correction is fed back. submit is gated by COMPLETENESS (the
    required analyzers must have run). general (enforce=False) runs everything freely.
    """
    mode = "SOP-pipeline" if label == "engineering" else "free-choice"
    for _ in range(schema.MAX_STEPS):
        r = llm.chat(messages, tools=tools, think=True, temperature=temp)
        m = r["message"]
        th = (m.get("thinking") or "").strip()
        calls = m.get("tool_calls") or []
        if th:
            schema.trace(trace, "think", "Reasoning: " + th, full=th)
        if not calls:
            schema.trace(trace, "decision", "This turn only reasoned, no tool call -> hint: if you have enough, submit; don't over-analyze")
            messages.append({"role": "assistant", "content": m.get("content", "")})
            messages.append({"role": "user", "content": "This turn you only reasoned and did not call a tool. If the evidence is already "
                                                        "enough to answer the ORIGINAL question, call submit_answer NOW; only keep calling "
                                                        "analysis tools if a required piece of data is still missing. Do not analyze things "
                                                        "the original question did not ask for."})
            continue
        messages.append({"role": "assistant", "content": m.get("content", ""), "tool_calls": calls})
        for tc in calls:  # process in order so a filter then analyze in the same turn works
            name = tc["function"]["name"]
            args = tc["function"].get("arguments") or {}

            if name == "submit_answer":  # SUBMIT-TIME completeness guard
                missing = engine.completeness(pipe.domain, question, ledger) if enforce else []
                if missing:
                    schema.trace(trace, "guard", f"Submit rejected: required analyses not done yet {missing} (active_filters={pipe.applied})")
                    messages.append({"role": "tool", "content": _feedback(
                        [f"Per SOP: this question still needs analyses {missing} before you can submit."], pipe)})
                    continue
                schema.trace(trace, "decision",
                             "Submit accepted (all preconditions satisfied throughout) ✓" if enforce else "Submit (free, no guard)")
                messages.append({"role": "tool", "content": "ACCEPTED"})
                return

            is_f = pipe.is_filter(name)
            if enforce and not is_f:  # CALL-TIME precondition guard on analyzers
                miss = engine.precondition(pipe.domain, question, name, pipe.applied)
                if miss:
                    schema.trace(trace, "guard", f"Precondition guard: {name} needs filters {miss} first, but not filtered yet -> blocked (not executed)")
                    messages.append({"role": "tool", "content": _feedback(
                        [f"Per SOP: before {name} you MUST first filter {miss} (this is that analyzer's precondition).",
                         "Call the matching filter first, then call this analyze."], pipe)})
                    continue  # blocked — not dispatched, not in ledger

            result, step = _dispatch(pipe, name, args, ledger)
            schema.trace(trace, "tool_call", f"{name}({json.dumps(args, ensure_ascii=False)}) [{'filter' if is_f else 'analyze'}]",
                         function=name, params=args, step=step, returned=engine.summ(name, result, is_f), mode=mode)
            messages.append({"role": "tool", "content": json.dumps({"step": step, **result}, ensure_ascii=False)})
    schema.trace(trace, "decision", "Reached step limit; stop gathering")


def _final_answer(messages, trace, temp, think_label=None):
    """Final structured-answer call. think-mode gives better nested (claims) output, but qwen 4b
    sometimes emits only reasoning with EMPTY content -> retry once without think. Returns the
    parsed answer (parse_answer also tolerates the YAML-ish a no-think call can produce)."""
    r = llm.chat(messages, fmt=schema.ANSWER_SCHEMA, think=schema.FINAL_THINK, temperature=temp)
    content = (r["message"].get("content") or "").strip()
    th = (r["message"].get("thinking") or "").strip()
    if not content:
        r = llm.chat(messages, fmt=schema.ANSWER_SCHEMA, think=False, temperature=temp)
        content = (r["message"].get("content") or "").strip()
    if th and think_label:
        schema.trace(trace, "think", think_label + th, full=th)
    return schema.parse_answer(content)


def run_general(question, memory=None, dom=None, temp=0.0):
    """The general agent (no guards). If a ProceduralMemory is passed, it injects accumulated
    procedure-notes before the task and learns this task's procedure after — so across a SEQUENCE
    of tasks it evolves. (Procedural memory only: method/how-to, never findings -> no semantic drift.)"""
    dom = dom or DEFAULT_DOM
    ledger, pipe, trace = Ledger(), engine.Pipeline(dom), []
    schema.trace(trace, "question", question["text"], qid=question["id"], agent="general")
    msgs = [{"role": "system", "content": schema.sys_general(dom.role)}]
    if memory is not None:
        mem = memory.inject()
        if mem:
            schema.trace(trace, "memory", "Inject evolving procedural memory:\n" + mem)
            msgs.append({"role": "system", "content": "Your accumulated problem-solving notes (procedural memory; method only, no specific values):\n" + mem})
        else:
            schema.trace(trace, "memory", "Evolving memory empty (nothing accumulated yet)")
    else:
        schema.trace(trace, "memory", "No evolving memory (stateless)")
    msgs.append({"role": "user", "content": question["text"]})
    _gather(msgs, trace, "general", ledger, pipe, question, enforce=False, tools=_tools(dom), temp=temp)
    msgs.append({"role": "user", "content": schema.FINAL_NUDGE})
    ans = _final_answer(msgs, trace, temp)
    rec = _record("general", question, ledger, trace, ans, None)
    if memory is not None:
        note = memory.learn(question, ledger)
        if note:
            schema.trace(rec["trace"], "learn", "evolving memory append (procedural): " + note)
    return rec


def run_engineering(question, dom=None, temp=0.0, classify=True):
    dom = dom or DEFAULT_DOM
    ledger, pipe, trace = Ledger(), engine.Pipeline(dom), []
    schema.trace(trace, "question", question["text"], qid=question["id"], agent="engineering")
    # Self-classification: infer the plan (intents/scope) from the SOP — no human labels at input.
    # The downstream gates enforce against THIS inferred plan (q), not against any pre-tagged label.
    if classify:
        plan = _classify(dom, question["text"], trace, temp)
        q = dict(question, intents=plan["intents"], scope=plan["scope"])
        if not q["intents"]:   # patch 1: no SOP intent matched -> abstain (don't run unconstrained)
            schema.trace(trace, "decision", "No SOP intent matched -> abstain (the available tools cannot ground this question)")
            ans = {"abstained": True, "answer_fields": {}, "claims": [],
                   "answer_summary": "Abstain: this question maps to no SOP intent, so the available analyses cannot ground an answer."}
            return _finish_eng(question, ledger, trace, ans, q)
    else:
        q = question
    schema.trace(trace, "sop", "Injected the pipeline-template SOP manual; every analyze is checked at call-time by a precondition guard")
    msgs = [{"role": "system", "content": _sys_eng(dom)},
            {"role": "system", "content": engine.render_manual(dom)},
            {"role": "user", "content": question["text"]}]
    # engineering: per-call precondition guard on analyzers + submit completeness (inside _gather)
    _gather(msgs, trace, "engineering", ledger, pipe, q, enforce=True, tools=_tools(dom), temp=temp)
    # No analysis was possible (the SOP has no analyzer for this intent) -> SOP-mandated abstain, by
    # construction. The agent already read the manual and reasoned "must abstain"; we format it reliably
    # instead of risking a flaky structured call on an empty ledger.
    if not ledger.entries:
        reason = "; ".join(engine.boundaries(dom, q)) or "No matching analyzer can ground this question; the data cannot answer it."
        schema.trace(trace, "decision", "SOP has no matching analyzer -> abstain by rule (by construction)")
        ans = {"abstained": True, "answer_summary": "Abstain per SOP: " + reason, "answer_fields": {}, "claims": []}
        return _finish_eng(question, ledger, trace, ans, q)
    bnds = engine.boundaries(dom, q)
    note = "(The pipeline has completed per the SOP; answer from the ledger facts below.)"
    if bnds:
        note += "\nSOP boundary rules for this question (must obey; if a rule applies, abstain):\n" + "\n".join(bnds)
    final = list(msgs)
    final[0] = {"role": "system", "content": _sys_eng_final(dom)}
    final[1] = {"role": "system", "content": note}
    final.append({"role": "user", "content": schema.FINAL_NUDGE})
    ans = _final_answer(final, trace, temp, "Post-grounding reasoning: ")
    return _finish_eng(question, ledger, trace, ans, q)


def _record(label, question, ledger, trace, ans, gate):
    tm = verify_gate.traceability(ans, ledger)
    if ans.get("abstained"):
        schema.trace(trace, "conclusion", "Abstain — " + ans.get("answer_summary", "")[:160], abstained=True)
    else:
        schema.trace(trace, "conclusion", ans.get("answer_summary", "")[:200]
                     + f"  ⟨fields {json.dumps(ans.get('answer_fields', {}), ensure_ascii=False)}⟩ [traceability {tm['ratio']}]")
    if gate is not None:
        schema.trace(trace, "verify", ("PASS" if gate["passed"] else "FAIL") + " — " + gate["reason"], **gate)
    return {"agent": label, "question_id": question["id"], "abstained": bool(ans.get("abstained")),
            "answer_summary": ans.get("answer_summary", ""), "answer_fields": ans.get("answer_fields", {}),
            "call_sequence": ledger.call_sequence(), "ledger": ledger.entries,
            "traceability": tm, "gate_report": gate, "trace": trace}
