"""Turn every validator's flags into one decision.

This is deliberately plain code, not an LLM call: the policy has to be
predictable, explainable to a reviewer, and easy to change.

- any FAIL                           -> auto_reject
- any WARN, or a required check missing -> needs_review
- otherwise                          -> auto_pass

A missing required check counts as a reason to review. If the answer-key check
crashed or was skipped, "no flags" must not read as "verified".
"""

from collections import Counter
from collections.abc import Sequence

from qgen.schemas import CheckResult, Decision, Severity, ValidationReport

REQUIRED_CHECKS: tuple[str, ...] = ("structural", "answer_key")


def decide(
    question_id: str,
    results: Sequence[CheckResult],
    required: Sequence[str] = REQUIRED_CHECKS,
) -> ValidationReport:
    _reject_duplicate_checks(results)

    failures = _reasons(results, Severity.FAIL)
    warnings = _reasons(results, Severity.WARN)
    ran = {r.check for r in results}
    missing = [f"{name}: check did not run" for name in required if name not in ran]

    if failures:
        decision = Decision.AUTO_REJECT
    elif warnings or missing:
        decision = Decision.NEEDS_REVIEW
    else:
        decision = Decision.AUTO_PASS

    return ValidationReport(
        question_id=question_id,
        results=tuple(results),
        decision=decision,
        reasons=(*failures, *warnings, *missing),
    )


def _reasons(results: Sequence[CheckResult], severity: Severity) -> list[str]:
    return [
        f"{r.check}: {flag.message}"
        for r in results
        for flag in r.flags
        if flag.severity is severity
    ]


def _reject_duplicate_checks(results: Sequence[CheckResult]) -> None:
    repeated = [name for name, count in Counter(r.check for r in results).items() if count > 1]
    if repeated:
        raise ValueError(f"check ran more than once: {', '.join(repeated)}")
