"""End-to-end: spec -> generate -> every check -> decision, with a scripted LLM."""

from dataclasses import dataclass, field

from qgen.generate import QuestionDraft
from qgen.llm import QuotaExhaustedError
from qgen.pipeline import SOLUTION_PRELUDE, run_batch, validate_question
from qgen.retrieval import Match
from qgen.schemas import Decision, Difficulty, QuestionSpec, Severity
from qgen.validate.answer_key import BlindSolution
from qgen.validate.judges import (
    AmbiguityVerdict,
    DifficultyVerdict,
    ExplanationVerdict,
    Score,
)
from qgen.validate.sandbox import SandboxResult
from tests.fakes import FakeLLM
from tests.test_structural import make_question

SPEC = QuestionSpec(topic="Arithmetic", subtopic="Percentages", difficulty=Difficulty.EASY)
GOOD = Score(score=5, note="fine")


def draft(answer: str = "B", stem: str = "A price rises from 200 to 250. Percent rise?"):
    return QuestionDraft(
        stem=stem,
        options=["20%", "25%", "30%", "50%"],
        answer=answer,
        explanation="50 on a base of 200 is 25%.",
        solution_code="answer = (250 - 200) / 200 * 100",
        concepts=["percent change"],
        claimed_difficulty=Difficulty.EASY,
    )


def scripted(overrides: dict | None = None) -> FakeLLM:
    responses = {
        QuestionDraft: draft(),
        BlindSolution: BlindSolution(
            working="...",
            final_value="25",
            choice="B",
            solution_code="answer = (250 - 200) / 200 * 100",
        ),
        AmbiguityVerdict: AmbiguityVerdict(ambiguous=False, issues=[]),
        DifficultyVerdict: DifficultyVerdict(
            steps=2, concepts=1, difficulty=Difficulty.EASY, reason=""
        ),
        ExplanationVerdict: ExplanationVerdict(
            correctness=GOOD, completeness=GOOD, clarity=GOOD, reaches_key=True
        ),
    }
    return FakeLLM({**responses, **(overrides or {})})


@dataclass
class FakeBank:
    stems: dict[str, str] = field(default_factory=dict)

    def exemplars(self, spec, k=3):
        return []

    def concept_notes(self, spec, k=2):
        return []

    def nearest(self, text, k=3):
        return [
            Match(id=i, source="bank", text=s, similarity=1.0 if s == text else 0.2)
            for i, s in self.stems.items()
        ]

    def add_to_bank(self, question_id, stem):
        self.stems[question_id] = stem


def computes(value: float):
    return lambda code: SandboxResult(ok=True, value=value)


def test_good_question_auto_passes_with_every_check():
    report = validate_question(make_question(), scripted(), FakeBank(), computes(25.0))
    assert report.decision is Decision.AUTO_PASS
    assert [r.check for r in report.results] == [
        "structural",
        "answer_key",
        "ambiguity",
        "duplicates",
        "difficulty",
        "explanation",
    ]


def test_structural_failure_short_circuits_before_any_llm_call():
    llm = scripted()
    question = make_question(options=("20%", "25%", "30%"))
    report = validate_question(question, llm, FakeBank(), computes(25.0))
    assert report.decision is Decision.AUTO_REJECT
    assert llm.calls == []


def test_wrong_key_is_rejected():
    report = validate_question(make_question(answer="C"), scripted(), FakeBank(), computes(25.0))
    assert report.decision is Decision.AUTO_REJECT
    assert any("matches option B" in reason for reason in report.reasons)


def test_crashing_check_becomes_a_warning_not_a_pass():
    def broken(prompt):
        raise RuntimeError("judge returned junk")

    llm = scripted({DifficultyVerdict: broken})
    report = validate_question(make_question(), llm, FakeBank(), computes(25.0))
    assert report.decision is Decision.NEEDS_REVIEW
    difficulty = next(r for r in report.results if r.check == "difficulty")
    assert difficulty.flags[0].code == "check_error"
    assert difficulty.flags[0].severity is Severity.WARN


def test_sandbox_that_raises_leaves_key_unverified():
    def no_sandbox(code):
        raise RuntimeError("no OS sandbox available")

    report = validate_question(make_question(), scripted(), FakeBank(), no_sandbox)
    assert report.decision is Decision.NEEDS_REVIEW
    answer_key = next(r for r in report.results if r.check == "answer_key")
    assert "no OS sandbox" in answer_key.flags[0].message


def test_batch_banks_accepted_questions_and_catches_the_repeat():
    bank = FakeBank()
    outcomes = list(run_batch([SPEC, SPEC], scripted(), bank, computes(25.0)))
    first, second = (o.report for o in outcomes)
    assert first.decision is Decision.AUTO_PASS
    assert second.decision is Decision.AUTO_REJECT  # same stem as the first
    assert len(bank.stems) == 1


def test_generation_error_is_recorded_and_the_batch_continues():
    calls = iter(
        [
            RuntimeError("quota exceeded"),
            draft(stem="A fee goes from 200 to 250. By what percent did it rise?"),
        ]
    )

    def flaky(prompt):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    outcomes = list(
        run_batch([SPEC, SPEC], scripted({QuestionDraft: flaky}), FakeBank(), computes(25.0))
    )
    assert outcomes[0].question is None and "quota exceeded" in outcomes[0].error
    assert outcomes[1].report.decision is Decision.AUTO_PASS


def test_bank_failure_keeps_the_question_and_continues():
    class BrokenBank(FakeBank):
        def add_to_bank(self, question_id, stem):
            raise RuntimeError("chroma locked")

    outcomes = list(run_batch([SPEC, SPEC], scripted(), BrokenBank(), computes(25.0)))
    assert len(outcomes) == 2
    assert all(o.question is not None and "chroma locked" in o.error for o in outcomes)


def test_used_up_daily_quota_stops_the_batch():
    def quota(prompt):
        raise QuotaExhaustedError("daily quota used up")

    llm = scripted({ExplanationVerdict: quota})
    outcomes = list(run_batch([SPEC, SPEC, SPEC], llm, FakeBank(), computes(25.0)))
    assert len(outcomes) == 1  # no point burning through the rest
    assert outcomes[0].question is not None  # the generated question is kept
    assert outcomes[0].report is None and "quota" in outcomes[0].error
    assert outcomes[0].stopped_batch


def test_solution_code_gets_standard_imports_but_is_stored_unchanged():
    # The lite model left out imports in 9 of 30 solutions (math, Fraction, lcm).
    code = "answer = Fraction(lcm(4, 6), 12) * 25"  # = 25, with no imports
    question = make_question(solution_code=code)
    report = validate_question(question, scripted(), FakeBank())  # real sandbox
    answer_key = next(r for r in report.results if r.check == "answer_key")
    assert answer_key.evidence["code_value"] == 25.0
    assert question.solution_code == code


def test_blind_solvers_code_runs_in_the_sandbox_too():
    ran = []

    def recording(code):
        ran.append(code)
        return SandboxResult(ok=True, value=25.0)

    report = validate_question(make_question(), scripted(), FakeBank(), recording)
    assert len(ran) == 2  # the generator's code and the blind solver's
    assert all(code.startswith(SOLUTION_PRELUDE) for code in ran)
    answer_key = next(r for r in report.results if r.check == "answer_key")
    assert answer_key.evidence["blind_basis"] == "code"


def test_prelude_covers_the_imports_solutions_skip():
    from qgen.validate.sandbox import run_solution

    result = run_solution(
        SOLUTION_PRELUDE + "answer = int(sympy.sqrt(289 - 64)) * 2 + lcm(4, 6) - math.floor(1.5)\n"
    )
    assert result.ok, result.error
    assert result.value == 30 + 12 - 1
