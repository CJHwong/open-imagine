"""A measured memory line over H3 rows, the one shape every new H3 memory fit takes.

Each fit is a handful of runs on one machine: the packed rows of the run (`h3_layout.H3Cost.rows`)
and the peak it reached, with its margin already added. A run of exactly a measured point's rows
reads that point's figure, and only that figure is a measurement. Between two runs the figure
follows the straight line between them, and under the smallest run it keeps that run's figure,
because the weights set a floor; both are inferred, so both are Bounded. Past the largest run no
run measured anything, so the line names no figure.
"""

from dataclasses import dataclass
from itertools import pairwise

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded


@dataclass(frozen=True)
class PeakLine:
    """Measured `(rows, GiB)` points, at least one, in rising order of rows."""

    points: tuple[tuple[int, float], ...]

    def __post_init__(self):
        rows = [count for count, _ in self.points]
        if not rows or any(left >= right for left, right in pairwise(rows)):
            raise ValueError("A peak line needs its points in rising order of rows, each once.")

    def at(self, rows: int) -> float | None:
        """The measured figure at a point, a Bounded one under or between points, or None past
        the largest run."""
        measured = dict(self.points)
        if rows in measured:
            return measured[rows]
        low_rows, low = self.points[0]
        if rows < low_rows:
            return Bounded(low)
        for (left_rows, left), (right_rows, right) in pairwise(self.points):
            if rows < right_rows:
                return Bounded(left + (right - left) * (rows - left_rows) / (right_rows - left_rows))
        return None
