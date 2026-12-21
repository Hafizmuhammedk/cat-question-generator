"""Small, dependency-free metrics for the evaluation.

Everything here works on plain lists, so the numbers in the report can be
checked by hand. Each rate keeps its counts, because "80%" means very
different things for 4/5 and 400/500, and most of our sets are small.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Ratio:
    hits: int
    total: int

    @property
    def value(self) -> float | None:
        return self.hits / self.total if self.total else None

    def __str__(self) -> str:
        if self.value is None:
            return f"{self.hits}/{self.total} (n/a)"
        return f"{self.hits}/{self.total} ({self.value:.0%})"

    def to_dict(self) -> dict:
        value = None if self.value is None else round(self.value, 3)
        return {"hits": self.hits, "total": self.total, "value": value}


def ratio(hits: int, total: int) -> Ratio:
    return Ratio(hits, total)


@dataclass(frozen=True)
class Detection:
    """How well a yes/no check finds the cases that really are problems."""

    tp: int
    fp: int
    fn: int
    tn: int

    @property
    def precision(self) -> Ratio:
        return ratio(self.tp, self.tp + self.fp)

    @property
    def recall(self) -> Ratio:
        return ratio(self.tp, self.tp + self.fn)

    def to_dict(self) -> dict:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "tn": self.tn,
            "precision": self.precision.to_dict(),
            "recall": self.recall.to_dict(),
        }


def detection(predicted: Sequence[bool], actual: Sequence[bool]) -> Detection:
    if len(predicted) != len(actual):
        raise ValueError(f"{len(predicted)} predictions for {len(actual)} labels")
    pairs = list(zip(predicted, actual, strict=True))
    return Detection(
        tp=sum(p and a for p, a in pairs),
        fp=sum(p and not a for p, a in pairs),
        fn=sum(a and not p for p, a in pairs),
        tn=sum(not p and not a for p, a in pairs),
    )


def confusion(
    pairs: Iterable[tuple[str, str]],
    labels: Sequence[str],
    columns: Sequence[str] | None = None,
) -> dict[str, dict[str, int]]:
    """Counts as {row label: {column label: n}}; rows are the first item of each pair.

    Columns default to the row labels (a square table, rater against rater).
    """
    table = {row: dict.fromkeys(columns or labels, 0) for row in labels}
    for row, column in pairs:
        table[row][column] += 1
    return table


def cohen_kappa(
    a: Sequence[str], b: Sequence[str], labels: Sequence[str], *, weighted: bool = False
) -> float | None:
    """Agreement between two raters beyond what chance would give.

    With `weighted`, disagreements are penalised by distance (linear weights),
    which suits ordered labels like easy < medium < hard: calling a hard
    question medium is a smaller miss than calling it easy.

    Returns None when kappa is undefined: no items, or chance agreement is
    already perfect (both raters used one label throughout).
    """
    if len(a) != len(b):
        raise ValueError(f"{len(a)} ratings against {len(b)}")
    n = len(a)
    if n == 0:
        return None
    index = {label: i for i, label in enumerate(labels)}
    k = len(labels)

    def weight(i: int, j: int) -> float:
        if weighted:
            return abs(i - j) / (k - 1) if k > 1 else 0.0
        return 0.0 if i == j else 1.0

    observed = sum(weight(index[x], index[y]) for x, y in zip(a, b, strict=True)) / n
    share_a = [sum(x == label for x in a) / n for label in labels]
    share_b = [sum(y == label for y in b) / n for label in labels]
    expected = sum(weight(i, j) * share_a[i] * share_b[j] for i in range(k) for j in range(k))
    if expected == 0:
        return None
    return 1 - observed / expected
