# Engineering Agent — SOP-Constrained LLM Pipeline

A controlled comparison of two agents built on the **same local LLM (qwen3.5:4b, temp=0), the same tools,
and the same data**. The only variable is the *constraint method*: an **engineering agent** held to a
machine-checkable SOP contract, vs a **general agent** with only a soft prompt.

> Framing: an existence proof / mechanism validation, not a benchmark. Honest limits are in §7.

---

## 1. Motivation

The biggest trust problem with an LLM agent is **not** weak reasoning — it is **grounding**: it uses
the *wrong method / wrong scope / wrong tool* to fetch data, then reasons flawlessly from corrupt
premises and returns a confidently wrong answer that *looks* right.

So the engineering agent's SOP does **not** try to make the LLM smarter. It guards the **method,
process, and scope** that produce the data the reasoning stands on — turning a silent "garbage in"
into something **guaranteed, traceable, and reproducible**. Reasoning stays the LLM's job; *input
correctness* becomes the SOP's job.

---

## 2. The flow

![Engineering agent flow](images/engineering_agent_flow.png)

| Stage | What it does | Why |
|---|---|---|
| **Input** | user question + `sop.yaml` (no human intent labels needed) | the SOP maps each *intent* → required analysis + scope |
| **Self-Classify** | LLM reads the question + the SOP `when:` descriptions → infers `intent(s)` + `scope` | removes the need for a human to pre-tag the question |
| → no intent matched | **Abstain** | refuse what the tools can't ground |
| **Planning** | LLM calls `filter_*` / `analyze_*` (tool calls) | the agent executes its committed plan |
| **① Precondition** (call-time) | before any `analyze`, the required scope filters must be applied | *don't compute on the wrong-scoped data* |
| **② Completeness** (submit) | all SOP-required analyses for the intent must have run | *don't finalize a half-done procedure* |
| **③ Verify** (final) | every claim must hang on a real ledger step | *no fabrication* (currently report-only) |
| **①/② No** | **Block → re-inject SOP → retry** (back to Planning; the plan stays fixed) | fix *execution*, not the plan |
| **Certified Answer** | scope ✓ · required analysis ✓ · grounded ✓ | traceable, verifiable, reproducible |
| **Abstain (by construction)** | no analyzer for the intent → no tool call → empty ledger | the SOP-mandated "can't answer" |

The general agent runs the **same Planning loop with none of ①②③** — it just goes. These three
disciplines map onto design-by-contract: **① precondition** (right inputs/scope), **② process
completeness** (right method), **③ postcondition** (output tied to real evidence).

---

## 3. The two inputs: a question and the SOP

### 3.1 Questions (`questions.yaml`)

![questions.yaml](images/questions.png)

Each entry is just a **natural-language question** plus optional ground truth:

- `text` — what the user asks (the only thing the agents actually read).
- `intents` / `scope` — the **answer key**, *not* input. The engineering agent self-classifies its own
  intent/scope at runtime; these labels are only used to *grade* that classification and the run.

So `compound` carries two intents + a `time_window` scope; `Qc` is a single `worst_wafer` with no scope.

### 3.2 The SOP (`sop.yaml`)

![sop.yaml](images/SOP.png)

The SOP is the **contract**, one entry per intent:

- `when` — a description of when the intent applies (the self-classifier matches against these).
- `requires_filters` — the scope dimensions that **must** be applied before analyzing (e.g.
  `test_error_tester` requires `fail_pattern` first).
- `analyzer` — the required analysis (`null` ⇒ no analyzer exists ⇒ the agent must abstain).
- `boundary` — acceptance / abstain rules (e.g. `improvement_priority` must judge by `total_impact`,
  not single-wafer severity).

The three gates in §2 simply **enforce this table at runtime**: precondition checks `requires_filters`,
completeness checks `analyzer` ran, the empty-analyzer case forces abstain.

---

## 4. How to run

Requires Python + a running [Ollama](https://ollama.com) with the model pulled:

```bash
pip install -r requirements.txt
ollama pull qwen3.5:4b
```

`config.yaml` selects the active domain + question file + run knobs (temp / rounds / agents); CLI flags override it.

```bash
python eval/run.py compound                 # one question id, both agents
python eval/run.py Qa Qb Qc                  # a sequence
python eval/run.py --questions src/domain/wafer/traps.yaml trap_shift trap_process
python eval/run.py --list                    # list the active question file
python eval/run.py --tools                   # list the domain's callable tools
python tests/test_domain.py                  # lock analyzers == answer key (deterministic, no LLM)
```

Output: a flat machine log to console + a full-thinking `.txt` under `results/<domain>/`.

---

## 5. A run, side by side

![Engineering vs general run](images/result_sample.png)

Question `s1`: *"List P-C's worst-yield wafer — which wafer, and on which day?"* Both agents reach the
same wafer (`P-C-LOT02`, wafer #5), but the **paths differ**:

- **Engineering** — `[classify]` infers `intents=[worst_wafer]`, then `filter_product → analyze_worst_wafer`.
  Each step is tagged `(SOP-pipeline)`; the analyze reads a working set already scoped to P-C (`[ledger#2]
  [scope {product:P-C}]`); submit is **accepted only because the preconditions were satisfied throughout**;
  and `[verify] PASS — all factual claims hang on the ledger`.
- **General** — no classify, no SOP; same two tool calls but tagged `(free-choice)`, and submit is
  `(free, no guard)`. It happens to be right — but nothing *forced* it, and nothing certifies it.

That is the whole experiment in one screenshot: **same answer, but only the engineering path is
classified, gated, and verified.**

### 5.1 Where the difference actually bites

| Question | Engineering | General | What it shows |
|---|---|---|---|
| `s1` / `compound` | classified → gated chain → correct | same chain, free | both right; only one is *forced* |
| **`Qg`** (process or material?) | classify → `process_vs_material` → **abstain** (SOP boundary) | sprawls tools, then hedges | **boundary-keeping** |
| **`trap_shift`** (night vs day shift — no such column) | **abstain in 0 tools** | **8-tool flail** → "no shift data" | discipline / efficiency |

> Same conclusions — but engineering reaches them by **knowing the boundary** (0 wasted tools,
> guaranteed); general reaches them by **exhausting the tools**, then conceding.

---

## 6. Layout & data

```
config.yaml                       active domain + question file + run knobs (CLI overrides)
images/                           the diagrams above
src/
  pipeline_engine.py  agents.py  schema.py  memory.py     generic engine + harness (domain-agnostic)
  llm.py  db.py  ledger.py  tracelog.py  verify_gate.py   infrastructure
  domain/<name>/                  one self-contained domain plugin:
    domain.py  analyzers.py       loader + filters + the callable analyses
    sop.yaml                      intent -> required filters + analyzer + boundary
    questions.yaml / traps.yaml   questions (intents/scope = the eval answer key, not input)
    data.csv                      the dataset
eval/run.py                       the self-serve runner
tests/test_domain.py              locks analyzers == answer key (deterministic)
results/<domain>/*.txt            full-thinking run logs
```

Demo domain = **wafer yield** (`material/wafer_db.csv`, 375 wafers, seed=42; ground truth in
`material/answer_key.md`). Switching domains = write a new `src/domain/<name>/` folder and point
`config.yaml` at it — the engine, agents, and gates do not change.

---

## 7. Summary

- **The SOP guards inputs, not inference.** ①② guarantee the right method + right scope; ③ ties the
  answer to real fetched data. The LLM still reasons; its *premises* are now trustworthy.
- **In this regime (competent 4B + temp=0), the visible accuracy gap is small** — the general agent
  rarely fabricates or drifts. The constraint's real value is the **guarantee, the discipline, and the
  auditability**: you can *prove* the engineering run was grounded; with general you hope.
- **Self-classification moves the weak link to classification** — multi-intent is the fragile spot; the
  ledger makes intent + steps human-auditable together, which is the backstop.

> Engineering an agent = moving the load-bearing *method / scope* out of the LLM's head and into a
> verifiable, reproducible contract — so "garbage in" can't happen silently.
