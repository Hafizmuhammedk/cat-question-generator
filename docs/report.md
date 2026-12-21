# AthenaPrep Assignment Report
## CAT Quantitative Aptitude Question Generator — Retrieval & Evaluation

**Candidate:** Hafis Muhammed K  
**Assignment:** AI Engineer – Retrieval & Evaluation, AthenaPrep  
**Repository:** https://github.com/Hafizmuhammedk/cat-question-generator  
**Due:** 23 December 2026  
**Status at writing:** Prototype, sample batch, seeded-fault evaluation and duplicate-probe evaluation complete. **Human blind labelling is pending** — see Section 8. No human-label results are claimed in this report.

---

## 1. Summary

This prototype generates CAT-style Quantitative Aptitude (Quant) questions with an LLM, then tries to prove each question wrong before a person sees it. Generation is the easy part; the work is in validation, retrieval grounding, and evaluation.

A 30-question batch was generated and run through the full pipeline:

| Decision | Count |
|---|---:|
| `auto_pass` | 8 |
| `needs_review` | 15 |
| `auto_reject` | 7 |
| **Total** | **30** |

The sample questions, with the pipeline's flags under each one, are in `samples/questions.md`; the structured output is in `samples/questions.jsonl` (30 records). Evaluation results are in `samples/eval_summary.md` and `samples/eval_results.json`.

The design principle throughout: **the LLM does the parts that need judgement — writing, re-solving, grading — and everything that can be plain code is plain code**: running solution code, comparing numbers, thresholds, and the final decision. Every decision is therefore explainable from recorded flags and evidence.

Scope note: the prototype covers Quant (Arithmetic, Algebra, Number System, Geometry, Modern Math). VARC and DILR are not implemented; the validation approach for Quant relies on recomputable numeric answers, which does not transfer directly to verbal or data-interpretation items.

## 2. Deliverables map

| Assignment deliverable | Where it is |
|---|---|
| Working prototype | `backend/qgen/` (Python, CLI `qgen`), `frontend/` (React review console) |
| 20+ sample questions with solutions | `samples/questions.md` — 30 questions with options/answers, explanations, and pipeline flags |
| Structured output | `samples/questions.jsonl`; Pydantic schemas in `backend/qgen/schemas.py` |
| Validation / retrieval architecture | Section 3–5 of this report; README |
| Evaluation rubric / results | Section 6–7; `samples/eval_summary.md`, `samples/eval_results.json` |
| Error analysis | Section 7 |
| Human-review recommendation | Section 8 |
| Documentation | Repository README + this report (PDF) |

## 3. Architecture

```
spec (topic, subtopic, difficulty, MCQ or TITA)
  -> retrieve 3 AQuA-RAT exemplars + concept notes for the subtopic
  -> LLM writes: stem, options, key, explanation, solution_code, concepts
  -> structural check            stop here on a hard failure
  -> run solution_code once in the sandbox
  -> answer key    sandbox value vs key vs a blind re-solve
  -> ambiguity     two options match the computed value? + LLM judge
  -> duplicates    nearest AQuA problems and earlier generated questions
  -> difficulty    LLM rates it against the rubric
  -> explanation   LLM scores correctness, completeness, clarity
  -> decision      auto_pass | needs_review | auto_reject, with reasons
```

Batch planning (`plan_specs`) spreads a batch evenly: with 30 questions, every topic gets 6, every difficulty gets 10, and about a quarter are TITA (type-in-the-answer). It takes a seed, so the same batch plan can be rebuilt.

Each question costs five LLM calls: generate, blind solve, and three judges. Responses are cached on disk by prompt, model and settings, so re-running validation/evaluation on an existing batch costs no new calls for cached prompts. A run cut short by a quota error keeps completed work in a `.part` file and leaves any earlier batch alone.

## 4. Retrieval

The reference index holds **3,508 AQuA-RAT problems** and **26 short concept notes** written for this project, one per subtopic. It is stored in Chroma and embedded locally with `bge-small-en-v1.5` through fastembed, so retrieval is free, offline, and does not consume LLM rate limit. AQuA-RAT data is downloaded by `qgen ingest` and is not stored in the repository (Apache License 2.0; Ling et al., 2017).

The index does three jobs:

1. **Exemplars** — the generator sees three nearby AQuA problems as style references.
2. **Grounding** — concept notes give the formulas for the subtopic.
3. **Duplicate detection** — every generated question is compared with the nearest AQuA problems and with questions generated earlier in the batch.

Retrieved text is treated as untrusted input: exemplars and notes are wrapped in tags, the prompt instructs the model to treat them as data, and any tag inside them that could close the fence early is removed.

Two retrieval bugs found and fixed during development are documented in the README: Chroma's relevance-score search over a cosine collection returns a *distance* (lower = closer), which was initially ranked as a similarity; and about 1 in 60 AQuA records write options as `A)A)12`, which the parser now strips.

## 5. Validation

### 5.1 Structural checks (no LLM)
Four distinct options, a valid key, numeric TITA answers, and rejection of catch-all options such as "none of these". Options are compared as numbers too, so `0.5` and `1/2` count as duplicates. A structural failure stops the pipeline early, so it costs no LLM calls. In the sample batch, one question was auto-rejected this way: options A and C were both `3`.

### 5.2 Solution sandbox
Every generated question carries Python `solution_code` that computes its answer. That code is untrusted, so it runs through four layers:

1. An AST check allowing only attributes from an explicit list.
2. A separate harness process with restricted builtins, no environment variables, and sympy's string parser switched off (it ends in `eval`).
3. On macOS, the OS sandbox (`sandbox-exec`, deny by default): no network, no file writes, no child processes, no reading the home folder. Without this layer the code refuses to run (fail closed). On Linux, the pipeline should run in a container with no network.
4. CPU, time and memory limits, including a parent-process watchdog that kills the child past 512 MB physical footprint.

Early versions of the sandbox were escapable three ways (generator-frame walking, `sympy.sympify`, `sympy.external.import_module`); each is now a regression test. The lesson recorded in the README: a pure-Python sandbox only slows an attacker down, so the OS sandbox is the layer actually relied on.

### 5.3 Answer-key check
Two independent signals are compared with the key:

- **Code** — the question's own `solution_code`, run in the sandbox.
- **Blind solve** — a separate LLM call that sees the question and options but not the key, and writes its own solution code, also sandboxed.

The key is rejected only when **both** signals agree it is wrong, because a single dissent could be either side slipping. One dissent, or no usable computed value, sends the question to human review.

A key finding from the first real batches: **code written in the same call as the key is not independent of it.** When the generator's maths slipped, it sometimes changed the numbers in its code to reach its own wrong key (stem said 310 litres, code used 315; stem said 9^99, code computed 9^97; one "solution" was just `P = 10000`). The check therefore lists every number in the code that the question never mentions; unexplained numbers disqualify the code as evidence. On both batches this flagged the five bent solutions and two broken questions, and nothing else.

MCQ matching respects printed precision: `33.33%` matches 100/3 but `33.4` does not. TITA answers must match exactly.

### 5.4 LLM judges
Three judges return small structured verdicts; code turns verdicts into flags, keeping thresholds in Python:

- **Ambiguity** — if the sandboxed value matches two options, the question is rejected regardless of the judge. Otherwise the judge looks for missing facts and phrases with two readings; problems go to review.
- **Difficulty** — the judge counts steps and concepts, then picks easy/medium/hard against the rubric. One level off target is recorded as information; two levels off goes to review. CAT difficulty is fuzzy, so one-level disagreement is deliberately not escalated.
- **Explanation** — correctness, completeness and clarity each scored 1–5. Any score of 2 or lower goes to review, as does an explanation that does not end at the keyed answer.

### 5.5 Duplicate check
Two signals are combined because neither works alone: embedding cosine similarity and token-set text overlap (rapidfuzz). Measured on the real index, cosine cannot separate a paraphrase (0.93) from a genuinely different question on the same subject (0.92), and it misses number-swapped clones (0.86 cosine, 0.96 text overlap). Near-copies are rejected; merely similar questions go to a person with the matching question attached.

### 5.6 Decision policy
Plain code: any hard failure → `auto_reject`; any warning → `needs_review`; a check that did not run, or crashed, also → `needs_review`. A crash never becomes a silent pass. Within a batch, non-rejected questions join the bank so later questions are checked against them.

## 6. Evaluation design

The evaluation asks three separate questions, because each needs a different source of truth. Rates are always shown with counts; the sets are small, so one miss moves a rate by about 12 points in the seeded-fault sets.

1. **Seeded faults** — do the checks find faults known to be present? The 8 auto-passed questions (keys checked by hand) were each broken three ways and re-run through the whole pipeline.
2. **Duplicate probes** — where should thresholds sit? 20 AQuA problems and 8 bank questions, each altered four ways (copy, renumbered, reworded, reworded+renumbered), plus the 30 generated questions as the "clean" side.
3. **Human agreement** — does the pipeline agree with a person? This requires blind human labels and is **pending** (Section 8).

## 7. Results and error analysis

### 7.1 Batch outcome
30 questions: **8 auto_pass, 15 needs_review, 7 auto_reject.** Every automatic decision in this batch was checked by hand during development: all 8 passes have correct keys; all 7 rejects are genuinely wrong — six have wrong keys and one repeats an option. (This hand-check is development verification, not a substitute for the blind human labelling in Section 8, which covers all 30 questions against recorded labels.)

For comparison, the first run of the same 30-question plan produced 6 auto_pass / 22 needs_review / 2 auto_reject with 16 unusable solution codes; after the fixes in Section 7.5, unusable code fell to 9 and rejects rose to 7 — the pipeline got stricter where it should.

### 7.2 Solution-code usability
Of the 29 questions that passed the structural check, the generator's code was usable evidence on **23**, and the blind solver's code on **18**:

| Outcome | Generator code | Blind-solver code |
|---|---:|---:|
| Blocked by allowlist | 0 | 3 |
| Runtime error | 1 | 3 |
| Sympy parsing disabled | 4 | 5 |
| Syntax error | 1 | 0 |
| **Usable** | **23** | **18** |

The biggest single cost is a deliberate sandbox rule: sympy's string parser runs `eval`, so it is blocked, costing 4 generator and 5 blind solutions. That trade is kept; the prompt can steer the model towards building expressions with `symbols()` instead.

### 7.3 Seeded faults (8 base questions, each broken three ways)

| Fault | Flagged by its check | Kept out of auto_pass | Auto-rejected |
|---|---:|---:|---:|
| Wrong key | 8/8 (100%) | 8/8 (100%) | 8/8 (100%) |
| Missing fact | 5/8 (62%) | 7/8 (88%) | 0/8 (0%) |
| Wrong difficulty label | 5/8 (62%) | 5/8 (62%) | 0/8 (0%) |
| — 1 level from judge | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) |
| — 2 levels from judge | 5/5 (100%) | 5/5 (100%) | 0/5 (0%) |

- **Wrong keys** are the case the design is built around: generator code and blind solver both disagree with the flipped key, so all 8 are rejected without a person.
- **Missing facts** are caught less often and never auto-rejected, since nothing proves the question is broken; 7 of 8 still reach a person. The one escape is instructive: the hidden circumference was 22 cm, but 22 also appears in "use pi = 22/7", so the foreign-number check saw no invented number, the blind solver filled the gap with 22, and the ambiguity judge missed the placeholder. One coincidence fooled two checks at once.
- **Difficulty** rows test the decision rule more than the judge: two levels off is always flagged; one level off is a note by design. Whether the judge itself is right needs human labels.

### 7.4 Duplicate probes (28 probes per type)

| Probe | Flagged | Rejected |
|---|---:|---:|
| Exact copy | 28/28 (100%) | 28/28 (100%) |
| Renumbered | 27/28 (96%) | 25/28 (89%) |
| Reworded | 18/28 (64%) | 0/28 (0%) |
| Reworded + renumbered | 8/28 (29%) | 0/28 (0%) |
| Generated questions ("clean") | 9/30 (30%) | 1/30 (3%) |

Copies and renumbered copies are handled. A rewording that also changes the numbers mostly is not (8/28), because both embeddings and token overlap lose it. The threshold sweep has no clean break: lowering the similar-cosine threshold from 0.88 to 0.86 raises probe recall from 72% (81/112) to 82% (92/112) at the cost of one more flag on the clean side (9/30 → 10/30). Thresholds were left unchanged pending human labels on the flagged clean questions.

The more useful finding: **the clean side is not clean.** Of the 9 flagged generated questions, six reuse an AQuA problem's setup with new numbers (two workers on a job, HCF/LCM, "45% of a number added to 110", f(x), a line through the origin, a committee of at least 3 men). Only one is close enough to reject; the rest get a warning. The generator is shown three exemplars per question and sometimes reuses one's scenario — a generation problem to fix at the source (e.g. instruct against reusing an exemplar's scenario, or retrieve less-close exemplars), not only by tightening the duplicate check. The next check improvement is text overlap with numbers masked out, so a renumbered template scores like a copy.

### 7.5 Errors found in the pipeline itself
Development on real batches found pipeline bugs, each fixed and documented in the README:

- Generator code bending to fit its own key (Section 5.3) — fixed with the foreign-number check and independent blind-solver code.
- The model prefixing options with letters (`"A) 154"`) so nothing parsed as a number — stripped only when the letter matches the position.
- Nine solutions using `math`, `Fraction` or `lcm` without importing them — a fixed allowlisted import block is prepended at run time; stored code stays as written.
- A used-up daily quota being retried 169 times — the batch now stops at once, keeps its work, and cached responses make re-runs free.
- Sandbox escapes, a memory-limit watchdog defeated by macOS memory compression, and a regex denial-of-service in unit stripping (Section 5.2).

Most remaining `needs_review` items are fair: a disagreeing blind solver, a wandering explanation, closeness to an AQuA problem, or solution code using the deliberately blocked sympy parser.

### 7.6 Known limitations
- Generator, blind solver and judges are the same model family, so their mistakes can correlate. Sandboxed code is the one non-model signal, which is why it is kept separate.
- Foreign-number checking catches obvious bent code; derived constants (e.g. 106 from (2*108 − 4)/2) are also flagged, sending a few fine questions to review.
- Duplicate detection misses reworded-and-renumbered copies (8/28 caught).
- Seeded-fault sets are small (8 base questions); counts are shown beside every rate.
- Quant only; no VARC/DILR.
- The review console is a local single-user tool (binds to 127.0.0.1, no accounts); a shared deployment would need real logins.
- LaTeX in stems is shown as raw text in the console.

## 8. Human review — recommendation and pending step

**Recommendation:** keep a human in the loop for everything that is not `auto_pass`, and treat `auto_pass` as "no check found a problem", not "proven correct", until human-agreement numbers exist. Concretely:

1. `auto_reject` — discard, but sample-audit rejects periodically; in this batch all 7 were genuinely wrong.
2. `needs_review` (15/30 here) — a person decides approve / edit / reject using the recorded flags. This is the main ongoing cost and the main quality gate.
3. `auto_pass` (8/30) — usable after spot checks; the seeded-fault results (wrong keys 8/8 rejected) support trusting the key check, but ambiguity escapes (1 of 8 seeded missing-fact cases reached auto_pass) argue against zero review.

**Blind labelling (pending — to be done by the candidate, not fabricated):** the review console hides the pipeline verdict, flags, computed values and generator code until a review is saved, sorts the queue by id rather than risk, and disables the decision filter, so labels stay independent of the pipeline. Each review records: key correct (yes/no), ambiguous (yes/no), true difficulty, explanation score 1–5, an action (approve/edit/reject) and a reason code.

Exact steps to complete this part:

```bash
qgen load <batch.jsonl>     # if the batch is not already in the review database
qgen serve                  # review API + console at http://127.0.0.1:8000/
# label all 30 questions blind in the console, then:
qgen eval <batch.jsonl>     # regenerates samples/eval_summary.md + eval_results.json
```

After labelling, `qgen eval` reports: key accuracy overall, within `auto_pass`, and when not rejected; precision/recall for the answer-key, ambiguity and explanation checks; target-vs-human and judge-vs-human difficulty confusion with weighted Cohen's kappa; decision-vs-action confusion; and **escapes** — auto-passed questions a person rejected or found keyed wrong, which are the costly misses. This report should then be updated with those numbers before submission if time permits; if submitted before labelling, this section stands as the honest status.

## 9. How to run

Requires Python 3.12 (several dependencies lack wheels for newer Pythons) and, for the console, Node 20.19+ or 22.12+.

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e "backend[dev]"
cp .env.example .env        # set GOOGLE_API_KEY, or an OpenAI-compatible provider
qgen doctor                 # provider, key presence, sandbox, index size; no LLM call
qgen ingest                 # downloads AQuA-RAT (~3.5k problems), builds index, ~1 min
qgen generate --n 30
qgen validate <batch.jsonl>
qgen load <batch.jsonl>
qgen eval <batch.jsonl>
qgen export <batch.jsonl>
qgen serve                  # http://127.0.0.1:8000
cd backend && pytest        # fake LLM; no key, no network (retrieval tests download the embedding model once)
```

Note on platforms: the sandbox's OS layer uses macOS `sandbox-exec` and fails closed without it; on Linux, run inside a no-network container and set `QGEN_ALLOW_UNSANDBOXED=1` inside it, as documented in the README.

## 10. Conclusion

The prototype shows that generated Quant questions can be filtered effectively when validation does not trust the generator: recomputing answers in a sandbox, re-solving blind, and checking duplicates against a retrieved reference set caught all seeded wrong keys and all exact/renumbered duplicates, while honestly routing the uncertain half of the batch to a person. The weakest points are ambiguity detection (5/8 seeded, one auto_pass escape) and reworded-and-renumbered duplicates (8/28). The next step is blind human labelling of the 30-question batch to measure pipeline–human agreement, followed by fixing exemplar-scenario reuse at generation time.
