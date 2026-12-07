from pathlib import Path

import pytest
from fromage_exam_definition import load_exam_definition
from fromage_grader.points import UnknownCriterionError, estimate_score

A2 = load_exam_definition(
    Path(__file__).resolve().parents[3] / "content" / "exams" / "delf-a2-tp.yaml"
)
KEYS = [c.key for c in A2.grid]


def test_all_top_bands_make_25():
    result = estimate_score(A2.grid, {k: 3 for k in KEYS})
    assert result.total == 25
    assert result.missing == [] and result.not_assessed == []


def test_all_zero_bands_make_0():
    assert estimate_score(A2.grid, {k: 0 for k in KEYS}).total == 0


def test_mixed_bands_sum_each_criterions_own_points():
    bands = {
        "entretien_dirige": 2,  # 2.5
        "monologue_suivi": 1,  # 1
        "exercice_en_interaction": 3,  # 4
        "lexique": 2,  # 3
        "morphosyntaxe": 1,  # 1
        "phonologie": 2,  # 2.5
    }
    result = estimate_score(A2.grid, bands)
    assert result.total == 14
    assert result.points["lexique"] == 3


def test_missing_criterion_scores_zero_and_is_reported():
    bands = {k: 3 for k in KEYS if k != "lexique"}
    result = estimate_score(A2.grid, bands)
    assert result.total == 20
    assert result.missing == ["lexique"]


def test_criterion_not_assessed_scores_zero_and_is_reported_separately():
    bands = {k: 3 for k in KEYS}
    bands["phonologie"] = None
    result = estimate_score(A2.grid, bands)
    assert result.total == 21
    assert result.not_assessed == ["phonologie"]
    assert result.missing == []


def test_unknown_criterion_is_an_error():
    with pytest.raises(UnknownCriterionError):
        estimate_score(A2.grid, {"fluency": 2})


@pytest.mark.parametrize("band", [-1, 4])
def test_band_out_of_range_is_an_error(band):
    with pytest.raises(ValueError):
        estimate_score(A2.grid, {"lexique": band})
