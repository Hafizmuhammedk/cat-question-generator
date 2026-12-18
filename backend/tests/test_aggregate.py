import pytest

from qgen.schemas import CheckResult, Decision, Flag, Severity
from qgen.validate.aggregate import decide


def result(check: str, *severities: Severity) -> CheckResult:
    flags = tuple(
        Flag(code=f"{check}_{i}", severity=s, message=f"{check} issue {i}")
        for i, s in enumerate(severities)
    )
    return CheckResult(check=check, flags=flags)


CLEAN = (result("structural"), result("answer_key"))


def test_clean_results_pass_automatically():
    report = decide("q1", CLEAN)
    assert report.decision is Decision.AUTO_PASS
    assert report.reasons == ()
    assert report.results == CLEAN


def test_info_flags_do_not_block():
    report = decide("q1", (result("structural", Severity.INFO), result("answer_key")))
    assert report.decision is Decision.AUTO_PASS


def test_any_warning_sends_to_review_with_the_reason():
    report = decide("q1", (result("structural"), result("answer_key", Severity.WARN)))
    assert report.decision is Decision.NEEDS_REVIEW
    assert report.reasons == ("answer_key: answer_key issue 0",)


def test_failure_rejects_even_with_warnings_and_lists_failures_first():
    report = decide(
        "q1",
        (result("structural", Severity.WARN), result("answer_key", Severity.FAIL)),
    )
    assert report.decision is Decision.AUTO_REJECT
    assert report.reasons[0] == "answer_key: answer_key issue 0"
    assert "structural: structural issue 0" in report.reasons


def test_missing_required_check_cannot_auto_pass():
    report = decide("q1", (result("structural"),))
    assert report.decision is Decision.NEEDS_REVIEW
    assert report.reasons == ("answer_key: check did not run",)


def test_required_checks_are_configurable():
    report = decide("q1", (result("structural"),), required=("structural",))
    assert report.decision is Decision.AUTO_PASS


def test_duplicate_check_names_are_a_programming_error():
    with pytest.raises(ValueError, match="structural"):
        decide("q1", (result("structural"), result("structural"), result("answer_key")))
