# CAT Quant question generator

This is a prototype that writes CAT-style Quantitative Aptitude questions with an LLM and then tries hard to prove each one wrong before a person sees it. I built it for the AthenaPrep *AI Engineer – Retrieval & Evaluation* assignment.

Work in progress. I fill in this README as the pieces land.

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
