"""Render an agent run's trace as a FLAT, machine-style log.

One event per line:  [HH:MM:SS.mmm][type] - content
Event types: question | memory | reasoning | action | tool_call | tool_result | verify | conclusion | learn

Note: timestamps are real wall-clock and therefore vary run to run; the experiment's
*results* (answers / ledger / metrics) stay deterministic at temp=0 — only log times move.
"""
from __future__ import annotations

# internal trace kind -> flat log tag
KIND_TO_TAG = {
    "question": "question",
    "memory": "memory",
    "sop": "sop",               # the SOP text delivered into the agent's context (evidence)
    "guard": "guard",           # call-time precondition / submit completeness check (block + feedback)
    "decision": "action",
    "sop_rule": "action",
    "think": "reasoning",
    "tool_call": "tool_call",   # also emits a tool_result line
    "gate": "verify",
    "conclusion": "conclusion",
    "learn": "learn",
}


def _flat(text: str) -> str:
    """Collapse to a single line (mechanical log = one event per line)."""
    return " ".join(str(text).split())


def _line(ts: str, tag: str, content: str, *, full: bool, width: int = 200) -> str:
    content = _flat(content)
    if not full and len(content) > width:
        content = content[:width] + " …"
    return f"[{ts}][{tag}] - {content}"


def render_agent(rec: dict, *, full: bool = False) -> str:
    lines = [f"--- [{rec['agent'].upper()}] ---"]
    for ev in rec["trace"]:
        ts = ev.get("ts", "--:--:--.---")
        tag = KIND_TO_TAG.get(ev["kind"], ev["kind"])
        if ev["kind"] == "tool_call":
            mode = ev.get("mode", "free-choice")
            lines.append(_line(ts, "tool_call", f"{ev['msg']}  ({mode})", full=full))
            lines.append(_line(ts, "tool_result", f"[ledger#{ev.get('step')}] {ev.get('returned','')}", full=full))
        elif ev["kind"] == "verify":
            status = "PASS" if ev.get("passed") else "FAIL"
            lines.append(_line(ts, "verify", f"{status} — {ev.get('reason', ev['msg'])}", full=full))
        else:
            lines.append(_line(ts, tag, ev["msg"], full=full))
    return "\n".join(lines)


def render_transcript(rec: dict, *, max_chars: int = 2000) -> str:
    """Dump the raw messages the agent ACTUALLY received — hard evidence (not log narration).

    This is the literal input handed to the model, so it cannot be 'my prose': if the SOP
    isn't here, the agent never got it.
    """
    tr = rec.get("transcript")
    if not tr:
        return ""
    out = [f"━━━ [{rec['agent'].upper()}] INPUT TRANSCRIPT the model actually received (evidence) ━━━"]
    for m in tr:
        role = m.get("role", "?")
        content = (m.get("content") or "").strip()
        if m.get("tool_calls"):
            names = [tc["function"]["name"] for tc in m["tool_calls"]]
            content = (content + f"  «tool_calls: {names}»").strip()
        if len(content) > max_chars:
            content = content[:max_chars] + " …"
        out.append(f"⟦{role}⟧\n{content}")
    return "\n".join(out)


def render_question(qid: str, text: str, eng: dict, gen: dict,
                    *, answer_key=None, full_think: bool = False) -> str:
    head = ["=" * 72, f"QUESTION {qid}  |  {text}"]
    if answer_key is not None:
        head.append(f"ANSWER KEY: {answer_key}")
    head.append("=" * 72)
    return ("\n".join(head) + "\n\n"
            + render_agent(eng, full=full_think) + "\n\n"
            + render_agent(gen, full=full_think) + "\n")
