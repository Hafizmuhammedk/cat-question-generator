from qgen.schemas import Difficulty, GeneratedQuestion, QuestionSpec, QuestionType, Severity
from qgen.validate.structural import check_structure


def make_question(**overrides) -> GeneratedQuestion:
    base = {
        "id": "q1",
        "spec": QuestionSpec(
            topic="Arithmetic",
            subtopic="Percentages",
            difficulty=Difficulty.EASY,
            qtype=QuestionType.MCQ,
        ),
        "stem": "The price of a book rises from Rs. 200 to Rs. 250. By what percent did it rise?",
        "options": ("20%", "25%", "30%", "50%"),
        "answer": "B",
        "explanation": "Increase is 50 on a base of 200, which is 25%.",
        "solution_code": "answer = (250 - 200) / 200 * 100",
        "claimed_difficulty": Difficulty.EASY,
    }
    return GeneratedQuestion(**{**base, **overrides})


def codes(result) -> dict[str, Severity]:
    return {flag.code: flag.severity for flag in result.flags}


def test_clean_mcq_passes():
    result = check_structure(make_question())
    assert result.passed
    assert result.evidence["option_values"] == [20, 25, 30, 50]


def test_wrong_option_count_fails():
    result = check_structure(make_question(options=("20%", "25%", "30%")))
    assert codes(result)["wrong_option_count"] is Severity.FAIL


def test_numerically_equal_options_are_duplicates():
    result = check_structure(make_question(options=("0.5", "1/2", "30%", "50%")))
    assert codes(result)["duplicate_options"] is Severity.FAIL


def test_textually_equal_options_are_duplicates():
    result = check_structure(make_question(options=("Both", " both ", "Neither", "Only one")))
    assert codes(result)["duplicate_options"] is Severity.FAIL


def test_answer_must_be_a_letter_within_options():
    assert codes(check_structure(make_question(answer="E")))["bad_answer_key"] is Severity.FAIL
    assert codes(check_structure(make_question(answer="25%")))["bad_answer_key"] is Severity.FAIL


def test_lowercase_answer_letter_is_accepted():
    assert check_structure(make_question(answer="b")).passed


def test_escape_options_need_review():
    result = check_structure(make_question(options=("20%", "25%", "30%", "None of these")))
    assert codes(result)["escape_option"] is Severity.WARN


def test_empty_fields_fail():
    flags = codes(check_structure(make_question(stem="  ", explanation="")))
    assert flags["empty_stem"] is Severity.FAIL
    assert flags["empty_explanation"] is Severity.FAIL


def test_missing_solution_code_needs_review():
    assert codes(check_structure(make_question(solution_code="")))["no_solution_code"] is (
        Severity.WARN
    )


def tita(**overrides) -> GeneratedQuestion:
    spec = QuestionSpec(
        topic="Number System",
        subtopic="Factors",
        difficulty=Difficulty.MEDIUM,
        qtype=QuestionType.TITA,
    )
    return make_question(**{"spec": spec, "options": (), "answer": "12", **overrides})


def test_clean_tita_passes():
    assert check_structure(tita()).passed


def test_tita_with_options_fails():
    assert codes(check_structure(tita(options=("1", "2", "3", "4"))))["tita_has_options"] is (
        Severity.FAIL
    )


def test_tita_answer_must_be_numeric():
    assert codes(check_structure(tita(answer="twelve")))["bad_answer_key"] is Severity.FAIL


def test_non_integer_tita_answer_is_only_noted():
    result = check_structure(tita(answer="12.5"))
    assert codes(result)["tita_not_integer"] is Severity.INFO
    assert result.passed


def test_difficulty_drift_is_only_noted():
    result = check_structure(make_question(claimed_difficulty=Difficulty.HARD))
    assert codes(result)["difficulty_drift"] is Severity.INFO
