import pytest
from fromage_grader.distribution import band_distribution

POINTS = [0, 1, 2.5, 4]


def test_unanimous():
    d = band_distribution([2, 2, 2], POINTS)
    assert d.modal_band == 2
    assert d.counts == {0: 0, 1: 0, 2: 3, 3: 0}
    assert d.expected_points == 2.5
    assert d.spread == 0


def test_split_with_clear_mode():
    d = band_distribution([1, 2, 2], POINTS)
    assert d.modal_band == 2
    assert d.expected_points == pytest.approx((1 + 2.5 + 2.5) / 3)
    assert d.spread == 1


def test_tie_goes_to_the_lower_band():
    d = band_distribution([3, 1, 3, 1], POINTS)
    assert d.modal_band == 1
    assert d.expected_points == pytest.approx(2.5)
    assert d.spread == 2


def test_three_way_tie_goes_to_the_lowest():
    assert band_distribution([3, 2, 1], POINTS).modal_band == 1


def test_single_sample():
    d = band_distribution([3], POINTS)
    assert d.modal_band == 3
    assert d.expected_points == 4
    assert d.spread == 0
    assert d.n == 1


def test_no_samples_is_an_error():
    with pytest.raises(ValueError):
        band_distribution([], POINTS)


def test_band_out_of_range_is_an_error():
    with pytest.raises(ValueError):
        band_distribution([4], POINTS)
