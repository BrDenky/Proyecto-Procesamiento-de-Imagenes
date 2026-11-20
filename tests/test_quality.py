import pytest

from deslizamientos.config import QualityConfig
from deslizamientos.domain.quality import (
    Quality,
    YearCoverage,
    YearPair,
    classify_year,
    classify_years,
    consecutive_pairs,
    custom_pair,
    usable_years,
)

CFG = QualityConfig(min_obs=3, min_scenes=10, reliable_coverage=0.8, caution_coverage=0.5)

# Cifras de escenas y cobertura (≥1 obs) del notebook; la cobertura con ≥3 obs es ilustrativa.
NOTEBOOK = [
    YearCoverage(2018, 4, 0.764, 0.30),
    YearCoverage(2019, 65, 0.993, 0.95),
    YearCoverage(2020, 58, 0.998, 0.97),
    YearCoverage(2021, 55, 0.964, 0.70),
    YearCoverage(2022, 41, 0.980, 0.90),
    YearCoverage(2023, 54, 0.998, 0.96),
    YearCoverage(2024, 56, 0.999, 0.97),
    YearCoverage(2025, 60, 0.999, 0.97),
]


def test_classification_of_notebook_series():
    q = classify_years(NOTEBOOK, CFG)
    assert q[2018] is Quality.EXCLUDED
    assert q[2021] is Quality.CAUTION
    assert all(q[y] is Quality.RELIABLE for y in (2019, 2020, 2022, 2023, 2024, 2025))


def test_few_scenes_but_good_coverage_is_caution():
    assert classify_year(YearCoverage(2018, 4, 0.9, 0.85), CFG) is Quality.CAUTION


def test_zero_scenes_is_excluded():
    assert classify_year(YearCoverage(2017, 0, 0.0, 0.0), CFG) is Quality.EXCLUDED


def test_coverage_validation():
    with pytest.raises(ValueError):
        YearCoverage(2020, 10, 1.2, 0.5)
    with pytest.raises(ValueError):
        YearCoverage(2020, 10, 0.5, 0.6)


def test_consecutive_pairs_skip_excluded_and_assign_persistence():
    pairs = consecutive_pairs(classify_years(NOTEBOOK, CFG))
    assert [p.label for p in pairs] == [
        "2019→2020",
        "2020→2021",
        "2021→2022",
        "2022→2023",
        "2023→2024",
        "2024→2025",
    ]
    assert pairs[0].persistence_year == 2021
    assert pairs[-1].persistence_year is None
    assert pairs[1].quality is Quality.CAUTION  # involucra 2021


def test_excluded_year_in_the_middle_is_bridged():
    q = {2019: Quality.RELIABLE, 2020: Quality.EXCLUDED, 2021: Quality.RELIABLE}
    pairs = consecutive_pairs(q)
    assert [(p.year_from, p.year_to) for p in pairs] == [(2019, 2021)]


def test_overrides_force_inclusion_and_exclusion():
    q = classify_years(NOTEBOOK, CFG)
    years = usable_years(q, overrides={2018: True, 2021: False})
    assert 2018 in years and 2021 not in years
    assert usable_years(q, include_caution=False) == [2019, 2020, 2022, 2023, 2024, 2025]


def test_custom_pair_uses_next_available_year_for_persistence():
    q = classify_years(NOTEBOOK, CFG)
    pair = custom_pair(2020, 2023, q, [2019, 2020, 2023, 2025])
    assert pair.persistence_year == 2025
    assert pair.quality is Quality.RELIABLE


def test_pair_validation():
    with pytest.raises(ValueError):
        YearPair(2021, 2020, Quality.RELIABLE)
    with pytest.raises(ValueError):
        YearPair(2020, 2021, Quality.RELIABLE, persistence_year=2021)
