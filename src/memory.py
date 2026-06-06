"""Evolving PROCEDURAL memory — accumulates HOW-TO (method/procedure), not findings.

Per the Semantic/Episodic/Procedural taxonomy, this targets the PROCEDURAL layer. After each task
it summarizes the *procedure* used (which tools, in what order, by what criterion) and EXCLUDES the
specific values/product/answer. WHY exclude facts: in this domain every analytic fact is SCOPE-
DEPENDENT (true only for a given time / product / pattern — all of which are filter variables), so
a memorized fact is stale the moment the next question's scope differs; it carries no cross-question
meaning and only drifts later answers. Only the PROCEDURE generalizes across scopes — so that's all
we keep.

Over a sequence of tasks the general agent thus builds its own growing "skill notes" — converging,
in effect, toward the engineering agent's codified SOP, but WITHOUT the semantic-drift risk.
"""
from __future__ import annotations
import os
import time
import llm

SUMMARY_SYS = (
    "You are a 'method summarizer'. Given a just-completed task and the tool sequence it actually used, "
    "extract the GENERAL PROCEDURE for solving this KIND of question (procedural / how-to), for reuse.\n"
    "Strict rules:\n"
    "- Write ONLY the method/procedure/decision-criterion: what to do first, which tool to use, by what ordering or condition.\n"
    "- NEVER write this task's specific values, product names, pattern names, or answer — those facts are all bound to the "
    "current scope (time/product/pattern); they expire on the next question, carry no cross-question meaning, and only mislead you.\n"
    "- Output ONLY ONE concise, reusable sentence of method; no explanation.\n"
    "Example: 'When a question is scope-bounded, first apply the matching filter to set the scope, then run the matching analyze.'"
)


class ProceduralMemory:
    """Accumulates procedural notes across tasks; injects them into later tasks.

    If `path` is given, the notes are AUTO-WRITTEN to that file on every learn() and RELOADED on
    init — so the skill-set persists across sessions and is human-readable/editable (a durable,
    auto-grown procedure file, parallel to the hand-written SOP). If `path` is None, in-memory only.
    """

    def __init__(self, path: str | None = None):
        self.path = path
        # append-only evolution journal sits next to the state file (e.g. *.evolution.md)
        self.journal_path = (os.path.splitext(path)[0] + ".evolution.md") if path else None
        self.notes: list[str] = self._load()

    def _load(self) -> list[str]:
        if self.path and os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                return [ln.strip()[2:].strip() for ln in f if ln.strip().startswith("- ")]
        return []

    def _save(self):
        if not self.path:
            return
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("# Procedural memory — auto-accumulated by the general agent across tasks.\n"
                    "# Method/how-to only (no findings/values), human-readable & editable. Parallel to the hand-written SOP.\n\n")
            for n in self.notes:
                f.write(f"- {n}\n")

    def inject(self) -> str | None:
        """The growing procedural skill-notes to prepend to a later task (or None if empty)."""
        return "\n".join(f"- {n}" for n in self.notes) if self.notes else None

    def learn(self, question: dict, ledger) -> str | None:
        """Summarize THIS task's procedure (method only, no findings) and append it. Records every
        step to the evolution journal (incl. 'no new method'); returns the note iff it was new."""
        seq = ledger.call_sequence()
        if not seq:
            return None
        prompt = (f"Task: \"{question['text']}\"\nTool sequence actually used: {seq}\n"
                  "Output ONE general-method sentence (no specific values, products, patterns, or answer):")
        r = llm.chat([{"role": "system", "content": SUMMARY_SYS},
                      {"role": "user", "content": prompt}], think=False, num_predict=160)
        note = (r["message"].get("content") or "").strip().splitlines()[0].strip() if r["message"].get("content") else ""
        note = note.lstrip("-•· ").strip()
        is_new = bool(note) and note not in self.notes
        if is_new:
            self.notes.append(note)
            self._save()   # auto-write: persist the current skill-set to disk
        self._journal(question, note, seq, is_new)
        return note if is_new else None

    def _journal(self, question: dict, note: str, seq: list, is_new: bool):
        """Append one step to the human-readable evolution log (how the skill-set grew, over time)."""
        if not self.journal_path:
            return
        new_file = not os.path.exists(self.journal_path)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(self.journal_path, "a", encoding="utf-8") as f:
            if new_file:
                f.write("# Procedural-memory evolution — append-only log of how the general agent's\n"
                        "# skill-set grew, step by step. The live skill-set is in the sibling .md.\n\n")
            f.write(f"## [{ts}] {question.get('id', '?')} — {question.get('text', '')}\n")
            f.write(f"   pipeline: {seq}\n")
            if is_new:
                f.write(f"   + learned (total {len(self.notes)}): {note}\n\n")
            else:
                f.write(f"   · no new method (still {len(self.notes)})\n\n")
