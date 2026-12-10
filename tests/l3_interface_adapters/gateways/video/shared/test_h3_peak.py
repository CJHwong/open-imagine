import pytest

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.gateways.video.shared.h3_peak import PeakLine

LINE = PeakLine(((100, 10.0), (200, 12.0), (400, 13.0)))


def test_a_run_reads_its_own_figure_and_the_line_between_runs():
    assert [LINE.at(rows) for rows in (100, 150, 200, 300, 400)] == [10.0, 11.0, 12.0, 12.5, 13.0]


def test_only_a_measured_point_reads_as_measured():
    """Between runs and under the smallest the figure is inferred, so it is a bound."""
    assert [type(LINE.at(rows)) for rows in (100, 200, 400)] == [float, float, float]
    assert all(isinstance(LINE.at(rows), Bounded) for rows in (1, 99, 101, 150, 399))


def test_a_run_under_the_smallest_keeps_its_figure():
    assert LINE.at(1) == 10.0


def test_a_run_past_the_largest_has_no_measured_figure():
    assert LINE.at(401) is None


def test_a_single_run_holds_its_own_figure_and_no_more():
    one = PeakLine(((100, 10.0),))
    assert (one.at(50), one.at(100), one.at(101)) == (10.0, 10.0, None)
    assert isinstance(one.at(50), Bounded) and not isinstance(one.at(100), Bounded)


@pytest.mark.parametrize("points", ((), ((200, 1.0), (100, 2.0)), ((100, 1.0), (100, 2.0))))
def test_points_rise_in_rows_each_once(points):
    with pytest.raises(ValueError, match="rising order"):
        PeakLine(points)
