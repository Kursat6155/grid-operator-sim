"""Checks that the teaching pages contain exercises and correct hand answers."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np
import pytest

from gridops import adequacy, cascade, data, gb2019, frequency, network, voltage

ROOT = Path(__file__).resolve().parents[1]


def test_docs_exist_and_have_exercises():
    for name in (
        "docs/00_basics.md",
        "docs/01_frequency.md",
        "docs/02_adequacy.md",
        "docs/03_network_and_cascades.md",
        "docs/04_operating_the_grid.md",
        "docs/06_voltage_and_28_april.md",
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


def test_voltage_answers():
    # Exercise 1: P = Q = 0.
    v0 = voltage.two_bus_voltage_pu(0.0, 0.0, 1.8)
    assert v0 == pytest.approx(1.0991, abs=1e-4)
    assert 400.0 * v0 == pytest.approx(439.7, abs=0.1)

    # Exercise 2: starting point with P = 5.51 GW at 0.98 power factor.
    p = 5.51
    q = -math.tan(math.acos(0.98)) * p
    v_start = voltage.two_bus_voltage_pu(p, q, 1.8)
    assert 400.0 * v_start == pytest.approx(411.1, abs=0.1)

    # Exercise 3: first group split at 57.1 s.
    f = 57.1 / 80.0
    b = 1.8 + 0.4 * f
    p_before = 5.01 + 0.5 * (1.0 - f)
    dp = 0.355
    tan_phi = math.tan(math.acos(0.98))
    v_before = 400.0 * voltage.two_bus_voltage_pu(p_before, -tan_phi * p_before, b)
    v_after_q = 400.0 * voltage.two_bus_voltage_pu(
        p_before, -tan_phi * (p_before - dp), b
    )
    v_after = 400.0 * voltage.two_bus_voltage_pu(
        p_before - dp, -tan_phi * (p_before - dp), b
    )
    assert v_after_q - v_before == pytest.approx(1.30, abs=0.01)
    assert v_after - v_after_q == pytest.approx(1.20, abs=0.01)
    assert v_after - v_before == pytest.approx(2.50, abs=0.01)

    # Exercise 4: latest command at 16.1 s; 16.2 s is too late.
    for steps in (1, 2, 4):
        ok = voltage.simulate_voltage(
            voltage.VoltageConfig(manual_command_times_s=(16.1,) * steps)
        )
        late = voltage.simulate_voltage(
            voltage.VoltageConfig(manual_command_times_s=(16.2,) * steps)
        )
        assert ok.lost_gw == pytest.approx(0.355, abs=1e-9)
        assert late.lost_gw > 0.355
    at = voltage.simulate_voltage(
        voltage.VoltageConfig(manual_command_times_s=(16.1,))
    )
    assert at.voltages_kv[161] == pytest.approx(413.4, abs=0.05)

    # Exercise 5: robustness shares from the generated results file.
    results = json.loads((ROOT / "results" / "voltage_results.json").read_text(encoding="utf-8"))
    shares = {
        name: row["cascade_share"]
        for name, row in results["robustness"]["measures"].items()
    }
    assert shares["none"] == pytest.approx(0.56)
    assert shares["protection_review"] == pytest.approx(0.0)
    assert shares["manual_1_at_0s"] == pytest.approx(0.314)
    assert shares["manual_4_at_15s"] == pytest.approx(0.446)
