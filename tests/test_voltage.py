"""Tests for the frozen two-bus overvoltage cascade model."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from gridops import network, voltage

ROOT = Path(__file__).resolve().parents[1]


def test_zero_power_hand_solution():
    e = 1.02
    x = 0.04
    b = 1.8
    expected = e / (1.0 - b * x)
    assert voltage.two_bus_voltage_pu(0.0, 0.0, b) == pytest.approx(expected, rel=1e-12)
    assert voltage.solve_voltage_pu(0.0, b) == pytest.approx(expected, rel=1e-12)
    assert voltage.two_bus_voltage_pu(0.0, 0.0, 0.0) == pytest.approx(e)


def test_pq_hand_solution_and_residual():
    v = voltage.two_bus_voltage_pu(3.0, -0.5, 1.8)
    assert v == pytest.approx(1.0724073167951598, rel=1e-12)
    assert voltage.two_bus_residual(v, 3.0, -0.5, 1.8) == pytest.approx(0.0, abs=1e-12)
    # Fixed power factor gives the same voltage through the bisection solver.
    q = voltage.reactive_power_gvar(5.0, 411.0, power_factor=0.98)
    v_fixed = voltage.two_bus_voltage_pu(5.0, q, 1.8)
    assert voltage.solve_voltage_pu(5.0, 1.8, power_factor=0.98) == pytest.approx(
        v_fixed, abs=1e-10
    )


def test_no_solution_raises_clear_error():
    with pytest.raises(ValueError, match="no AC solution"):
        voltage.two_bus_voltage_pu(20.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="no finite solution"):
        voltage.two_bus_voltage_pu(5.0, 0.0, 25.0)
    with pytest.raises(ValueError, match="no high-voltage solution"):
        voltage.solve_voltage_pu(20.0, 0.0)


def test_matches_existing_ac_power_flow_on_two_bus_case():
    base_mva = 1000.0
    p_gw = 5.0
    b_pu = 1.8
    x_pu = 0.04
    e_pu = 1.02
    power_factor = 0.98
    q_gvar = -math.tan(math.acos(power_factor)) * p_gw
    target = voltage.two_bus_voltage_pu(p_gw, q_gvar, b_pu)
    bus_slack = network.Bus(1, 3, 0.0, 0.0, 0.0, 0.0, 1, e_pu, 0.0, 400.0, 1, 1.1, 0.9)
    bus_load = network.Bus(
        2,
        1,
        -p_gw * base_mva,
        -q_gvar * base_mva,
        0.0,
        b_pu * base_mva,
        1,
        1.0,
        0.0,
        400.0,
        1,
        1.1,
        0.9,
    )
    branch = network.Branch(0, 1, 2, 0.0, x_pu, 0.0, 999.0, 999.0, 999.0, 0.0, 0.0, 1, -360, 360)
    case = network.PowerCase("two_bus", base_mva, (bus_slack, bus_load), (), (branch,))
    ac = network.ac_power_flow(case)
    assert ac["converged"]
    assert ac["vm"][1] == pytest.approx(target, abs=1e-6)
    assert voltage.solve_voltage_pu(p_gw, b_pu, power_factor=power_factor) == pytest.approx(
        ac["vm"][1], abs=1e-6
    )


def test_expected_baseline_and_manual_results():
    baseline = voltage.simulate_voltage()
    assert round(baseline.initial_kv, 1) == 411.1
    assert round(baseline.max_kv, 1) == 447.4
    assert baseline.trip_times_s[:3] == pytest.approx((57.1, 76.1, 76.6))
    assert baseline.lost_gw == pytest.approx(5.01, abs=1e-9)
    assert all(trip is not None for trip in baseline.trip_times_s)

    one_at_zero = voltage.simulate_voltage(
        voltage.apply_measure(None, "manual_1_at_0s")
    )
    assert one_at_zero.lost_gw == pytest.approx(0.355, abs=1e-9)
    assert one_at_zero.first_trip_s == pytest.approx(57.1)

    four_at_15 = voltage.simulate_voltage(
        voltage.apply_measure(None, "manual_4_at_15s")
    )
    assert four_at_15.lost_gw == pytest.approx(0.355, abs=1e-9)
    four_at_20 = voltage.simulate_voltage(
        voltage.apply_measure(None, "manual_4_at_20s")
    )
    assert four_at_20.lost_gw == pytest.approx(5.01, abs=1e-9)


def test_more_shunt_susceptance_raises_voltage():
    for p_gw in (0.0, 3.0, 5.0):
        for control_share in (0.0, 0.5):
            values = [
                voltage.solve_voltage_pu(
                    p_gw, b_pu, control_share=control_share
                )
                for b_pu in (1.0, 1.4, 1.8, 2.2, 2.6)
            ]
            assert all(
                later > earlier for earlier, later in zip(values, values[1:])
            )


def test_trip_dwell_and_automatic_reactor_timers():
    fast_trip = voltage.simulate_voltage(
        voltage.VoltageConfig(thresholds_kv=(410.0,) * 8)
    )
    assert fast_trip.first_trip_s == pytest.approx(0.4)
    assert fast_trip.lost_gw >= 0.355

    baseline = voltage.simulate_voltage(
        voltage.VoltageConfig(thresholds_kv=(500.0,) * 8)
    )
    timed = voltage.simulate_voltage(
        voltage.VoltageConfig(
            thresholds_kv=(500.0,) * 8,
            auto_reactors=1,
            auto_threshold_kv=410.0,
        )
    )
    assert timed.first_trip_s is None
    assert baseline.reactors_connected == 0
    assert timed.reactors_connected == 1
    # Voltage starts at 411.1 kV >= 410 kV; five seconds of 0.1 s steps
    # complete at the end of step 49 and the reactor affects step 50 (t=5.0).
    index = timed.times_s.index(5.0)
    assert timed.voltages_kv[index] < baseline.voltages_kv[index] - 1.0
    assert timed.voltages_kv[index - 1] == pytest.approx(baseline.voltages_kv[index - 1])

    manual = voltage.simulate_voltage(
        voltage.VoltageConfig(
            thresholds_kv=(500.0,) * 8,
            manual_command_times_s=(0.0,),
        )
    )
    start = manual.times_s.index(60.0)
    assert manual.voltages_kv[start] < baseline.voltages_kv[start] - 1.0
    assert manual.voltages_kv[start - 1] == pytest.approx(
        baseline.voltages_kv[start - 1]
    )


def test_determinism():
    assert voltage.simulate_voltage() == voltage.simulate_voltage()
    assert voltage.run_measures() == voltage.run_measures()
    assert voltage.robustness_configs(5, 2025) == voltage.robustness_configs(5, 2025)


def test_results_file_matches_fresh_measures():
    results = json.loads((ROOT / "results" / "voltage_results.json").read_text(encoding="utf-8"))
    assert results["measures"] == voltage.run_measures()
