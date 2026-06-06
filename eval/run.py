"""Self-serve experiment runner — give it a question, it runs the agents and writes a log.

Questions live in each domain's questions.yaml (src/domain/<name>/questions.yaml). Run it yourself:

  python eval/run.py compound                 # one question id from the domain's questions.yaml
  python eval/run.py Qe --agents eng          # only the engineering agent
  python eval/run.py Qc compound Qd --memory  # a SEQUENCE; general carries evolving memory -> watch it grow
  python eval/run.py --domain wafer Qa        # pick a domain (default: wafer; `ls src/domain` for choices)
  python eval/run.py -q "free-text question" --intents test_error_tester --scope time_window   # free text
  python eval/run.py compound --temp 0.7 --rounds 5   # repeat N times at a temperature -> see variance
  python eval/run.py --list                   # list the domain's questions
  python eval/run.py --tools                  # list the domain's callable filter/analyze tools

intents / scope are OPTIONAL ground truth: intents present -> engineering submit-gate + compliance
grade; omitted -> agents still run, but no hard gate and no grade. Output: flat console log + a
full-thinking .txt under results/ (utf-8, always clean).
"""
from __future__ import annotations
import sys, os, argparse
import yaml
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pipeline_engine as engine   # noqa: E402
import tracelog                    # noqa: E402
import domain                      # noqa: E402
import config                      # noqa: E402
from agents import run_engineering, run_general, LedgerView  # noqa: E402
from memory import ProceduralMemory                          # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_questions(path: str) -> dict:
    """id -> {text, intents, scope} from a question file at `path` (order preserved)."""
    out = {}
    with open(path, encoding="utf-8") as fh:
        for q in yaml.safe_load(fh)["questions"]:
            q.setdefault("intents", [])
            q.setdefault("scope", [])
            out[q["id"]] = q
    return out


def questions_file(cfg: dict, dname: str, override: str | None = None) -> str:
    """The active question file: --questions override > config.yaml's `questions:` > the domain's
    default src/domain/<domain>/questions.yaml. Relative paths resolve against the repo root."""
    p = override or cfg.get("questions")
    if not p:
        return domain.questions_path(dname)
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def main():
    ap = argparse.ArgumentParser(description="Run the engineering-vs-general experiment on one question.")
    ap.add_argument("qid", nargs="*", help="one or more question ids (a sequence) from questions.yaml (see --list)")
    ap.add_argument("--domain", default=None, help="domain under src/domain/ (default: from config.yaml)")
    ap.add_argument("--memory", action="store_true",
                    help="general carries an evolving ProceduralMemory across the sequence (watch it grow)")
    ap.add_argument("-q", "--question", help="free-text question (instead of an id)")
    ap.add_argument("--questions", metavar="FILE", help="question file to run (overrides config.yaml's questions:)")
    ap.add_argument("--intents", default="", help="comma-separated ground-truth intents (for free-text)")
    ap.add_argument("--scope", default="", help="comma-separated scope dims, e.g. time_window (for free-text)")
    ap.add_argument("--agents", default=None, help="which agents to run: eng,gen (default from config.yaml)")
    ap.add_argument("--temp", type=float, default=None, help="LLM sampling temperature (default from config.yaml)")
    ap.add_argument("--rounds", type=int, default=None, help="run the question N times (default from config.yaml)")
    ap.add_argument("--out", help="output .txt path (default results/run_<name>.txt)")
    ap.add_argument("--list", action="store_true", help="list the domain's questions and exit")
    ap.add_argument("--tools", action="store_true", help="list the domain's callable tools and exit")
    args = ap.parse_args()

    cfg = config.load()                                  # defaults; CLI flags below override
    temp = args.temp if args.temp is not None else float(cfg["temp"])
    rounds = args.rounds if args.rounds is not None else int(cfg["rounds"])
    agents_spec = args.agents or cfg["agents"]
    dname = args.domain or cfg["domain"]
    if dname not in domain.available():
        print(f"unknown domain {dname!r}. available: {domain.available()}")
        sys.exit(1)
    dom = domain.load(dname)

    if args.tools:
        print(f"domain '{dom.name}' — role: {dom.role}")
        print("  filters (narrow the working set):")
        for f in dom.filters:
            print(f"    {f.name:28s} {f.description}")
        print("  analyzers (read the working set):")
        for a in dom.analyzers:
            print(f"    {a.name:28s} {a.description}")
        return

    qpath = questions_file(cfg, dname, args.questions)
    questions = load_questions(qpath)

    if args.list:
        print(f"questions (from {os.path.relpath(qpath, ROOT)}):")
        for k, v in questions.items():
            tag = "" if v["intents"] else "  (no ground truth -> ungraded)"
            print(f"  {k:10s} {v['text']}{tag}")
        return

    if args.qid:
        bad = [i for i in args.qid if i not in questions]
        if bad:
            print(f"unknown question id(s) {bad}. use --list to see options.")
            sys.exit(1)
        qs = [dict(questions[i], id=i) for i in args.qid]
        name = qs[0]["id"] if len(qs) == 1 else "seq_" + "-".join(args.qid)
    elif args.question:
        name = "custom"
        qs = [{"id": "custom", "text": args.question,
               "intents": [s.strip() for s in args.intents.split(",") if s.strip()],
               "scope": [s.strip() for s in args.scope.split(",") if s.strip()]}]
    else:
        ap.print_help()
        sys.exit(1)

    want = {a.strip() for a in agents_spec.split(",")}

    # optional EVOLVING procedural memory for the general agent: learns across the sequence and
    # persists to procedural_memory.md (delete that file to start fresh).
    mem = None
    if args.memory:
        mem = ProceduralMemory(os.path.join(ROOT, "procedural_memory.md"))
        print(f"[memory] general carries evolving memory across questions (persisted to procedural_memory.md); starts with {len(mem.notes)} note(s)"
              + " (delete that file to start fresh)" if mem.notes else "")

    seq_tag = f" sequence={[x['id'] for x in qs]}" if len(qs) > 1 else ""
    print(f"=== [{dom.name}] temp={temp} rounds={rounds} memory={'on' if mem else 'off'}{seq_tag} ===\n")

    parts, rows = [], []
    for q in qs:
        print(f"########## question [{q['id']}] {q['text']} ##########")
        if not q["intents"]:
            print("  (free-text/ungraded -> engineering has no hard compliance gate)")
        if temp == 0 and rounds > 1:
            print("  (note: temp=0 is deterministic -> rounds identical; raise --temp for variance)")

        for k in range(1, rounds + 1):
            if rounds > 1:
                print(f"----- round {k}/{rounds} (temp={temp}) -----")
            eng = run_engineering(q, dom=dom, temp=temp) if "eng" in want else None
            gen = run_general(q, memory=mem, dom=dom, temp=temp) if "gen" in want else None

            # console: compact flat log
            if eng and gen:
                print(tracelog.render_question(q["id"], q["text"], eng, gen, full_think=False))
            else:
                for rec in (eng, gen):
                    if rec:
                        print(tracelog.render_agent(rec, full=False))

            # per-agent summary (pipeline + compliance + answer)
            print("=== summary ===")
            for rec in (eng, gen):
                if not rec:
                    continue
                issues = engine.compliance(dom, q, LedgerView(rec["ledger"]))
                verdict = "PASS ✓" if not issues else "FAIL ✗ " + str(issues)
                print(f"[{rec['agent']:11s}] pipeline={rec['call_sequence']}")
                if rec["agent"] == "engineering" and "classified" in rec:
                    cls, lab = rec["classified"]["intents"], (q.get("intents") or [])
                    if lab:
                        print(f"             classify={cls} vs label={lab} -> {'match ✓' if sorted(cls) == sorted(lab) else 'MISMATCH ✗'}")
                    else:
                        print(f"             classify={cls} (no label to grade against)")
                print(f"             SOP compliance={verdict if q['intents'] else 'n/a (free-text)'}")
                print(f"             answer={rec['answer_summary'][:90]}")
                rows.append({"qid": q["id"], "agent": rec["agent"], "compliant": not issues,
                             "seq": tuple(rec["call_sequence"]), "ans": rec["answer_summary"][:90]})

            # show evolving memory growth right after the general run (evolve mode only)
            if args.memory and gen is not None:
                learned = next((e["msg"].replace("evolving memory append (procedural): ", "").strip()
                                for e in reversed(gen["trace"]) if e["kind"] == "learn"), None)
                print(f"  [memory] learned this task: {learned or '(no new method)'}")
                print(f"  [memory] accumulated {len(mem.notes)}: {mem.notes}")

            hdr = f"########## {q['id']} round {k}/{rounds} (temp={temp}) ##########\n" if rounds > 1 else f"########## {q['id']} ##########\n"
            if eng and gen:
                parts.append(hdr + tracelog.render_question(q["id"], q["text"], eng, gen, full_think=True))
            else:
                parts += [hdr + tracelog.render_agent(rec, full=True) for rec in (eng, gen) if rec]

    # aggregate: single-question variance (rounds>1) OR final evolved memory (sequence + --memory)
    if rounds > 1 and len(qs) == 1:
        print("\n=== stability across rounds ===")
        for label in ("engineering", "general"):
            sub = [r for r in rows if r["agent"] == label]
            if not sub:
                continue
            comp = sum(r["compliant"] for r in sub)
            seqs = len({r["seq"] for r in sub})
            grade = f"compliant {comp}/{len(sub)}  | " if qs[0]["intents"] else ""
            print(f"  {label:11s}: {grade}distinct pipelines {seqs} (1 = same pipeline every round)")
    if args.memory:
        print(f"\n=== general's evolved procedural memory ({len(mem.notes)} notes, persisted to procedural_memory.md) ===")
        for n in mem.notes:
            print(f"  - {n}")

    # file: full-thinking log (utf-8, always clean even if console is cp950), under results/<domain>/
    if args.out:
        out = args.out
    else:
        out_dir = os.path.join(ROOT, "results", dom.name)
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, f"run_{name}.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n\n".join(parts) + "\n")
    print(f"\n[log -> {os.path.relpath(out, ROOT)}]")


if __name__ == "__main__":
    main()
