"""Tests for the one-machine frequency model and 2019 event helpers."""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest

from gridops import data, frequency, gb2019


def test_demand_damping_scaling():
    assert frequency.demand_damping_mw_per_hz(29000.0) == pytest.approx(700.0)
    assert frequency.demand_damping_mw_per_hz(28000.0) == pytest.approx(700.0 * 28.0 / 29.0)


def test_analytic_exponential_matches_integrator():
    times = np.linspace(0.0, 40.0, 801)
    exact = frequency.analytic_no_response(
        times,
        inertia_gva_s=210.0,
        demand_mw=29000.0,
        loss_mw=737.0,
    )
    zero = frequency.ResponseParams(0.0, 0.0, 10.0, 1.0)
    for dt in (0.1, 0.05):
        trace = frequency.simulate_frequency(
            40.0,
            inertia_gva_s=210.0,
            demand_mw=29000.0,
            losses=(frequency.LossEvent(0.0, 737.0),),
            response=zero,
            lfdd_mw=0.0,
            dt_s=dt,
        )
        model = np.interp(times, trace.times, trace.frequency_hz)
        assert np.max(np.abs(model - exact)) < 1e-4
    assert abs(zero.tau_dynamic_s - 10.0) == 0.0


def test_zero_damping_linear_slope():
    times = np.linspace(0.0, 20.0, 401)
    exact = frequency.analytic_no_response(
        times,
        inertia_gva_s=100.0,
        demand_mw=0.0,
        loss_mw=500.0,
    )
    assert exact[0] == pytest.approx(50.0)
    assert exact[-1] == pytest.approx(50.0 - 50.0 * 500.0 / (2.0 * 100000.0) * 20.0)
    zero = frequency.ResponseParams(0.0, 0.0, 10.0, 1.0)
    trace = frequency.simulate_frequency(
        20.0,
        inertia_gva_s=100.0,
        demand_mw=0.0,
        losses=(frequency.LossEvent(0.0, 500.0),),
        response=zero,
        lfdd_mw=0.0,
        dt_s=0.05,
    )
    assert np.max(np.abs(np.interp(times, trace.times, trace.frequency_hz) - exact)) < 1e-8


def test_step_halving_and_events():
    response = frequency.ResponseParams(
        543.0,
        227.0,
        2.0,
        1.0,
        static_blocks=(
            frequency.StaticBlock(231.0, 49.6, 1.0, "fast static"),
            frequency.StaticBlock(285.0, 49.7, 30.0, "secondary static"),
        ),
    )
    losses = (frequency.LossEvent(0.0, 1481.0), frequency.LossEvent(58.0, 210.0))
    coarse = frequency.simulate_frequency(
        85.0,
        inertia_gva_s=210.0,
        demand_mw=29000.0,
        losses=losses,
        response=response,
        lfdd_mw=931.0,
        dt_s=0.1,
    )
    fine = frequency.simulate_frequency(
        85.0,
        inertia_gva_s=210.0,
        demand_mw=29000.0,
        losses=losses,
        response=response,
        lfdd_mw=931.0,
        dt_s=0.05,
    )
    grid = np.arange(0.0, 86.0, 1.0)
    diff = np.abs(
        np.interp(grid, coarse.times, coarse.frequency_hz)
        - np.interp(grid, fine.times, fine.frequency_hz)
    )
    assert np.max(diff) < 3e-3
    assert fine.frequency_hz.min() < 50.0
    assert np.all(fine.static_mw >= 0.0)
    assert np.all(fine.static_mw <= 516.0 + 1e-9)
    assert fine.static_block_mw.shape[0] == 2
    assert np.all(fine.lfdd_mw == 0.0) or np.all(np.isin(fine.lfdd_mw, [0.0, 931.0]))


def test_multiple_static_blocks_latch_independently():
    response = frequency.ResponseParams(
        0.0,
        0.0,
        2.0,
        1.0,
        static_blocks=(
            frequency.StaticBlock(100.0, 49.6, 1.0, "fast"),
            frequency.StaticBlock(200.0, 49.7, 30.0, "slow"),
        ),
    )
    trace = frequency.simulate_frequency(
        60.0,
        inertia_gva_s=40.0,
        demand_mw=10000.0,
        losses=(frequency.LossEvent(0.0, 1000.0),),
        response=response,
        dt_s=0.05,
    )
    assert trace.static_trigger_times_s[1] is not None
    assert trace.static_trigger_times_s[0] is not None
    # The 49.7 Hz block triggers before the 49.6 Hz block.
    assert trace.static_trigger_times_s[1] < trace.static_trigger_times_s[0]
    block_fast = trace.static_block_mw[0]
    block_slow = trace.static_block_mw[1]
    assert block_fast.max() == pytest.approx(100.0)
    assert block_slow.max() == pytest.approx(200.0)
    # Latching: once positive, a block never returns to zero.
    for line in (block_fast, block_slow):
        first_positive = int(np.argmax(line > 0))
        assert np.all(line[first_positive:] > 0)


def test_frequency_trigger_is_latched():
    response = frequency.ResponseParams(0.0, 0.0, 10.0, 1.0)
    trigger = frequency.FrequencyTrigger(49.0, -200.0, "protection")
    with_trigger = frequency.simulate_frequency(
        100.0,
        inertia_gva_s=100.0,
        demand_mw=20000.0,
        losses=(frequency.LossEvent(0.0, 700.0),),
        response=response,
        triggers=(trigger,),
        lfdd_mw=350.0,
        dt_s=0.05,
    )
    without = frequency.simulate_frequency(
        100.0,
        inertia_gva_s=100.0,
        demand_mw=20000.0,
        losses=(frequency.LossEvent(0.0, 700.0),),
        response=response,
        lfdd_mw=350.0,
        dt_s=0.05,
    )
    assert with_trigger.trigger_times_s[0] is not None
    assert with_trigger.frequency_hz.min() < without.frequency_hz.min()


def test_static_trigger_and_lfdd_latch():
    response = frequency.ResponseParams(
        0.0,
        0.0,
        2.0,
        1.0,
        static_blocks=(frequency.StaticBlock(100.0, 49.7, 30.0),),
    )
    trace = frequency.simulate_frequency(
        80.0,
        inertia_gva_s=50.0,
        demand_mw=10000.0,
        losses=(frequency.LossEvent(0.0, 400.0),),
        response=response,
        lfdd_mw=50.0,
        dt_s=0.05,
    )
    assert trace.static_trigger_time_s is not None
    assert trace.lfdd_trigger_time_s is not None
    assert trace.lfdd_trigger_time_s >= trace.static_trigger_time_s - 5.0
    after_trigger = trace.times >= trace.lfdd_trigger_time_s + 1e-9
    assert np.all(trace.lfdd_mw[after_trigger] == 50.0)


def test_summarize_metrics_and_first_nadir():
    times = np.arange(0.0, 86.0)
    freq = np.full_like(times, 50.0, dtype=float)
    freq[1:11] = np.linspace(49.999, 49.2, 10)
    freq[11:] = np.linspace(49.25, 49.6, len(times) - 11)
    metrics = frequency.summarize_event(times, freq)
    assert metrics["first_nadir_time_s"] == pytest.approx(10.0)
    assert metrics["minimum_hz"] == pytest.approx(49.2)
    assert metrics["time_to_48_8_s"] is None
    freq2 = freq.copy()
    freq2[10] = 48.7
    metrics2 = frequency.summarize_event(times, freq2)
    assert metrics2["time_to_48_8_s"] is not None


def test_gb2019_inputs_and_accounts():
    conditions = data.load_system_conditions()
    services = data.load_gb_response_services()
    events = data.load_gb_events()
    july = gb2019.july1_scenario(services, conditions)
    assert july["holding_mw"] == pytest.approx(1087.0)
    comp = july["response"]
    assert comp["dynamic_mw"] + comp["enhanced_mw"] + comp["static_mw"] > 0
    assert len(comp["static_blocks"]) == 2
    held = gb2019.response_components(services, conditions, "2019-08-09", "as_held")
    assert held["dynamic_mw"] == pytest.approx(564.0)
    assert held["enhanced_mw"] == pytest.approx(227.0)
    assert held["fast_static_mw"] == pytest.approx(231.0)
    assert held["slow_static_mw"] == pytest.approx(285.0)
    delivered = gb2019.response_components(services, conditions, "2019-08-09", "as_delivered")
    assert delivered["dynamic_mw"] == pytest.approx(497.0)
    assert delivered["enhanced_mw"] == pytest.approx(165.0)
    assert delivered["fast_static_mw"] == pytest.approx(230.0)
    assert delivered["slow_static_mw"] == pytest.approx(198.0)
    aug = gb2019.aug9_conditions(conditions, services=services, mode="as_delivered")
    assert aug["dynamic_mw"] == pytest.approx(497.0)
    accounts = gb2019.aug9_accounts(events, conditions)
    assert accounts["timeline"].initial_loss_mw == pytest.approx(1481.0)
    assert accounts["timeline"].lfdd_mw == pytest.approx(931.0)
    assert accounts["operator_inputs"].initial_loss_mw == pytest.approx(1561.0)
    assert accounts["operator_inputs"].lfdd_mw == pytest.approx(350.0)
    assert len(accounts["operator_inputs"].triggers) == 1
    assert accounts["operator_inputs"].triggers[0].trigger_hz == pytest.approx(49.0)
    assert accounts["operator_inputs"].triggers[0].change_mw == pytest.approx(-200.0)
    timeline_losses = sum(e.loss_mw for e in accounts["timeline"].losses)
    model_losses = sum(e.loss_mw for e in accounts["operator_inputs"].losses)
    assert timeline_losses == pytest.approx(1878.0)
    assert model_losses == pytest.approx(2058.0)
    assert model_losses + 200.0 == pytest.approx(2258.0)


def test_calibration_and_holdout_behaviour():
    conditions = data.load_system_conditions()
    services = data.load_gb_response_services()
    rec_july = data.load_gb_frequency("2019-07-01")
    rec_aug = data.load_gb_frequency("2019-08-09")
    origin7 = datetime(2019, 7, 1, 8, 27, 34, tzinfo=rec_july.timestamps[0].tzinfo)
    origin8 = datetime(2019, 8, 9, 16, 52, 33, tzinfo=rec_aug.timestamps[0].tzinfo)
    t7 = rec_july.seconds_relative_to(origin7)
    t8 = rec_aug.seconds_relative_to(origin8)
    mask7 = (t7 >= 0) & (t7 <= 85)
    mask8 = (t8 >= 0) & (t8 <= 85)
    f7 = rec_july.frequency_hz[mask7]
    f8 = rec_aug.frequency_hz[mask8]
    best, rows = gb2019.calibrate_lags(f7, services, conditions)
    assert len(rows) > 20
    assert best["tau_enhanced_s"] < best["tau_dynamic_s"]
    assert best["rmse_hz"] < 0.05
    assert best["tau_dynamic_s"] == pytest.approx(2.0)
    assert best["tau_enhanced_s"] == pytest.approx(0.5)
    july = gb2019.july1_scenario(services, conditions, f_initial_hz=float(f7[0]))
    july_response = gb2019.make_response(july["response"], 2.0, 0.5)
    trace, metrics = gb2019.run_validation(
        inertia_gva_s=july["inertia_gva_s"],
        demand_mw=july["demand_mw"],
        losses=(frequency.LossEvent(0.0, july["loss_mw"]),),
        response=july_response,
        lfdd_mw=0.0,
        lfdd_trigger_hz=48.8,
        f_initial_hz=july["f_initial_hz"],
        obs_times_s=t7[mask7],
        obs_frequency_hz=f7,
    )
    assert trace.frequency_hz.min() == pytest.approx(49.597, abs=0.01)
    assert metrics["mae_hz"] < 0.02
    cfg = gb2019.aug9_conditions(conditions, services=services, mode="as_delivered")
    accounts = gb2019.aug9_accounts(data.load_gb_events(), conditions)
    delivered = gb2019.make_response(
        gb2019.response_components(services, conditions, "2019-08-09", "as_delivered"),
        2.0,
        0.5,
    )
    timeline, timeline_metrics = gb2019.run_validation(
        inertia_gva_s=cfg["inertia_gva_s"],
        demand_mw=cfg["demand_mw"],
        losses=accounts["timeline"].losses,
        response=delivered,
        lfdd_mw=accounts["timeline"].lfdd_mw,
        lfdd_trigger_hz=cfg["lfdd_trigger_hz"],
        f_initial_hz=float(f8[0]),
        obs_times_s=t8[mask8],
        obs_frequency_hz=f8,
    )
    # Timeline as delivered stays above 48.8 Hz and above the measured trace.
    assert timeline.frequency_hz.min() > 48.8
    assert timeline_metrics["model"]["time_to_48_8_s"] is None
    assert timeline_metrics["mae_hz"] > 0.15
    operator, operator_metrics = gb2019.run_validation(
        inertia_gva_s=cfg["inertia_gva_s"],
        demand_mw=cfg["demand_mw"],
        losses=accounts["operator_inputs"].losses,
        response=delivered,
        lfdd_mw=accounts["operator_inputs"].lfdd_mw,
        lfdd_trigger_hz=cfg["lfdd_trigger_hz"],
        triggers=accounts["operator_inputs"].triggers,
        f_initial_hz=float(f8[0]),
        obs_times_s=t8[mask8],
        obs_frequency_hz=f8,
    )
    # Operator inputs as delivered is close and reaches 48.8 Hz.
    assert operator_metrics["model"]["time_to_48_8_s"] is not None
    assert operator_metrics["mae_hz"] < 0.07
    assert operator.lfdd_trigger_time_s is not None
    assert operator.trigger_times_s[0] is not None


def test_what_if_tools():
    conditions = data.load_system_conditions()
    services = data.load_gb_response_services()
    accounts = gb2019.aug9_accounts(data.load_gb_events(), conditions)
    delivered = gb2019.response_components(
        services, conditions, "2019-08-09", "as_delivered"
    )
    response = gb2019.make_response(delivered, 2.0, 0.5)
    rows = gb2019.inertia_sweep(
        accounts["operator_inputs"],
        conditions=conditions,
        response=response,
        inertia_values_gva_s=(100.0, 300.0),
        duration_s=85.0,
    )
    assert len(rows) == 4
    without = [r for r in rows if not r["with_second_loss"]]
    assert without[1]["minimum_hz"] > without[0]["minimum_hz"]
    result = gb2019.extra_fast_response_to_hold_48_8(
        accounts["operator_inputs"],
        conditions=conditions,
        response=response,
        duration_s=85.0,
        upper_mw=1000.0,
    )
    assert result["converged"]
    assert result["extra_fast_response_mw"] > 0.0
    assert result["final_minimum_hz"] >= 48.8
    rocof = gb2019.rocof_conditional_experiment(
        accounts["operator_inputs"],
        conditions=conditions,
        response=response,
        inertia_values_gva_s=(100.0, 300.0),
        duration_s=60.0,
    )
    assert rocof["rows"][0]["rocof_block_trips"] is True
    assert rocof["rows"][1]["rocof_block_trips"] is False
    assert rocof["trip_threshold_inertia_gva_s"] is not None
