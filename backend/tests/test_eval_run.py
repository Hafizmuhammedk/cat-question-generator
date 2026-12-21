import json
from dataclasses import dataclass, field

from qgen.eval.run import (
    DuplicateCase,
    Fault,
    Paraphrase,
    Probe,
    code_outcome,
    duplicate_cases,
    evaluate,
    seeded_faults,
    summarise_seeded,
    threshold_sweep,
)
from qgen.pipeline import validate_question
from qgen.retrieval import Match
from qgen.schemas import Decision, Severity
from qgen.validate.judges import AmbiguityVerdict
from qgen.validate.sandbox import run_solution
from tests.test_pipeline import scripted
from tests.test_structural import make_question

GOOD = make_question(id="q-good")


@dataclass
class FakeIndex:
    """Exact text match scores 1.0; anything else 0.3. Holds a reference set and a bank."""

    reference: dict[str, str] = field(default_factory=dict)
    bank: dict[str, str] = field(default_factory=dict)

    def reference_problems(self):
        return list(self.reference.items())

    def nearest(self, text, k=3):
        hits = [
            Match(id=i, source=src, text=t, similarity=1.0 if t == text else 0.3)
            for src, store in (("aqua_rat", self.reference), ("bank", self.bank))
            for i, t in store.items()
        ]
        return sorted(hits, key=lambda m: m.similarity, reverse=True)[:k]


def llm():
    # The ambiguity judge notices an unknown "k" in the stem, as a real one should.
    def ambiguity(prompt: str) -> AmbiguityVerdict:
        missing = " k " in prompt or " k." in prompt
        return AmbiguityVerdict(ambiguous=missing, issues=["k is never given"] if missing else [])

    return scripted(
        {
            AmbiguityVerdict: ambiguity,
            Paraphrase: lambda prompt: Paraphrase(stem="Reworded: " + prompt[-60:]),
        }
    )


def good_report():
    return validate_question(GOOD, llm(), FakeIndex(), run_solution)


def test_the_base_question_really_is_clean():
    assert good_report().decision is Decision.AUTO_PASS


def test_seeded_faults_are_caught_by_their_own_checks():
    outcomes = seeded_faults([(GOOD, good_report())], llm(), FakeIndex(), run_solution)
    by_fault = {o.fault: o for o in outcomes}
    assert set(by_fault) == set(Fault)

    wrong_key = by_fault[Fault.WRONG_KEY]
    assert wrong_key.target_flagged and wrong_key.decision is Decision.AUTO_REJECT

    missing = by_fault[Fault.MISSING_FACT]
    assert missing.target_flagged
    assert missing.decision is not Decision.AUTO_PASS

    # The scripted judge calls it easy; the mutant targets hard, two levels away.
    assert by_fault[Fault.WRONG_DIFFICULTY].gap == 2
    assert by_fault[Fault.WRONG_DIFFICULTY].target_flagged


def test_seeded_summary_counts():
    outcomes = seeded_faults([(GOOD, good_report())], llm(), FakeIndex(), run_solution)
    summary = summarise_seeded(outcomes)
    assert str(summary["wrong_key"]["auto_rejected"]) == "1/1 (100%)"
    assert summary["wrong_difficulty"]["by_gap"][2]["n"] == 1


def test_duplicate_probes_and_clean_questions():
    index = FakeIndex(reference={"aqua-1": "A train 120 m long passes a pole in 6 s."})
    other = make_question(id="q-other", stem="Something unrelated to trains?")
    cases = duplicate_cases(index, llm(), [other], [], n_reference=1)
    kinds = {c.kind: c for c in cases}
    assert kinds[Probe.COPY].severity is Severity.FAIL  # exact copy of the reference
    assert kinds[Probe.RENUMBERED].severity is None  # the fake index only knows exact text
    assert kinds[Probe.CLEAN].severity is None


def test_threshold_sweep_trades_recall_for_false_flags():
    cases = [
        DuplicateCase(Probe.REWORDED, "aqua_rat", "p1", ((0.90, 0.6),), Severity.WARN),
        DuplicateCase(Probe.CLEAN, "generated", "g1", ((0.86, 0.5),), None),
    ]
    rows = {row["similar_cosine"]: row for row in threshold_sweep(cases, (0.85, 0.88, 0.91))}
    assert str(rows[0.85]["recall"]) == "1/1 (100%)"
    assert str(rows[0.85]["false_flags"]) == "1/1 (100%)"
    assert str(rows[0.88]["false_flags"]) == "0/1 (0%)"
    assert str(rows[0.91]["recall"]) == "0/1 (0%)"


def test_evaluate_produces_plain_json():
    index = FakeIndex(reference={"aqua-1": "A train 120 m long passes a pole in 6 s."})
    result = evaluate([(GOOD, good_report())], llm(), index, [], n_reference=1)
    text = json.dumps(result)
    assert result["batch"]["decisions"]["auto_pass"] == 1
    assert result["human"] == {"labelled": 0}
    assert '"wrong_key"' in text


def test_code_outcomes_name_the_reason_code_was_not_usable():
    assert code_outcome(25.0, None, []) == "usable"
    assert code_outcome(25.0, None, [315]) == "invented_numbers"
    assert (
        code_outcome(None, "blocked: import of os is not allowed", None) == "blocked_by_allowlist"
    )
    assert code_outcome(None, "blocked: syntax error: invalid syntax", None) == "syntax_error"
    assert code_outcome(
        None, "RuntimeError: sympy string parsing and lambdify are disabled", None
    ) == ("sympy_parsing_disabled")
    assert code_outcome(None, "ZeroDivisionError: division by zero", None) == "runtime_error"
    assert code_outcome(None, None, None) == "no_code"
