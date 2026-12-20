import json

import pytest

from qgen.corpus.ingest import load_concept_notes, parse_aqua_line, read_aqua_records

GOOD = {
    "question": "A shopkeeper marks an item 20% above cost and gives a 10% discount. Profit %?",
    "options": ["A)6", "B)8", "C)10", "D)12", "E)None of these"],
    "rationale": "1.2 x 0.9 = 1.08, so 8% profit.\nANSWER:B",
    "correct": "B",
}


def test_parses_a_valid_record_and_strips_option_letters():
    item = parse_aqua_line(json.dumps(GOOD), "aqua-test-1")
    assert item is not None
    assert item.id == "aqua-test-1"
    assert item.options == ("6", "8", "10", "12", "None of these")
    assert item.correct == "B"


def test_doubled_option_prefix_is_stripped():
    # About 1 in 60 AQuA train records repeat the letter: "A)A)12".
    doubled = {**GOOD, "options": ["A)A)6", "B) B)8", "C)C)10", "D)D)12", "E)E)None"]}
    item = parse_aqua_line(json.dumps(doubled), "aqua-train-9")
    assert item.options == ("6", "8", "10", "12", "None")


@pytest.mark.parametrize(
    "line",
    [
        "{not json",
        json.dumps([1, 2]),
        json.dumps({**GOOD, "question": ""}),
        json.dumps({**GOOD, "question": "x" * 5000}),
        json.dumps({**GOOD, "correct": "Z"}),
        json.dumps({**GOOD, "options": ["A)1", "B)2"]}),
        json.dumps({**GOOD, "options": "A)1 B)2"}),
        json.dumps({k: v for k, v in GOOD.items() if k != "rationale"}),
    ],
)
def test_malformed_records_are_skipped(line):
    assert parse_aqua_line(line, "x") is None


def test_read_aqua_records_respects_limit_and_skips_bad_lines(tmp_path):
    path = tmp_path / "train.json"
    path.write_text("\n".join([json.dumps(GOOD), "{bad", json.dumps(GOOD), json.dumps(GOOD)]))
    items = read_aqua_records(path, split="train", limit=2)
    assert [i.id for i in items] == ["aqua-train-0", "aqua-train-2"]


def test_concept_notes_are_chunked_by_subtopic(tmp_path):
    (tmp_path / "arithmetic.md").write_text(
        "# Arithmetic\n\n## Percentages\n- a\n- b\n\n## Averages\n- c\n"
    )
    chunks = load_concept_notes(tmp_path)
    assert [(c.topic, c.subtopic) for c in chunks] == [
        ("Arithmetic", "Percentages"),
        ("Arithmetic", "Averages"),
    ]
    assert "- a\n- b" in chunks[0].text


def test_bundled_concept_notes_cover_every_topic():
    from qgen.corpus.ingest import CONCEPT_NOTES_DIR
    from qgen.taxonomy import TOPICS

    topics = {chunk.topic for chunk in load_concept_notes(CONCEPT_NOTES_DIR)}
    assert topics == set(TOPICS)
