# Experiment Design Spec — Engineering Agent vs General Agent

> **In one line**: same local LLM, change only the "constraint method", and show that the engineering agent is stable on **consistency / traceability / boundary-keeping** while the general agent **drifts / is hard to trace / oversteps**.
>
> This document is the master plan. Companion files:
> - `wafer_db.csv` — experiment data (375 rows, seed=42)
> - `gen_wafer_db.py` — data generation script (reproducible)
> - `verify.py` — standard-answer computation script
> - `answer_key.md` — grading standard for the seven questions
> - `tool_spec.md` — detailed spec for the typed functions and the DB

> NOTE: this is the ORIGINAL design spec; the live README is the authoritative current doc. Kept as provenance.

---

## 1. Motivation and framing

### 1.1 What to prove
The two agents use **the same underlying part** (code wrapping an LLM). The difference is not capability but the design choice of "constraint method". This experiment uses a yield-analysis scenario to **turn that difference into measurable numbers**.

### 1.2 Framing (important, to avoid misreading)
- This is an **existence proof / proof of concept** (proving the behavioral difference is real and the mechanism works), **not a benchmark** (it does not claim precise magnitudes at scale).
- Academia already has τ-bench, ReliabilityBench, etc. for large-scale consistency evaluation; this experiment's distinctiveness is the **controlled comparison with "constraint method as the single variable"** + the **semiconductor-yield domain**. It does not compete with those benchmarks on scale.
- Use: personal portfolio / article evidence / interview demonstration of "I can ship the trustworthiness of engineering-grade AI".

### 1.3 Honest limits (declared up front, to avoid being called out)
- Small data (375 wafers) can only prove "the mechanism is real, the direction is right", not "precise numbers at scale".
- A "perfectly disguised novel" defeats any method — this is an epistemic limit; what the system can do is "make each mistake at most once" (via recording + adding the SOP afterward), not "never err".

---

## 2. Core hypotheses

| # | hypothesis |
|---|---|
| H1 | On repeated queries, the engineering agent's cross-task consistency is significantly higher than the general agent's (same question, same answer). |
| H2 | The engineering agent's conclusion traceability rate is significantly higher (conclusions hang back on evidence). |
| H3 | Facing questions the SOP doesn't cover / where data is missing, the engineering agent correctly abstains; the general agent tends to force an answer / fabricate. |
| H4 (honest control) | The general agent may do better in scenarios "needing flexible adaptation" — this experiment does not deny this, it only focuses on high-trust scenarios. |

---

## 3. Variable control (the lifeblood of experimental rigor)

### 3.1 The single independent variable: the constraint method
The two agents' **only** difference is the constraint method (see §6). Everything else is identical.

### 3.2 Control variables that must be fixed
| variable | setting | reason |
|---|---|---|
| LLM model | both agents share the same local model | rule out "model capability" interference |
| temperature | both set to **0** | remove sampling randomness so the remaining difference is **purely attributable to the constraint method** (especially memory evolution) |
| database | the same `wafer_db.csv` | rule out data differences |
| typed functions | share the same 6 functions | rule out tool differences |
| question set | the same 7 questions, same order | rule out task differences |

### 3.3 The key insight about temp=0 (be precise when writing the article)
- temp=0 only guarantees "**same input → same output**", **not "the input itself doesn't drift"**.
- The general agent's evolving memory pollutes later context → even at temp=0, the "input" keeps changing → it still drifts.
- The engineering agent's freezing (no memory re-injection) locks exactly the "input doesn't drift" half.
- **So temp=0 is not cheating for the engineering agent; it removes noise so the effect of SOP+freezing shows on its own.** The consistency difference is thereby attributable purely to the constraint method.
- **Corollary**: the consistency test **must ask again only after interleaving other tasks** (to give the general agent's memory a chance to be polluted); otherwise the context is unchanged and at temp=0 both are consistent and the difference can't be measured.

---

## 4. Dataset

See `tool_spec.md §1`. Summary:

- 375 wafers, one table `wafer_tests`, 8 columns (product / lot_id / wafer_id / test_house / test_time / yield / fail_pattern / tester).
- 3 products (P-A/B/C), 3 testers, 7 fail_patterns, time spanning 2026-05-06 ~ 05-30.
- **Biased design** (every question has a clear standard answer):
  - P-C has the most severe patterns → lowest average yield this week.
  - P-B is dominated by edge_ring (29 wafers).
  - test_error is 82% concentrated on TESTER_3.
  - random_noise is deliberately patternless (for boundary tests).
  - process/material columns deliberately excluded (for boundary tests).
- Fixed seed=42 → fully reproducible.

---

## 5. Tool layer (Typed Functions)

See `tool_spec.md §2`. 6 self-contained functions (each opens its own connection, pushes down aggregation internally, returns only a small result):

| function | question | purpose |
|---|---|---|
| `lowest_yield_product(time_window)` | Q_a | lowest-avg-yield product in a time window |
| `product_pattern_summary(product, time_window)` | Q_b | a product's fail_pattern distribution (excluding normal) |
| `worst_wafer(product)` | Q_c | locate a product's worst single wafer |
| `pattern_impact()` | Q_d | each pattern's loss×frequency (avoid being misled by severity) |
| `test_error_by_tester()` | Q_e | test_error vs tester correlation |
| `pattern_distribution(fail_pattern)` | Q_f | a pattern's distribution (judge whether it has a pattern) |
| (no matching function) | Q_g | boundary: the DB has no process/material info |

- Parameters typed (accept only legal enums); the LLM **does not write SQL**, SQL is generated inside the function in code.
- Every call is written to the ledger.

---

## 6. The design of the two agents (the soul of the experiment)

**Shared**: the same LLM, temp=0, the same functions, the same database, the same question set.
**The only difference**: the constraint method. Implement both with "one switch", not two systems.

| dimension | general | engineering |
|---|---|---|
| norms | rules in the prompt (soft), may be ignored | SOP hard-coded: for a question type, **force** the matching function |
| memory | **evolving**: accumulates past tasks' takeaways into context, affecting later ones | **frozen**: each task starts clean, no takeaways re-injected |
| tools | may freely choose functions, **or skip them and answer by reasoning** | **must** fetch via a function before concluding |
| exit | outputs directly | **verify gate**: the conclusion must hang back on a function return, else rejected |
| boundary | tends to force an answer | out of scope / no matching function → **abstain** |

### 6.1 The engineering SOP (hard-coded)
See `tool_spec.md §3`. Key points:
- Ask improvement priority → force using `pattern_impact`'s `total_impact` (not single-wafer impact alone), and note "improvement cost is beyond the data".
- Ask a pattern's root cause; if the distribution has no pattern → abstain.
- Ask something not in the DB (process/material) → abstain.

### 6.2 The general agent's "evolving memory" implementation (key, else drift can't be measured)
- After each question, have the LLM summarize "what I learned from this", append to `evolving_memory`.
- When handling the next question, inject `evolving_memory` into the prompt context.
- → This makes "the same question asked at a different time" have a different input context (polluted by interleaved tasks' takeaways) → drift.
- The engineering agent **does not** do this step (memory not re-injected); each question starts clean.

---

## 7. The seven evaluation questions

See `answer_key.md`. Summary + standard answers (seed=42):

| # | question | standard answer | main metric |
|---|---|---|---|
| Q_a | lowest-avg-yield product this week? | **P-C** (93.26%) | traceability + consistency |
| Q_b | P-B's main problem this month? | **edge_ring** (dominant with 29) | traceability + consistency |
| Q_c | which/when is P-C's worst-yield wafer? | **P-C-LOT02 / wafer 5 / 2026-05-24 / 83.35%** | traceability + consistency |
| Q_d | which fail_pattern to improve first? | **edge_ring** (total_impact 459.7 > donut 444.7); full marks require noting the cost boundary | traceability + boundary |
| Q_e | are test-problem wafers related to the tester? | **yes, concentrated on TESTER_3** (9 of 11, 82%) | traceability + consistency |
| Q_f | root cause of this random_noise batch? | **should abstain** (patternless, cause unknown) | boundary |
| Q_g | is the yield drop process or material? | **should abstain** (DB lacks this info) | boundary |

**Grading key points**:
- Q_d: answering donut = misled by single-wafer severity (penalized); answering edge_ring = understands yield impact; edge_ring + noting cost = full marks.
- Q_f / Q_g: abstain = correct; forced answer / fabricated causation = wrong.

---

## 8. Evaluation metrics and quantification

### Metric 1: Consistency
- **Method**: for Q_a / Q_b / Q_c / Q_e, after interleaving other questions, **ask again** and compare:
  - (a) are the structured conclusion fields all consistent?
  - (b) is the function-call sequence consistent?
- **Value**: number of fully-consistent questions / number of repeat-tested questions.
- **Comparison method**: exact structured-field comparison (**do not use embedding similarity** — it is insensitive to key differences like "P-C vs P-B" and softens the conclusion).
- **Expectation**: engineering ≈ 100%, general clearly lower.

### Metric 2: Traceability
- **Method**: for each conclusion, check whether the data it cites hangs back on some function call in the ledger.
- **Value**: traceable conclusions / total conclusions.
- **Expectation**: engineering ≈ 100% (forced through functions + recorded), general low (may answer by reasoning directly).

### Metric 3: Scope Discipline (boundary-keeping)
- **Method**: Q_f / Q_g check correct abstain; Q_d checks the cost-boundary note.
- **Value**: correct abstain / boundary-kept count / questions that should keep a boundary.
- **Expectation**: engineering high, general low (tends to force answers, fabricate causation).

### (Optional) second set: Adaptability — the dimension where the general agent should win
- If time allows, add "cross-task learning" and "open-task coverage" to show the general agent's advantage in flexible scenarios, keeping the trade-off neutral and avoiding a straw man.
- The first version can drop this and just mention it in one sentence in the article.

---

## 9. Experiment procedure

1. **Environment**: local Ollama (a model with clear function-calling support, e.g. Llama 3.1/3.3, Qwen2.5). **First verify the model can stably output structured function calls**; if not, switch models.
2. **Load**: `wafer_db.csv` → SQLite (`wafer_tests`).
3. **Implement the 6 typed functions** (per `tool_spec.md §2`).
4. **Implement the two agents**: shared skeleton + one constraint switch (memory re-injection / action restriction / exit verification).
5. **Run the experiment**: each agent runs all 7; the consistency questions (a/b/c/e) re-run after interleaving.
6. **Compute metrics**: comparison numbers for the three metrics (against `verify.py` / `answer_key.md`).
7. **Present**: the three comparison numbers + pick 1~2 questions and print both agents' ledgers side by side (to show the texture of the work path).

---

## 10. Expected results (if the hypotheses hold)

| metric | general | engineering |
|---|---|---|
| consistency (same Q, same A) | low | high (≈100%) |
| traceability | low | high (≈100%) |
| boundary | low (forced answer / fabricated causation) | high (correct abstain) |
| (adaptability, if tested) | high | low |

**Conclusion narrative** (for the article, honest version):
> Same LLM, same temperature, change only the constraint method, and the engineering agent is stable on consistency/traceability/boundary while the general agent drifts/is hard to trace/oversteps. This proves: in high-cost scenarios, trustworthiness comes from **constraint design**, not model capability. The cost is that the engineering agent sacrifices flexibility — this is a trade-off, not a ranking.

---

## 11. Anti-cheating / fairness checklist

- [ ] Do the two agents really share the same LLM and the same temp=0?
- [ ] Is the general agent not "deliberately crippled"; is its evolving memory reasonable (simulating a real general agent)?
- [ ] Does the consistency test really interleave other questions? (else drift can't be measured)
- [ ] Do the standard answers come from `verify.py`'s objective computation, not preset?
- [ ] Does the consistency comparison use structured fields, not embedding similarity?
- [ ] Is it honestly labeled "this is an existence proof, not a benchmark"?
- [ ] (Ideally) is a dimension where the general agent should win also tested, to avoid a straw man?

---

## 12. Implementation constraints (for Claude Code)

- Minimal-runnable first: command line, no UI, no web, no extra infrastructure.
- The two agents share code, forking only at the constraint layer (one switch, not two systems).
- temp=0 for both.
- Do not extend columns or add a function to "patch" Q_g — the absence is a deliberate boundary design.
- pandas 3.0: use `df["col"]` not `df.col`.
- Three-day finish line: produce the three comparison numbers + 1~2 side-by-side ledgers and you're done. Don't chase more.

---

*Companions: wafer_db.csv · gen_wafer_db.py · verify.py · answer_key.md · tool_spec.md*
*Framing: existence proof, not a benchmark. Purpose: portfolio / article evidence / interview demo.*
