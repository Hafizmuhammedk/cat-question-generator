# CAT Quant question generator

This is a prototype that writes CAT-style Quantitative Aptitude questions with an LLM and then tries hard to prove each one wrong before a person sees it. I built it for the AthenaPrep *AI Engineer – Retrieval & Evaluation* assignment.

Work in progress. I fill in this README as the pieces land.

## What's built so far

The validation core, which needs no LLM:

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

- macOS ignores `RLIMIT_AS`, so the memory limit I first wrote did nothing there, and a `[0] * 10**10` allocation ran until the timeout. A watchdog in the parent process now kills the child as soon as it passes 512 MB.
- The regex that strips units from option text ("12 km/h") could backtrack exponentially on crafted input. Option text comes from the LLM, so that counts as a real denial-of-service risk. It's fixed with possessive quantifiers and a length cap.

## Setup

You need Python 3.12. Several dependencies don't publish wheels for newer Pythons yet.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e "backend[dev]"
cp .env.example .env   # then add your free Gemini key
```

## Running the tests

```bash
cd backend && pytest
```
