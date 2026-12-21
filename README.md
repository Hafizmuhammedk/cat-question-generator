# CAT Quant question generator

This is a prototype that writes CAT-style Quantitative Aptitude questions with an LLM and then tries hard to prove each one wrong before a person sees it. I built it for the AthenaPrep *AI Engineer – Retrieval & Evaluation* assignment.

Done so far: the validation core, retrieval, generation, every check wired into one pipeline with a CLI, a review console for human labels, seeded-fault and duplicate-probe evaluation, and the final report ([docs/report.md](docs/report.md), PDF: [docs/AthenaPrep_Report.pdf](docs/AthenaPrep_Report.pdf)). Still to come: my blind human labels for all 30 questions, then a rerun of `qgen eval` to measure pipeline–human agreement (see the report, Section 8).

## How a question is made and checked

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

The LLM does the parts that need judgement: writing, re-solving, and grading. Everything that can be plain code is plain code: running the solution, comparing numbers, the thresholds, and the final decision.

## What's built so far

### Validation core (no LLM)

- **Structural checks** (`qgen/validate/structural.py`): four distinct options, a valid key, numeric TITA answers, and catch-all options like "none of these". Options are compared as numbers too, so "0.5" and "1/2" count as duplicates.
- **Solution sandbox** (`qgen/validate/sandbox.py`): every generated question comes with Python that computes its answer. I run that code to get a value that doesn't depend on the model's own claim. The code is untrusted, so it passes through four layers:
  1. an AST check that only allows attributes from an explicit list (`sandbox_policy.py`)
  2. a separate harness process with restricted builtins, no environment variables, and sympy's string parser switched off
  3. on macOS, the OS sandbox (`sandbox-exec`, deny by default): no network, no file writes, no child processes, no system services, no reading your home folder
  4. CPU, time and memory limits

  Without layer 3 the code refuses to run (fail closed). On Linux, run the pipeline in a container with no network and set `QGEN_ALLOW_UNSANDBOXED=1` inside it.
- **Decision policy** (`qgen/validate/aggregate.py`): any hard failure rejects, any warning sends the item to a human, and a check that didn't run also goes to a human. It's plain code on purpose, so every decision can be explained.

Three things I found while testing the sandbox are worth recording:

- My first version could be escaped three ways:
  - walking generator frames (`gi_frame.f_back.f_globals`) back to the real `builtins`
  - `sympy.sympify("...")`, which ends in `eval`
  - `sympy.external.import_module('os')`

  Each is now a regression test. The lesson is that a pure-Python sandbox only slows an attacker down, so the OS sandbox is the layer I actually rely on.

- macOS ignores `RLIMIT_AS`, so the memory limit I first wrote did nothing there, and a `[0] * 10**10` allocation ran until the timeout. A watchdog in the parent process now kills the child as soon as it passes 512 MB. The watchdog first read RSS, and that only held up on an idle machine. Under load, macOS compresses the bomb's pages, so RSS peaked near 800 MB and then *fell* while the process kept writing gigabytes, and the bomb lived until the timeout. It now reads the physical footprint, the figure Activity Monitor shows, which counts compressed memory.
- The regex that strips units from option text ("12 km/h") could backtrack exponentially on crafted input. Option text comes from the LLM, so that counts as a real denial-of-service risk. It's fixed with possessive quantifiers and a length cap.

### Retrieval

The reference index (`qgen/corpus/ingest.py`, `qgen/retrieval.py`) holds 3,508 AQuA-RAT problems and 26 short concept notes I wrote, one per subtopic. It is stored in Chroma and embedded locally with `bge-small-en-v1.5` through fastembed. Running locally keeps it free and offline, and it doesn't use up the LLM's rate limit.

The index does three jobs:

- **Exemplars.** The generator sees three nearby AQuA problems as style references.
- **Grounding.** The concept notes give the formulas for the subtopic.
- **Duplicate detection.** Every generated question is compared with the nearest AQuA problems and with questions generated earlier.

Two things bit me here:

- Chroma's `..._with_relevance_scores` search over a cosine collection returns a *distance*, where lower means closer. I was ranking by it as if it were a similarity, so a seating question ranked above its own paraphrase. I caught it by recomputing cosine with numpy (0.893 against the 0.107 the library reported). The fix converts with `1 - distance`.
- About 1 in 60 AQuA records write options as `A)A)12`. The parser now strips the repeated letter.

### Duplicates

I combine two signals because neither works on its own. I measured them on the real index:

| probe | cosine | text overlap | result |
|---|---|---|---|
| exact copy | 1.00 | 1.00 | reject |
| paraphrase | 0.93 | 0.75 | review |
| same problem, numbers changed | 0.86 | 0.96 | reject |
| different problem, same topic | 0.84 | 0.60 | pass |
| different problem, very close subject | 0.92 | 0.78 | review |

Cosine alone can't tell a paraphrase (0.93) apart from a genuinely different question on the same subject (0.92), and it misses number-swapped clones (0.86). Token-set overlap from rapidfuzz catches the clones. So near-copies are rejected, and anything that is only similar goes to a person with the matching question attached.

The last row is a false positive I accept for now, because a reviewer dismisses it in seconds. These thresholds are starting values. I'll tune them on seeded paraphrases in the evaluation.

### Generation (`qgen/generate.py`)

`plan_specs` spreads a batch evenly. With 30 questions, every topic gets 6 and every difficulty gets 10, and about a quarter are TITA. It takes a seed, so the same batch can be rebuilt.

The prompt contains:

- the difficulty rubric
- the format rules
- what the sandbox allows, so `solution_code` will actually run

The AQuA exemplars and the concept notes are wrapped in tags, the prompt says to treat them as data, and any tag inside them that could close the fence early is removed. AQuA is downloaded text, so I treat it like any other untrusted input.

### Answer key (`qgen/validate/answer_key.py`)

There are two independent signals:

- **Code.** The question's own `solution_code`, run in the sandbox.
- **Blind solve.** A separate LLM call that sees the question and options but not the key.

| code says | blind solve says | result |
|---|---|---|
| key is right | key is right | pass |
| key is right | key is wrong | review |
| key is wrong | key is right | review |
| key is wrong | key is wrong | **reject**, naming the option the code actually matches |
| no usable value | either | review |

The key is rejected only when both signals agree it's wrong, because a single dissent could be either side slipping.

MCQ values match an option when they round to it as printed: `33.33%` matches 100/3 but `33.4` doesn't, and 2.55 can match 2.5 or 2.6 but never both. Exact forms like `1/3` and `2√3` use a tight tolerance. TITA answers are typed in, so they must match exactly.

### Judges (`qgen/validate/judges.py`)

Three LLM judges each return a small structured verdict, and code turns the verdict into flags. That keeps the thresholds in Python, so making a check stricter doesn't mean rewording a prompt.

- **Ambiguity.** If the sandboxed value matches two options, the question is rejected whatever the judge says. Otherwise the judge looks for missing facts and phrases with two readings, and any problem it finds goes to review.
- **Difficulty.** The judge counts steps and concepts and then picks a level. One level off from the target is recorded as information; two levels off goes to review.
- **Explanation.** Correctness, completeness and clarity are each scored 1–5. Any score of 2 or lower goes to review, and so does an explanation that doesn't end at the keyed answer.

### Pipeline and CLI

`qgen/pipeline.py` runs the steps above in order:

- A structural failure stops early, so it costs no LLM calls.
- The solution code runs once, and both the answer-key and ambiguity checks use its result.
- A check that crashes becomes a `check_error` warning. A crash never turns into a silent pass.
- Within a batch, questions that weren't rejected join the bank, so the next ones are checked against them.

### Review store, API and console

Automatic checks only get you so far. The questions that end up in `needs_review` need a person, and the evaluation needs human labels to measure the checks against. So there's a small review loop:

- **Store** (`qgen/store.py`). SQLite through SQLAlchemy, in `backend/var/qgen.db`. `qgen load <batch.jsonl>` puts a validated batch in; loading the same file twice updates rather than duplicates. Reviews are append-only rows, so the history keeps every label and edit, and an edited question is stored next to the original rather than over it.
- **API** (`qgen/api.py`). FastAPI with five routes: health, the queue (filter by decision, topic, reviewed), one question with its report and review history, add a review, and counts. Every body goes through the same Pydantic models the store uses.
- **Console** (`frontend/`). React and Vite. A queue on the left; on the right the question, a review form, and what the pipeline found. Each review records four labels (is the key correct, is it ambiguous, the true difficulty, an explanation score from 1 to 5), an action (approve, edit, reject) and a reason code.

The part I care most about is **blind labelling**, which is on by default. If the reviewer can see that the pipeline said "wrong key" before deciding, the human label stops being an independent check of the pipeline. It becomes a copy of it, and the evaluation measures nothing. So until a review is saved, the console hides the verdict, the flags, the computed values and the generator's code. It also sorts the queue by id instead of by risk and disables the decision filter, since both would leak the verdict too. After saving, everything is shown, which is when it's useful: to see what the checks caught and missed.

It's a local, single-user tool, so there are no accounts. The API binds to 127.0.0.1 only, CORS allows only the Vite dev server, and the server checks the Host header. Without that last check, a web page could point its own domain at 127.0.0.1 (DNS rebinding) and post fake reviews from your browser. POST bodies are capped at 256 KB. A shared deployment would need real logins, because the reviewer name is just what the client sends.

## Evaluation

`qgen eval <batch>` writes [`samples/eval_results.json`](samples/eval_results.json) and a readable [`samples/eval_summary.md`](samples/eval_summary.md). The 30 questions themselves are in [`samples/questions.md`](samples/questions.md), with the pipeline's flags under each one, and in [`samples/questions.jsonl`](samples/questions.jsonl). The eval asks three separate questions, because each one needs a different source of truth.

**1. Do the checks find faults that I know are there?** I took the 8 questions that auto-passed (I checked their keys by hand) and broke each one three ways. Then I ran the broken copies through the whole pipeline again:

| fault | caught by the check meant for it | kept out of auto_pass | rejected outright |
|---|---|---|---|
| wrong key (next option, or TITA off by one) | 8/8 | 8/8 | 8/8 |
| missing fact (a number the code uses, replaced with `k`) | 5/8 | 7/8 | 0/8 |
| difficulty label two levels off the judge | 5/5 | 5/5 | 0/5 |
| difficulty label one level off the judge | 0/3 | 0/3 | 0/3 |

Wrong keys are the case the design is built around. The generator's code and the blind solver both disagree with the flipped key, so every one is rejected without a person.

A missing fact is caught less often, and it's never a reject, since nothing proves the question is broken. Seven of eight still reach a person. The one that slipped through is instructive. In the circles question I hid the circumference, 22 cm, but 22 still appears in "use pi = 22/7". So the code check didn't see an invented number, the blind solver filled the gap with 22, and the ambiguity judge didn't notice the `k`. One coincidence fooled two checks at once.

The difficulty rows test the decision rule more than the judge. The difficulty judge doesn't see the target level, so its verdict is the same as before. A label two levels away is always flagged. One level away is only a note, on purpose: CAT difficulty is fuzzy, and I'd rather not send every medium-or-hard disagreement to a person. Whether the judge itself is right needs human labels (below).

**2. Where should the duplicate thresholds sit?** I probed the index with 20 AQuA problems and 8 bank questions, each altered four ways. The clean side is the 30 generated questions, each checked as itself.

| probe | flagged | rejected |
|---|---|---|
| exact copy | 28/28 | 28/28 |
| same text, new numbers | 27/28 | 25/28 |
| reworded by the LLM | 18/28 | 0/28 |
| reworded and new numbers | 8/28 | 0/28 |
| generated questions ("clean") | 9/30 | 1/30 |

Copies and renumbered copies are handled. A rewording that also changes the numbers mostly isn't, because embeddings (bge-small) and token overlap both lose it. The threshold sweep in the summary has no clean break: dropping the similar-cosine threshold from 0.88 to 0.86 raises recall from 72% to 82%, at the cost of one more flag on the clean side.

The more useful finding is that the clean side isn't clean. When I read the 9 flagged generated questions, six are an AQuA problem with new numbers: two workers on a job, HCF/LCM, "45% of a number added to 110", f(x), a line through the origin, and a committee of at least 3 men. Only the first is close enough to reject; the rest get a warning. The generator is shown three AQuA exemplars per question and sometimes just reuses one's setup. That's a generation problem to fix at the source, for example by telling it not to reuse an exemplar's scenario, or by retrieving exemplars that are less close. So I left the thresholds where they are until the human labels say which of those 9 are real duplicates. The next improvement to the check itself is to measure text overlap with the numbers masked out, so a renumbered template scores like a copy.

**3. Does the pipeline agree with a person?** This needs my labels from the review console: key correct, ambiguous, true difficulty and explanation score for all 30, done blind. `qgen eval` then reports key accuracy before and after filtering, precision and recall per check, weighted kappa for the difficulty judge, and any escapes: questions that auto-passed but that a person rejected. This part is still pending.

**Solution code.** Of the 29 questions that got past the structural check, the generator's code was usable evidence on 23. The blind solver's was usable on 18. The biggest single cost is a sandbox rule I chose: sympy's string parser runs `eval` on its input, so it's blocked. That costs 4 generator solutions and 5 blind ones. It's a trade I'd keep; the prompt could steer the model towards building expressions with `symbols()` instead.

## What the first real batches showed

I ran the 30-question plan twice on `gemini-3.5-flash-lite`. It's the model whose free quota covers a full batch; Gemini 2.5 Flash is closed to new keys, and 3.5-flash and 3.7-flash ran out after three questions. The first run found problems in my pipeline as much as in the questions.

| | first run | after the fixes below |
|---|---|---|
| auto_pass | 6 | 8 |
| auto_reject | 2 | 7 |
| needs_review | 22 | 15 |
| solution code unusable | 16 | 9 |

I checked every automatic decision in the second run by hand. All 8 passes have correct keys. All 7 rejects really are wrong: six have wrong keys, and one repeats an option.

What I fixed along the way:

- **The model's code bends to fit its own key.** This was the important one. The generator writes the key and the solution code in the same call, and when its maths slips, it changes the numbers in the code so they reach the key. The stem said 310 litres and the code used 315. The stem said 9^99 and the code computed 9^97. One solution was just `P = 10000`. Each of those runs "confirmed" a wrong key, while the blind solver got the right answers (1 and 22,500).

  The answer-key check now lists every number in the code that the question never mentions. If any are left after allowing the harmless ones (small counts, halves, unit constants, k% written as 0.8 or 80, loop ends), the code no longer counts as evidence. On both batches, this flags the five bent solutions and two broken questions, and nothing else. The lesson for the design: code from the same call as the key isn't independent.

  So the blind solver now writes its own code too, and that code runs in the same sandbox. Its computed value counts first. If that code fails or uses invented numbers, the solver's stated answer counts, and the chosen letter only as a last resort. On the second batch, 18 of 30 blind verdicts came from code. No decision changed, but two flags did. One caught a wrong key that the generator's own code had "confirmed": the question counts even factors of 2^4·3^3·5^2 that are multiples of 18, the key says 36, and it's 24. The other was the blind code's mistake: it returned half of a common chord. Both land in review, which is the right place for them.
- **The model adds option letters.** It wrote `"A) 154"` even though the schema said not to, so no option parsed as a number. The generator now strips the letter only when it's the right letter for that position.
- **Missing imports.** Nine solutions used `math`, `Fraction` or `lcm` without importing them. The pipeline now puts a fixed block of allowlisted imports in front of each solution. The stored code stays exactly as written.
- **Quota.** A used-up daily quota used to be retried 169 times. Now the batch stops at once, keeps its work, and tells you to rerun; finished calls are cached.

Most of what is left in review is fair: a blind solver that disagrees, an explanation that wanders ("wait, let me recompute"), questions close to an AQuA problem, and solutions that use sympy's string parser, which the sandbox blocks on purpose. The evaluation below measures how well each check works.

## Setup

You need Python 3.12. Several dependencies don't publish wheels for newer Pythons yet.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e "backend[dev]"
cp .env.example .env
```

### LLM key

**Gemini (the default, free).** Create a key at <https://aistudio.google.com/apikey> and put it in `.env` as `GOOGLE_API_KEY=...`. Keep the key in `.env` only; that file is git-ignored.

**Any OpenAI-compatible API.** The other provider is OpenAI's own API or any service that speaks its protocol. OpenRouter and Groq both have free models. Set these values in `.env`:

```
LLM_PROVIDER=openai
OPENAI_API_KEY=...
OPENAI_MODEL=...                                # e.g. a model id from the provider's list
OPENAI_BASE_URL=https://openrouter.ai/api/v1    # leave empty for OpenAI itself
```

**Tracing (optional).** Langfuse tracing switches on when `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are set.

### Running it

```bash
qgen doctor                 # provider, whether the key is set, sandbox, index size; no LLM call
qgen ingest                 # downloads AQuA-RAT (~3.5k problems) and builds the index, ~1 min
qgen generate --n 30        # writes backend/var/runs/batch-n30-seed7.jsonl
qgen validate <batch.jsonl> # re-runs every check on an earlier batch
qgen load <batch.jsonl>     # puts a validated batch in the review database
qgen eval <batch.jsonl>     # seeded faults, duplicate probes, human-label agreement -> samples/
qgen export <batch.jsonl>   # the batch as samples/questions.jsonl and questions.md
qgen serve                  # review API on http://127.0.0.1:8000 (docs at /api/docs)
```

For the review console you also need Node 20.19+ or 22.12+:

```bash
cd frontend && npm install
npm run dev                 # http://localhost:5173, forwards /api to qgen serve
# or build it once, and qgen serve hosts it at http://127.0.0.1:8000/
npm run build
```

Each question costs five LLM calls: generate, blind solve, and the three judges. The client limits itself to `LLM_REQUESTS_PER_MINUTE` (default 4). The real constraint is Gemini's free tier, which allows 20 requests a day and 5 a minute per model, so it covers only about four questions a day. When the daily quota runs out, the batch stops straight away instead of retrying, and it tells you to rerun the same command later. Responses are cached on disk by prompt, model and settings, so a second run costs nothing. Results go to a `.part` file one line at a time and replace the target only when the run finishes. A run cut short by a quota error keeps what it made in the `.part` file and leaves any earlier batch alone.

## Running the tests

```bash
cd backend && pytest
```

The tests use a scripted fake LLM, so they need no key and make no network calls. The retrieval tests use the real embedding model and Chroma, and download the model (67 MB) the first time they run.

## Data and licences

- **AQuA-RAT**: Ling et al., *Program Induction by Rationale Generation*, 2017. Copyright 2017 Google, Apache License 2.0, from <https://github.com/google-deepmind/AQuA>. I use the test and dev splits and the first 3,000 train records. The data is downloaded by `qgen ingest` and is not stored in this repo.
- **Concept notes** (`backend/data/concept_notes/`): written by me for this project.

## Known limitations so far

- The generator, the blind solver and the judges are all the same model family, so their mistakes can line up. The sandboxed solution code is the one signal that doesn't come from the model, which is why the answer-key check keeps it separate.
- `qgen ingest` rebuilds the index in place. An interrupted ingest that leaves it empty is caught and refused, but one interrupted halfway leaves a partial index.
- Solution code written in the same call as the key is not independent of it; the foreign-number check only catches the obvious cases. Derived constants (e.g. 106 from (2*108 - 4)/2) are flagged too, which sends a few fine questions to review.
- The duplicate check misses a rewording that also changes the numbers (8/28 caught), and the generator sometimes reuses an exemplar's setup with new numbers. See the evaluation section.
- The seeded-fault sets are small (8 base questions), so one miss moves a rate by 12 points. The counts are always shown next to the rates for that reason.
- On the free tier, Google may use the prompts. Everything sent is public material.
- The console shows LaTeX in stems (`\frac{25}{4}`) as raw text. The model uses it now and then, and it's readable, so I haven't added a maths renderer.
