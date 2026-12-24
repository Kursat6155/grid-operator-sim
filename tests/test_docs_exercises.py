"""Checks that the teaching pages contain exercises and correct hand answers."""

from __future__ import annotations

import math
import re

import numpy as np
import pytest

from gridops import adequacy, cascade, data, gb2019, frequency, network


def test_docs_exist_and_have_exercises():
    for name in (
        "docs/00_basics.md",
        "docs/01_frequency.md",
        "docs/02_adequacy.md",
        "docs/03_network_and_cascades.md",
        "docs/04_operating_the_grid.md",
    ):
        with open(name, encoding="utf-8") as handle:
            text = handle.read()
        assert "## Exercises" in text, name
        assert "<summary>Short answers</summary>" in text, name
        exercise_section = text.split("## Exercises", 1)[1]
        numbered = re.findall(r"^\d\. ", exercise_section, flags=re.MULTILINE)
        assert len(numbered) >= 8, name  # five questions plus at least answers


def test_basics_answers():
    assert math.isclose(50.0 * 500.0 / (2.0 * 100000.0), 0.125)
    assert math.isclose(50.0 - 750.0 / 1700.0, 49.55882352941176, abs_tol=1e-5)
    assert math.isclose(0.9 * 0.1 + 0.1 * 0.9 + 0.01, 0.19)
    assert math.isclose(0.09 * 20 + 0.09 * 70 + 0.01 * 120, 9.3)
    # Three-bus exercise 4: injections -50 and -60 MW.
    b = np.array([[1250.0, -250.0], [-250.0, 750.0]])
    theta = np.linalg.solve(b, np.array([-50.0, -60.0]))
    assert theta[0] == pytest.approx(-0.06)
    assert theta[1] == pytest.approx(-0.1)
    assert 250.0 * (theta[0] - theta[1]) == pytest.approx(10.0)


def test_frequency_answers():
    conditions = data.load_system_conditions()
    services = data.load_gb_response_services()
    assert frequency.demand_damping_mw_per_hz(28000.0) == pytest.approx(675.8620689655, rel=1e-6)
    july = gb2019.july1_scenario(services, conditions)
    total_slope = july["holding_mw"] / 0.5 + frequency.demand_damping_mw_per_hz(28000.0)
    f_ss = 50.0 - 1000.0 / total_slope
    assert f_ss == pytest.approx(49.6491, abs=1e-4)
    f10 = 50.0 - (737.0 / 700.0) * (1.0 - math.exp(-10.0 / 12.0))
    assert f10 == pytest.approx(49.4047, abs=1e-4)
    time_constant = 2.0 * 210000.0 / (50.0 * 700.0)
    assert time_constant == pytest.approx(12.0)


def test_adequacy_answers():
    hand = adequacy.two_unit_hand_example()
    assert hand["exact"]["lole_hours"] == pytest.approx(0.28)
    assert hand["exact"]["eens_mwh"] == pytest.approx(11.6)
    units = data.load_rts_units()
    load = data.load_rts_load_curve()
    exact = adequacy.exact_adequacy(units, load)
    assert exact["n_capacity_states"] == 3180
    assert exact["total_capacity_mw"] == pytest.approx(3405.0)
    # Load 110 MW exercise: same LOLP, deficits 110, 60, 10.
    assert 0.02 * 110 + 0.08 * 60 + 0.18 * 10 == pytest.approx(8.8)
    assert 2 * 0.05 == pytest.approx(0.1)
    assert 2 * 0.05 * 20 == pytest.approx(2.0)


def test_network_and_cascade_answers():
    case = network.parse_matpower(data.load_matpower_text())
    ac = network.ac_power_flow(case)
    assert ac["converged"]
    assert ac["iterations"] == 4
    assert ac["total_loss_mw"] == pytest.approx(44.53, abs=0.02)
    assert cascade.overload_duration_s(
        180.0,
        rate_a=175.0,
        rate_b=193.0,
        rate_c=200.0,
    ) == pytest.approx(900.0)
    assert cascade.overload_duration_s(
        197.0,
        rate_a=175.0,
        rate_b=193.0,
        rate_c=200.0,
    ) == pytest.approx(60.0)
    assert cascade.overload_duration_s(
        205.0,
        rate_a=175.0,
        rate_b=193.0,
        rate_c=200.0,
    ) == pytest.approx(1.0)
    operation = cascade.base_operation(case, load_scale=1.10)
    result = cascade.simulate_cascade(
        case,
        generation_by_bus_mw=operation["generation_by_bus_mw"],
        load_by_bus_mw=operation["load_by_bus_mw"],
        outaged_branches=(6, 17),
    )
    assert result["load_shed_mw"] == pytest.approx(1255.8818, abs=1e-3)
    assert result["generation_tripped_mw"] == pytest.approx(result["load_shed_mw"], abs=1e-4)
