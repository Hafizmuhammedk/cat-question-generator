from dataclasses import dataclass

from qgen.retrieval import Match
from qgen.schemas import Difficulty, GeneratedQuestion, QuestionSpec, Severity
from qgen.validate.duplicates import check_duplicates

STEM = "On dividing 136 by a number, the quotient is 9 and the remainder is 1. Find the divisor?"


@dataclass
class FakeLookup:
    matches: list[Match]

    def nearest(self, text: str, k: int = 3) -> list[Match]:
        return self.matches[:k]


def question(stem: str = STEM, qid: str = "gen-1") -> GeneratedQuestion:
    return GeneratedQuestion(
        id=qid,
        spec=QuestionSpec(
            topic="Number System",
            subtopic="Divisibility and Remainders",
            difficulty=Difficulty.EASY,
        ),
        stem=stem,
        options=("13", "15", "17", "19"),
        answer="B",
        explanation="136 = 9d + 1, so d = 15.",
        solution_code="answer = (136 - 1) / 9",
        claimed_difficulty=Difficulty.EASY,
    )


def match(text: str, similarity: float, mid: str = "aqua-dev-7", source: str = "aqua_rat"):
    return Match(id=mid, source=source, text=text, similarity=similarity)


def severities(result) -> dict[str, Severity]:
    return {flag.code: flag.severity for flag in result.flags}


def test_exact_copy_is_rejected():
    result = check_duplicates(question(), FakeLookup([match(STEM, 1.0)]))
    assert severities(result) == {"near_duplicate": Severity.FAIL}
    assert "aqua-dev-7" in result.flags[0].message


def test_template_clone_with_new_numbers_is_rejected():
    # Measured on the real index: cosine 0.86 (would pass) but text overlap 0.96.
    clone = (
        "On dividing 211 by a number, the quotient is 14 and the remainder is 1. Find the divisor?"
    )
    result = check_duplicates(question(clone), FakeLookup([match(STEM, 0.86)]))
    assert severities(result) == {"near_duplicate": Severity.FAIL}


def test_paraphrase_goes_to_review():
    paraphrase = "When 136 is divided by some number, we get quotient 9 and remainder 1."
    result = check_duplicates(question(paraphrase), FakeLookup([match(STEM, 0.93)]))
    assert severities(result) == {"similar_question": Severity.WARN}


def test_same_topic_but_different_problem_passes():
    other = "What is the remainder when 7^100 is divided by 48?"
    result = check_duplicates(question(other), FakeLookup([match(STEM, 0.84)]))
    assert result.passed
    assert result.evidence["matches"][0]["id"] == "aqua-dev-7"


def test_short_generic_overlap_alone_is_not_a_copy():
    # token_set_ratio is 1.0 when one text's words are a subset of the other's,
    # so text overlap only counts as a copy when the meaning is close too.
    result = check_duplicates(question("Find the divisor?"), FakeLookup([match(STEM, 0.62)]))
    assert "near_duplicate" not in severities(result)


def test_a_question_is_not_its_own_duplicate():
    result = check_duplicates(
        question(), FakeLookup([match(STEM, 1.0, mid="gen-1", source="bank")])
    )
    assert result.passed


def test_repeat_of_our_own_bank_is_rejected_and_says_so():
    result = check_duplicates(
        question(), FakeLookup([match(STEM, 0.99, mid="gen-0", source="bank")])
    )
    assert "previously generated" in result.flags[0].message
