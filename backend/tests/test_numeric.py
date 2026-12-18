import math
import time

import pytest

from qgen.numeric import numbers_equal, parse_number


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("15", 15),
        ("-3", -3),
        ("1,200", 1200),
        ("12.5", 12.5),
        (".5", 0.5),
        ("3/4", 0.75),
        ("25%", 25),
        ("Rs. 1,200", 1200),
        ("₹ 450", 450),
        ("12 km/h", 12),
        ("45°", 45),
        ("√3", math.sqrt(3)),
        ("2√3", 2 * math.sqrt(3)),
        ("4π", 4 * math.pi),
        ("3√2/2", 3 * math.sqrt(2) / 2),
        ("sqrt(5)", math.sqrt(5)),
        ("16 sq cm", 16),
    ],
)
def test_parses_common_option_formats(text, expected):
    value = parse_number(text)
    assert value is not None
    assert math.isclose(value, expected)


@pytest.mark.parametrize("text", ["", "none of these", "2 and 3", "x + 1", "3/0"])
def test_returns_none_for_non_numbers(text):
    assert parse_number(text) is None


def test_adversarial_unit_text_does_not_backtrack():
    # This took over a minute with the old nested-quantifier regex.
    start = time.perf_counter()
    assert parse_number("1" + "a" * 60 + "!") is None
    assert parse_number("1" + " ab" * 20 + "!") is None
    assert time.perf_counter() - start < 0.1


def test_overlong_text_is_not_a_number():
    assert parse_number("1" * 100) is None


def test_numbers_equal_tolerates_float_noise():
    assert numbers_equal(0.1 + 0.2, 0.3)
    assert numbers_equal(1e6, 1e6 + 1e-4)
    assert not numbers_equal(33.33, 33.34)
