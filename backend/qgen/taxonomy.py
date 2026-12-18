"""CAT Quant syllabus and the difficulty rubric.

The rubric text goes into the generation prompt and the difficulty classifier prompt
word for word, so both use the same definition of "hard".
"""

from enum import StrEnum
from types import MappingProxyType


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


TOPICS: MappingProxyType[str, tuple[str, ...]] = MappingProxyType(
    {
        "Arithmetic": (
            "Percentages",
            "Profit and Loss",
            "Simple and Compound Interest",
            "Ratio and Proportion",
            "Mixtures and Alligations",
            "Time and Work",
            "Time, Speed and Distance",
            "Averages",
        ),
        "Algebra": (
            "Linear Equations",
            "Quadratic Equations",
            "Inequalities",
            "Functions",
            "Logarithms",
        ),
        "Number System": (
            "Divisibility and Remainders",
            "HCF and LCM",
            "Factors",
            "Base Systems",
        ),
        "Geometry": (
            "Triangles",
            "Circles",
            "Polygons",
            "Mensuration",
            "Coordinate Geometry",
        ),
        "Modern Math": (
            "Permutations and Combinations",
            "Probability",
            "Progressions",
            "Set Theory",
        ),
    }
)

DIFFICULTY_RUBRIC: MappingProxyType[Difficulty, str] = MappingProxyType(
    {
        Difficulty.EASY: (
            "One concept applied directly. One or two computational steps. "
            "A prepared student solves it in under a minute."
        ),
        Difficulty.MEDIUM: (
            "One or two concepts. Three to four steps, or a small trap such as a "
            "base that changes between two percentage changes. About two minutes."
        ),
        Difficulty.HARD: (
            "Two or more concepts combined, five or more steps, or a non-obvious "
            "insight (a substitution, a symmetry, casework). Three minutes or more."
        ),
    }
)


def is_known_subtopic(topic: str, subtopic: str) -> bool:
    return subtopic in TOPICS.get(topic, ())
