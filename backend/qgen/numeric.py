"""Turn option text like "Rs. 1,200", "2√3" or "25%" into a float.

Options are compared numerically in three places: duplicate options, matching the
sandbox result against the key, and spotting when two options both match the
computed answer. Anything that isn't clearly a single number returns None, and
callers treat it as text.

A percentage is read as the number shown ("25%" -> 25.0). The generator prompt
asks solution code to return values in the same unit the options use.
"""

import math
import re

_NUM = r"\d+(?:\.\d+)?|\.\d+"
_VALUE = re.compile(
    rf"^(?P<sign>[-+])?(?P<coef>{_NUM})?(?:√(?P<rad>{_NUM}))?(?P<pi>π)?(?:/(?P<den>{_NUM}))?$"
)
_SQRT_CALL = re.compile(r"sqrt\(\s*(" + _NUM + r")\s*\)")
_PI_WORD = re.compile(r"\bpi\b")
_CURRENCY = re.compile(r"^(?:rs\.?|inr|₹|\$|usd)\s*")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3})")
# Possessive quantifiers (++, *+) so a long run of letters can't trigger
# catastrophic backtracking. Option text comes from the LLM, so treat it as hostile.
_TRAILING_UNITS = re.compile(r"(?:\s*+[a-z°²³%]++(?:/[a-z]++)?+\.?+)++$")

MAX_OPTION_CHARS = 64
REL_TOL = 1e-6
ABS_TOL = 1e-9


def parse_number(text: str) -> float | None:
    if len(text) > MAX_OPTION_CHARS:
        return None
    s = text.strip().lower()
    s = _SQRT_CALL.sub(r"√\1", s)
    s = _PI_WORD.sub("π", s)
    s = _CURRENCY.sub("", s)
    s = _THOUSANDS.sub("", s)
    s = _TRAILING_UNITS.sub("", s)
    s = s.replace(" ", "")

    match = _VALUE.match(s)
    if not match or not (match["coef"] or match["rad"] or match["pi"]):
        return None

    value = float(match["coef"]) if match["coef"] else 1.0
    if match["rad"]:
        value *= math.sqrt(float(match["rad"]))
    if match["pi"]:
        value *= math.pi
    if match["den"]:
        denominator = float(match["den"])
        if denominator == 0:
            return None
        value /= denominator
    return -value if match["sign"] == "-" else value


def numbers_equal(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL)
