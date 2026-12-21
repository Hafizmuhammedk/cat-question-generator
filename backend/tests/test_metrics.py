import pytest

from qgen.eval.metrics import cohen_kappa, confusion, detection, ratio

LEVELS = ("easy", "medium", "hard")


def test_ratio_handles_an_empty_denominator():
    assert ratio(3, 4).value == 0.75
    assert ratio(0, 0).value is None
    assert str(ratio(3, 4)) == "3/4 (75%)"
    assert str(ratio(0, 0)) == "0/0 (n/a)"


def test_detection_counts_each_cell():
    predicted = [True, True, False, False, True]
    actual = [True, False, True, False, True]
    result = detection(predicted, actual)
    assert (result.tp, result.fp, result.fn, result.tn) == (2, 1, 1, 1)
    assert result.precision.value == pytest.approx(2 / 3)
    assert result.recall.value == pytest.approx(2 / 3)


def test_detection_with_no_positives_has_no_recall():
    result = detection([False, False], [False, False])
    assert result.recall.value is None
    assert result.precision.value is None


def test_detection_rejects_mismatched_lengths():
    with pytest.raises(ValueError):
        detection([True], [True, False])


def test_confusion_rows_are_the_first_label():
    table = confusion([("easy", "easy"), ("easy", "hard"), ("hard", "hard")], LEVELS)
    assert table["easy"] == {"easy": 1, "medium": 0, "hard": 1}
    assert table["hard"]["hard"] == 1
    assert sum(table["medium"].values()) == 0


def test_kappa_matches_a_hand_worked_example():
    # observed agreement 3/4; chance agreement .5*.25 + .5*.75 = .5
    a = ["y", "y", "n", "n"]
    b = ["y", "n", "n", "n"]
    assert cohen_kappa(a, b, ("y", "n")) == pytest.approx(0.5)


def test_kappa_is_one_for_perfect_agreement_and_none_when_undefined():
    assert cohen_kappa(["easy", "hard"], ["easy", "hard"], LEVELS) == pytest.approx(1.0)
    # Both raters always say "easy": chance agreement is 1, kappa is undefined.
    assert cohen_kappa(["easy", "easy"], ["easy", "easy"], LEVELS) is None
    assert cohen_kappa([], [], LEVELS) is None


def test_linear_weighting_penalises_far_misses_more():
    # Off by two levels on both items: the worst possible ordinal disagreement.
    assert cohen_kappa(["easy", "hard"], ["hard", "easy"], LEVELS, weighted=True) == pytest.approx(
        -1.0
    )
    near = cohen_kappa(
        ["easy", "medium", "hard"], ["medium", "medium", "hard"], LEVELS, weighted=True
    )
    exact = cohen_kappa(["easy", "medium", "hard"], ["medium", "medium", "hard"], LEVELS)
    assert near > exact  # a one-level miss is partial credit when weighted
