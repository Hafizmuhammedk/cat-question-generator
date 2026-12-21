from qgen.export import render_questions
from qgen.schemas import CheckResult, Decision, Flag, Severity, ValidationReport
from tests.test_structural import make_question


def report(decision: Decision, *flags: Flag) -> ValidationReport:
    return ValidationReport(
        question_id="q1",
        decision=decision,
        results=(CheckResult(check="answer_key", flags=flags),),
    )


def test_renders_options_key_and_verdict():
    text = render_questions([(make_question(), report(Decision.AUTO_PASS))])
    assert "1 generated questions" in text and "1 auto_pass" in text
    assert "- **B.** 25% ← key" in text
    assert "**auto_pass**" in text
    assert "**Flags.** none" in text


def test_lists_warnings_but_not_info_flags():
    flags = (
        Flag(code="solver_disagrees", severity=Severity.WARN, message="blind solve differs"),
        Flag(code="note", severity=Severity.INFO, message="just a note"),
    )
    text = render_questions([(make_question(), report(Decision.NEEDS_REVIEW, *flags))])
    assert "`solver_disagrees` (warn)" in text
    assert "just a note" not in text
