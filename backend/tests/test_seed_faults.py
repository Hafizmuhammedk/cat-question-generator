from qgen.eval.seed_faults import (
    drop_fact,
    flip_key,
    mislabel_difficulty,
    probe,
    renumber,
)
from qgen.schemas import Difficulty, QuestionSpec, QuestionType
from tests.test_structural import make_question

TITA = QuestionSpec(
    topic="Arithmetic", subtopic="Percentages", difficulty=Difficulty.EASY, qtype=QuestionType.TITA
)


def test_flip_key_moves_an_mcq_key_to_the_next_option():
    assert flip_key(make_question(answer="B")).answer == "C"
    assert flip_key(make_question(answer="D")).answer == "A"


def test_flip_key_keeps_everything_else_including_the_id():
    original = make_question()
    flipped = flip_key(original)
    assert flipped.id == original.id  # so the duplicate check still skips its own original
    assert flipped.model_dump(exclude={"answer"}) == original.model_dump(exclude={"answer"})


def test_flip_key_on_a_tita_answer_is_off_by_one_or_ten_percent():
    assert flip_key(make_question(spec=TITA, options=(), answer="24")).answer == "25"
    assert flip_key(make_question(spec=TITA, options=(), answer="2.5")).answer == "2.75"


def test_drop_fact_hides_a_number_the_code_relies_on_everywhere_it_appears():
    question = make_question(
        stem="A shop buys at 200 and sells at 250. Profit on 200, as a percent?",
        solution_code="answer = (250 - 200) / 200 * 100",
    )
    dropped = drop_fact(question)
    assert dropped is not None
    assert "200" not in dropped.stem and "250" in dropped.stem
    assert dropped.stem.count("k") >= 2
    assert dropped.solution_code == question.solution_code


def test_drop_fact_picks_another_letter_when_k_is_taken():
    question = make_question(stem="If 3k = 12, what is k?", solution_code="answer = 12 / 3")
    dropped = drop_fact(question)
    assert dropped is not None
    assert "m" in dropped.stem and "12" not in dropped.stem


def test_drop_fact_leaves_fractions_like_the_given_pi_alone():
    question = make_question(
        stem="The circumference is 22 cm. Find the radius. (Use pi = 22/7)",
        solution_code="answer = 22 / (2 * 22 / 7)",
    )
    dropped = drop_fact(question)
    assert dropped is not None
    assert dropped.stem == "The circumference is k cm. Find the radius. (Use pi = 22/7)"


def test_drop_fact_needs_a_number_in_the_stem():
    assert drop_fact(make_question(stem="What is the answer?")) is None


def test_mislabel_goes_to_the_level_furthest_from_the_judges():
    question = make_question()
    assert mislabel_difficulty(question, Difficulty.EASY).spec.difficulty is Difficulty.HARD
    assert mislabel_difficulty(question, Difficulty.HARD).spec.difficulty is Difficulty.EASY
    # From medium every level is one step away; pick hard, and the report says gap 1.
    assert mislabel_difficulty(question, Difficulty.MEDIUM).spec.difficulty is Difficulty.HARD


def test_renumber_changes_every_number_but_nothing_else():
    assert renumber("A train 120 m long crosses a pole in 6 s at 72 km/h.") == (
        "A train 144 m long crosses a pole in 7 s at 86 km/h."
    )
    assert renumber("no numbers") == "no numbers"


def test_probe_wraps_any_text_for_the_duplicate_check():
    question = probe("dup-1", "Some stem text.")
    assert question.id == "dup-1"
    assert question.stem == "Some stem text."
