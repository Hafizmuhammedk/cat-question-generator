"""Integration tests: real local embeddings (bge-small) and a real Chroma index."""

import pytest

from qgen.corpus.ingest import ConceptNote, ReferenceItem, index_reference
from qgen.embeddings import LocalEmbeddings
from qgen.retrieval import EmptyIndexError, ReferenceIndex
from qgen.schemas import Difficulty, QuestionSpec, QuestionType

MODEL_CACHE = __import__("pathlib").Path(__file__).resolve().parents[1] / "var" / "models"

ITEMS = [
    ReferenceItem(
        id="aqua-1",
        question="A trader marks goods 25% above cost price and allows a 10% discount. "
        "Find his profit percent.",
        options=("10", "12.5", "15", "20", "None"),
        correct="B",
        rationale="1.25 x 0.9 = 1.125",
    ),
    ReferenceItem(
        id="aqua-2",
        question="Two trains 120 m and 80 m long run in opposite directions at 40 km/h and "
        "50 km/h. How long do they take to cross each other?",
        options=("6 s", "8 s", "10 s", "12 s", "None"),
        correct="B",
        rationale="relative speed 90 km/h = 25 m/s; 200/25 = 8",
    ),
    ReferenceItem(
        id="aqua-3",
        question="How many ways can 5 people sit around a round table?",
        options=("24", "60", "120", "12", "None"),
        correct="A",
        rationale="(5-1)! = 24",
    ),
]
NOTES = [
    ConceptNote("Arithmetic", "Profit and Loss", "Profit % is on cost price."),
    ConceptNote("Modern Math", "Permutations and Combinations", "Circular: (n-1)!"),
]


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    embeddings = LocalEmbeddings(cache_dir=MODEL_CACHE)
    directory = tmp_path_factory.mktemp("chroma")
    index_reference(directory, embeddings, ITEMS, NOTES)
    return ReferenceIndex.open(directory, embeddings)


def spec(topic, subtopic):
    return QuestionSpec(
        topic=topic, subtopic=subtopic, difficulty=Difficulty.MEDIUM, qtype=QuestionType.MCQ
    )


def test_exemplars_come_from_the_matching_subtopic(index):
    exemplars = index.exemplars(spec("Arithmetic", "Profit and Loss"), k=1)
    assert [e.id for e in exemplars] == ["aqua-1"]
    assert exemplars[0].options[1] == "12.5"


def test_concept_notes_are_retrieved_separately_from_questions(index):
    notes = index.concept_notes(spec("Modern Math", "Permutations and Combinations"), k=1)
    assert notes == ["Permutations and Combinations: Circular: (n-1)!"]


def test_paraphrase_scores_far_higher_than_an_unrelated_question(index):
    paraphrase = (
        "Goods are marked up 25% over their cost, then sold at a 10% discount. "
        "What is the profit percentage?"
    )
    top = index.nearest(paraphrase, k=3)
    assert top[0].id == "aqua-1"
    assert top[0].similarity > 0.85
    assert top[-1].similarity < top[0].similarity - 0.15


def test_bank_entries_are_found_as_neighbours(index):
    index.add_to_bank("gen-1", "In how many ways can 6 friends be seated at a circular table?")
    matches = index.nearest("Number of ways to seat 6 friends around a round table", k=2)
    assert matches[0].id == "gen-1"
    assert matches[0].source == "bank"


def test_opening_an_empty_index_fails_loudly(tmp_path):
    # An interrupted ingest leaves an empty collection. Without this check every
    # duplicate lookup would return nothing and a verbatim copy would pass.
    with pytest.raises(EmptyIndexError, match="qgen ingest"):
        ReferenceIndex.open(tmp_path, LocalEmbeddings(cache_dir=MODEL_CACHE))
