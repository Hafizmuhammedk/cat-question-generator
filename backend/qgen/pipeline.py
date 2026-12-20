"""Generate and validate questions end to end.

Order matters in two places. The structural check runs first, and a
structural FAIL stops there: there's no point paying for LLM judges on a
question with three options. The solution code runs once, and its result is
shared by the answer-key and ambiguity checks.

Every other check is isolated: if one raises (a judge returns junk, the
network drops), it becomes a WARN flag on that check and the question goes
to a person. A crash never turns into a silent pass.
"""

import logging
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from qgen.generate import ExemplarSource, generate_question
from qgen.llm import QuotaExhaustedError, StructuredLLM
from qgen.schemas import (
    CheckResult,
    Decision,
    Flag,
    GeneratedQuestion,
    QuestionSpec,
    Severity,
    ValidationReport,
)
from qgen.validate.aggregate import decide
from qgen.validate.answer_key import CodeRunner, check_answer_key
from qgen.validate.duplicates import SimilarityLookup, check_duplicates
from qgen.validate.judges import check_ambiguity, check_difficulty, check_explanation
from qgen.validate.sandbox import SandboxResult, run_solution
from qgen.validate.structural import check_structure

log = logging.getLogger(__name__)


# Run in front of every solution. Models often use math, Fraction or lcm without
# importing them; that's boilerplate, not a wrong answer. Everything here is on
# the sandbox allowlist, and the stored solution_code stays as the model wrote it.
SOLUTION_PRELUDE = (
    "import math\n"
    "import sympy\n"
    "from fractions import Fraction\n"
    "from math import comb, factorial, gcd, lcm, log, perm, sqrt\n"
    "from sympy import Eq, Rational, solve, symbols\n"
)


class QuestionBank(SimilarityLookup, ExemplarSource, Protocol):
    def add_to_bank(self, question_id: str, stem: str) -> None: ...


@dataclass(frozen=True)
class Outcome:
    spec: QuestionSpec
    question: GeneratedQuestion | None
    report: ValidationReport | None
    error: str | None = None
    stopped_batch: bool = False  # the provider's daily quota ran out here


def validate_question(
    question: GeneratedQuestion,
    llm: StructuredLLM,
    lookup: SimilarityLookup,
    run_code: CodeRunner = run_solution,
) -> ValidationReport:
    structural = check_structure(question)
    if any(flag.severity is Severity.FAIL for flag in structural.flags):
        return decide(question.id, [structural])

    def run_with_prelude(source: str) -> SandboxResult:
        return _run_code(run_code, SOLUTION_PRELUDE + source)

    code = run_with_prelude(question.solution_code)
    checks: list[tuple[str, Callable[[], CheckResult]]] = [
        ("answer_key", lambda: check_answer_key(question, code, llm, run_with_prelude)),
        ("ambiguity", lambda: check_ambiguity(question, code, llm)),
        ("duplicates", lambda: check_duplicates(question, lookup)),
        ("difficulty", lambda: check_difficulty(question, llm)),
        ("explanation", lambda: check_explanation(question, llm)),
    ]
    results = [structural, *(_isolated(name, check, question.id) for name, check in checks)]
    return decide(question.id, results)


def run_batch(
    specs: Sequence[QuestionSpec],
    llm: StructuredLLM,
    bank: QuestionBank,
    run_code: CodeRunner = run_solution,
) -> Iterator[Outcome]:
    """Generate and validate each spec in turn.

    Questions that aren't rejected join the bank, so later questions in the
    same batch are checked for duplicates against earlier ones.
    """
    for variant, spec in enumerate(specs):
        try:
            question = generate_question(spec, llm, bank, variant=variant)
        except QuotaExhaustedError as error:
            yield _quota_stop(spec, None, error)
            return
        except Exception as error:  # one bad generation shouldn't end the batch
            log.exception("generation failed for %s", spec)
            yield Outcome(spec=spec, question=None, report=None, error=_describe(error))
            continue

        try:
            report = validate_question(question, llm, bank, run_code)
            if report.decision is not Decision.AUTO_REJECT:
                bank.add_to_bank(question.id, question.stem)
        except QuotaExhaustedError as error:
            yield _quota_stop(spec, question, error)
            return
        except Exception as error:  # keep the question; a person can re-run validate on it
            log.exception("validation failed for %s", question.id)
            yield Outcome(spec=spec, question=question, report=None, error=_describe(error))
            continue
        yield Outcome(spec=spec, question=question, report=report)


def _quota_stop(
    spec: QuestionSpec, question: GeneratedQuestion | None, error: Exception
) -> Outcome:
    log.error("daily quota used up; stopping the batch. Re-run later: finished calls are cached")
    return Outcome(
        spec=spec, question=question, report=None, error=_describe(error), stopped_batch=True
    )


def _run_code(run_code: CodeRunner, code: str) -> SandboxResult:
    try:
        return run_code(code)
    except Exception as error:  # e.g. no OS sandbox available: treat as "no value"
        log.warning("solution code did not run: %s", error)
        return SandboxResult(ok=False, error=_describe(error))


def _isolated(name: str, check: Callable[[], CheckResult], question_id: str) -> CheckResult:
    try:
        return check()
    except QuotaExhaustedError:
        raise  # not this question's fault: stop the batch instead of flagging it
    except Exception as error:
        log.exception("check %s crashed on %s", name, question_id)
        flag = Flag(
            code="check_error",
            severity=Severity.WARN,
            message=f"the {name} check could not run: {_describe(error)}",
        )
        return CheckResult(check=name, flags=(flag,))


def _describe(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"[:300]
