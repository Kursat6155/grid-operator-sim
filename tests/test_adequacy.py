"""Tests for capacity outage convolution, exact adequacy and sequential MC."""

from __future__ import annotations

import numpy as np
import pytest

from gridops import adequacy, data


def test_two_unit_hand_example():
    hand = adequacy.two_unit_hand_example()
    table = hand["outage_table"]
    assert [row["available_mw"] for row in table] == [0.0, 50.0, 100.0, 150.0]
    assert [row["probability"] for row in table] == pytest.approx([0.02, 0.08, 0.18, 0.72])
    assert hand["exact"]["lole_hours"] == pytest.approx(0.28)
    assert hand["exact"]["eens_mwh"] == pytest.approx(11.6)


def test_single_unit_analytic():
    units = [
        {
            "capacity_mw": 130.0,
            "count": 1,
            "forced_outage_rate": 0.05,
            "mttf_h": 190.0,
            "mttr_h": 10.0,
        }
    ]
    load = np.array([50.0, 120.0, 120.0, 50.0])
    result = adequacy.exact_adequacy(units, load)
    assert result["lole_hours"] == pytest.approx(4 * 0.05)
    assert result["eens_mwh"] == pytest.approx(0.05 * (50.0 + 120.0 + 120.0 + 50.0))


def test_rts_exact_matches_published_values():
    units = data.load_rts_units()
    load = data.load_rts_load_curve()
    assert len(load) == 8736
    assert load.max() == pytest.approx(2850.0)
    result = adequacy.exact_adequacy(units, load)
    assert result["total_capacity_mw"] == pytest.approx(3405.0)
    assert result["lole_hours_per_year"] == pytest.approx(9.394175, abs=2e-4)
    assert result["eens_mwh_per_year"] == pytest.approx(1176.298, abs=0.1)
    assert round(result["lole_hours_per_year"], 3) == pytest.approx(9.394)
    assert round(result["eens_mwh_per_year"]) == 1176


def test_load_curve_weekly_and_daily_order():
    load = data.load_rts_load_curve()
    # Peak week 51 is the annual peak week; its Tuesday is the weekly peak
    # weekday (100%), and hour 18 is 100% in that season/day shape.
    week51_tuesday = load[(50 * 7 + 1) * 24 : (50 * 7 + 2) * 24]
    assert week51_tuesday.max() == pytest.approx(2850.0)
    assert week51_tuesday.argmax() + 1 == 18
    # Saturday and Sunday of week 51 use the weekend shape.
    week51_sat = load[(50 * 7 + 5) * 24 : (50 * 7 + 6) * 24]
    week51_sun = load[(50 * 7 + 6) * 24 : (50 * 7 + 7) * 24]
    assert week51_sat.max() == pytest.approx(2850.0 * 0.77)
    assert week51_sun.max() == pytest.approx(2850.0 * 0.75)


def test_sequential_monte_carlo_seed_and_interval():
    units = data.load_rts_units()
    load = data.load_rts_load_curve()
    first = adequacy.sequential_monte_carlo(
        units, load, years=40, seed=12345, track_every=10
    )
    second = adequacy.sequential_monte_carlo(
        units, load, years=40, seed=12345, track_every=10
    )
    assert np.array_equal(first["lole_samples"], second["lole_samples"])
    assert np.array_equal(first["eens_samples"], second["eens_samples"])
    assert first["lole_ci_low_h"] <= first["lole_mean_h"] <= first["lole_ci_high_h"]
    assert first["eens_ci_low_mwh"] <= first["eens_mean_mwh"] <= first["eens_ci_high_mwh"]
    assert len(first["history"]) == 5


def test_sequential_mc_hand_case_has_expected_mean():
    units = adequacy.two_unit_hand_example()["units"]
    load = np.array([120.0])
    result = adequacy.sequential_monte_carlo(
        units, load, years=2000, seed=7, track_every=500
    )
    assert result["lole_mean_h"] == pytest.approx(0.28, abs=0.06)
    assert result["eens_mean_mwh"] == pytest.approx(11.6, abs=2.5)
