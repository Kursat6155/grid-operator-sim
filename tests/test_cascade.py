"""Tests for the cascading outage model."""

from __future__ import annotations

import itertools

import pytest

from gridops import cascade, data, network


def test_overload_timer_tiers():
    kwargs = dict(rate_a=175.0, rate_b=193.0, rate_c=200.0, config=cascade.DEFAULT_CASCADE_CONFIG)
    assert cascade.overload_duration_s(174.9, **kwargs) is None
    assert cascade.overload_duration_s(175.0, **kwargs) is None
    assert cascade.overload_duration_s(180.0, **kwargs) == pytest.approx(900.0)
    assert cascade.overload_duration_s(193.0, **kwargs) == pytest.approx(900.0)
    assert cascade.overload_duration_s(196.0, **kwargs) == pytest.approx(60.0)
    assert cascade.overload_duration_s(200.0, **kwargs) == pytest.approx(60.0)
    assert cascade.overload_duration_s(201.0, **kwargs) == pytest.approx(1.0)


def test_n1_island_balance_and_conservation():
    case = network.parse_matpower(data.load_matpower_text())
    operation = cascade.base_operation(case, load_scale=1.0)
    # Outage position 10 is the radial 7-8 circuit; bus 7 has generation > load.
    result = cascade.simulate_cascade(
        case,
        generation_by_bus_mw=operation["generation_by_bus_mw"],
        load_by_bus_mw=operation["load_by_bus_mw"],
        outaged_branches=(10,),
    )
    assert result["stable"]
    assert result["n_islands"] == 2
    assert result["load_shed_mw"] == pytest.approx(68.0, abs=1e-6)
    assert result["generation_tripped_mw"] == pytest.approx(68.0, abs=1e-6)
    island_7 = next(island for island in result["islands"] if island["bus_ids"] == [7])
    assert island_7["generation_mw"] == pytest.approx(125.0, abs=1e-6)
    assert island_7["served_load_mw"] == pytest.approx(125.0, abs=1e-6)
    for island in result["islands"]:
        assert island["generation_mw"] == pytest.approx(island["served_load_mw"], abs=1e-5)
    assert result["conservation_max_mw"] < 1e-6


def test_all_n1_and_n2_conservation_and_worst_pair():
    case = network.parse_matpower(data.load_matpower_text())
    operation = cascade.base_operation(case, load_scale=1.0)
    n1 = cascade.run_contingencies(case, operation, cascade.all_n1(case))
    n2 = cascade.run_contingencies(case, operation, cascade.all_n2(case))
    assert len(n1) == 38
    assert len(n2) == 703
    assert all(row["stable"] for row in n1 + n2)
    assert max(row["conservation_max_mw"] for row in n1 + n2) < 1e-5
    worst = min(n2, key=lambda row: (-row["load_shed_mw"], row["outage"]))
    assert worst["outage"] == (6, 20)
    assert worst["load_shed_mw"] == pytest.approx(1023.0, abs=1e-5)
    assert worst["n_islands"] == 3
    assert "result" in worst
    for island in worst["result"]["islands"]:
        assert island["generation_mw"] == pytest.approx(island["served_load_mw"], abs=1e-4)


def test_stressed_level_has_more_load_shed():
    case = network.parse_matpower(data.load_matpower_text())
    peak = cascade.base_operation(case, load_scale=1.0)
    stressed = cascade.base_operation(case, load_scale=1.10)
    assert stressed["base_shed_mw"] == pytest.approx(0.0, abs=1e-6)
    pairs = [(6, 20), (6, 17), (17, 26)]
    peak_rows = cascade.run_contingencies(case, peak, pairs)
    stress_rows = cascade.run_contingencies(case, stressed, pairs)
    stress_worst = max(row["load_shed_mw"] for row in stress_rows)
    peak_worst = max(row["load_shed_mw"] for row in peak_rows)
    assert stress_worst > peak_worst
    assert stress_worst == pytest.approx(1255.8818, abs=1e-3)


def test_cascade_example_event_sequence():
    case = network.parse_matpower(data.load_matpower_text())
    operation = cascade.base_operation(case, load_scale=1.10)
    result = cascade.simulate_cascade(
        case,
        generation_by_bus_mw=operation["generation_by_bus_mw"],
        load_by_bus_mw=operation["load_by_bus_mw"],
        outaged_branches=(6, 17),
    )
    assert result["cascade_time_s"] == pytest.approx(1801.0)
    assert result["tripped_branches"] == [22, 14, 16, 20, 28, 10]
    assert result["load_shed_mw"] == pytest.approx(1255.8818, abs=1e-3)
    balance_events = [e for e in result["events"] if e["kind"] == "balance"]
    assert len(balance_events) >= 2
    assert all(e["time_s"] > 0 for e in result["events"] if e["kind"] == "line_trip")


def test_cascade_clock_never_runs_backwards_for_any_double_outage():
    case = network.parse_matpower(data.load_matpower_text())
    operation = cascade.base_operation(case, load_scale=1.0)
    for pair in itertools.combinations(range(len(case.branches)), 2):
        result = cascade.simulate_cascade(
            case,
            generation_by_bus_mw=operation["generation_by_bus_mw"],
            load_by_bus_mw=operation["load_by_bus_mw"],
            outaged_branches=pair,
        )
        times = [event["time_s"] for event in result["events"]]
        assert times == sorted(times), pair


def test_flow_on_a_rating_is_not_an_overload():
    ratings = {"rate_a": 175.0, "rate_b": 208.0, "rate_c": 220.0}
    assert cascade.overload_duration_s(175.0 + 4e-12, **ratings) is None
    assert cascade.overload_duration_s(175.1, **ratings) == 900.0
    assert cascade.overload_duration_s(208.0 + 1e-9, **ratings) == 900.0
    assert cascade.overload_duration_s(220.1, **ratings) == 1.0
