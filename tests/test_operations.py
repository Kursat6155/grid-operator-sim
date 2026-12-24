"""Tests for the discrete-event, operator and crew modules."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from gridops import crews, data, des, network, operators

ROOT = Path(__file__).resolve().parents[1]


def _case_and_fleet():
    case = network.parse_matpower(data.load_matpower_text())
    fleet = operators.build_unit_fleet(case, data.load_rts_units())
    return case, fleet


def test_event_queue_hand_example_order():
    example = des.event_queue_hand_example()
    assert example["events_pushed"] == 5
    order = [(e["time_h"], e["priority"], e["kind"]) for e in example["order"]]
    assert order == [
        (0.25, 1, "unit_failure"),
        (0.25, 2, "branch_repair"),
        (0.5, 0, "crew_available"),
        (1.0, 0, "alarm"),
        (1.0, 1, "load_step"),
    ]


def test_crew_hand_example_queue_rules():
    example = crews.crew_hand_example()
    fcfs = example["results"]["fcfs"]["assignments"]
    relief = example["results"]["largest_relief"]["assignments"]
    assert [row["branch"] for row in fcfs] == ["A", "B", "C"]
    assert [row["branch"] for row in relief] == ["A", "C", "B"]
    assert fcfs[1]["completion_h"] == pytest.approx(4.0)
    assert relief[1]["completion_h"] == pytest.approx(5.0)
    assert example["results"]["fcfs"]["stats"]["max_queue"] == 2


def test_lodf_matches_full_recomputation_for_every_outage():
    case, fleet = _case_and_fleet()
    model = operators.OperatorModel(case, fleet)
    validation = model.validate_lodf()
    assert validation["n_outages"] == 38
    assert validation["n_compared"] == 37
    assert validation["n_islanding"] == 1
    assert validation["max_abs_error_mw"] < 1e-8
    radial = [row for row in validation["rows"] if row["islands"]]
    assert radial[0]["outage_position"] == 10


def test_dispatch_policies_and_cache():
    case, fleet = _case_and_fleet()
    model = operators.OperatorModel(case, fleet)
    mask = (1 << len(fleet)) - 1
    active = tuple(range(len(case.branches)))
    o0 = model.dispatch("O0", load_mw=2850.0, available_mask=mask, active_branches=active)
    o1 = model.dispatch("O1", load_mw=2850.0, available_mask=mask, active_branches=active)
    o2_first = model.dispatch("O2", load_mw=2850.0, available_mask=mask, active_branches=active)
    o2_second = model.dispatch("O2", load_mw=2850.0, available_mask=mask, active_branches=active)
    assert o0["total_shed_mw"] == pytest.approx(0.0, abs=1e-6)
    assert o1["total_shed_mw"] == pytest.approx(0.0, abs=1e-6)
    assert o2_first["total_shed_mw"] == pytest.approx(0.0, abs=1e-6)
    assert o1["linear_generation_cost"] == pytest.approx(o0["linear_generation_cost"], rel=1e-6)
    assert o2_first["linear_generation_cost"] >= o1["linear_generation_cost"] - 1e-6
    assert o2_second["pg_by_unit"] is not o2_first["pg_by_unit"]
    for flow, pos in zip(o1["flows_by_branch"], range(len(case.branches))):
        assert abs(flow) <= case.branches[pos].rate_a + 1e-4
    # Lower load: preventive dispatch is more expensive than plain corrective limits.
    o1_low = model.dispatch("O1", load_mw=1800.0, available_mask=mask, active_branches=active)
    o2_low = model.dispatch("O2", load_mw=1800.0, available_mask=mask, active_branches=active)
    assert o2_low["linear_generation_cost"] >= o1_low["linear_generation_cost"] - 1e-4


def test_corrective_ramp_limit_and_infeasible_behaviour():
    case, fleet = _case_and_fleet()
    model = operators.OperatorModel(case, fleet)
    mask = (1 << len(fleet)) - 1
    active = tuple(range(len(case.branches)))
    base = model.dispatch("O1", load_mw=2400.0, available_mask=mask, active_branches=active)
    corrective = model.dispatch(
        "O1",
        load_mw=2400.0,
        available_mask=mask,
        active_branches=active,
        previous_pg=base["pg_by_unit"],
        corrective=True,
        available_time_h=0.25,
    )
    assert corrective["linear_generation_cost"] >= base["linear_generation_cost"] - 1e-3


def test_adequacy_check_and_storm_smoke():
    case, fleet = _case_and_fleet()
    branch_rows = data.load_branch_outage_data()
    load_curve = data.load_rts_load_curve()
    check = des.simulate_grid(
        case, fleet, branch_rows, load_curve, des.goodness_of_check_config(seed=1)
    )
    assert check["eens_mwh"] >= 0.0
    assert check["n_overload_trips"] == 0
    assert check["config"]["line_limits"] is False
    storm = des.simulate_grid(
        case,
        fleet,
        branch_rows,
        load_curve,
        des.DesConfig(
            operator="O0",
            seed=1,
            horizon_h=24.0,
            load_offset_hour=des.STORM_WEEK_OFFSET_H,
            branch_rate_multiplier=50.0,
        ),
    )
    assert storm["events_processed"] > 20
    assert storm["eens_mwh"] >= 0.0



def _small_shed_case():
    """Two-bus parallel-line hand case from operators.redispatch_hand_example."""
    from gridops import network

    def bus(bus_id, bus_type, pd=0.0):
        return network.Bus(
            id=bus_id,
            type=bus_type,
            pd=pd,
            qd=0.0,
            gs=0.0,
            bs=0.0,
            area=1,
            vm=1.0,
            va_deg=0.0,
            base_kv=138.0,
            zone=1,
            vmax=1.05,
            vmin=0.95,
        )

    def gen(bus_id, pmax, c1):
        return network.Generator(
            bus=bus_id,
            pg=0.0,
            qg=0.0,
            qmax=100.0,
            qmin=-100.0,
            vg=1.0,
            mbase=100.0,
            status=1,
            pmax=pmax,
            pmin=0.0,
            cost_c2=0.0,
            cost_c1=c1,
            cost_c0=0.0,
        )

    def branch(index, fbus, tbus):
        return network.Branch(
            index=index,
            fbus=fbus,
            tbus=tbus,
            r=0.0,
            x=0.1,
            b=0.0,
            rate_a=47.0,
            rate_b=49.2,
            rate_c=60.0,
            ratio=0.0,
            angle=0.0,
            status=1,
            angmin=-30.0,
            angmax=30.0,
        )

    case = network.PowerCase(
        name="redispatch_hand_example",
        base_mva=100.0,
        buses=(bus(1, 3), bus(2, 1, pd=50.0)),
        generators=(gen(1, 100.0, 10.0), gen(2, 40.0, 100.0)),
        branches=(branch(0, 1, 2), branch(1, 1, 2)),
    )
    fleet = [
        operators.FleetUnit(
            index=i,
            capacity_mw=g.pmax,
            bus=g.bus,
            gen_position=i,
            cost_c1=g.cost_c1,
            cost_c0=0.0,
            mttf_h=1000.0,
            mttr_h=100.0,
        )
        for i, g in enumerate(case.generators)
    ]
    return case, fleet


def test_redispatch_hand_example_two_steps_and_load_recovery():
    example = operators.redispatch_hand_example()
    assert example["base"]["pg_mw"] == pytest.approx([50.0, 0.0])
    assert example["base"]["line_flows_mw"] == pytest.approx([25.0, 25.0])
    assert example["after_outage_of_line_1"]["flow_mw"] == pytest.approx(50.0)
    assert example["after_outage_of_line_1"]["timer_s"] == pytest.approx(60.0)
    corrective = example["corrective_step"]
    assert corrective["relaxed_to_rate_b"] is True
    assert corrective["pg_mw"] == pytest.approx([49.2, 2.0 / 3.0], abs=1e-6)
    assert corrective["flow_mw"] == pytest.approx(49.2, abs=1e-6)
    assert corrective["flow_mw"] <= 49.2 + 1e-6
    assert corrective["still_above_rate_a"] is True
    assert corrective["shed_mw"] == pytest.approx(2.0 / 15.0, abs=1e-5)
    redispatch = example["redispatch_step"]
    assert redispatch["reached_target"] is True
    assert redispatch["pg_mw"] == pytest.approx([47.0, 3.0], abs=1e-6)
    assert redispatch["flow_mw"] == pytest.approx(47.0, abs=1e-6)
    assert redispatch["shed_mw"] == pytest.approx(0.0, abs=1e-6)
    # Direct model check of the same two steps.
    case, fleet = _small_shed_case()
    model = operators.OperatorModel(case, fleet, ramp_fraction_per_hour=1.0)
    mask = 3
    base = model.dispatch("O1", load_mw=50.0, available_mask=mask, active_branches=(0, 1))
    corrected = model.dispatch(
        "O1",
        load_mw=50.0,
        available_mask=mask,
        active_branches=(1,),
        previous_pg=base["pg_by_unit"],
        corrective=True,
        available_time_h=60.0 / 3600.0,
        relaxed_branches=(1,),
    )
    stepped = model.redispatch_step(
        "O1",
        load_mw=50.0,
        available_mask=mask,
        active_branches=(1,),
        previous_pg=corrected["pg_by_unit"],
        elapsed_h=300.0 / 3600.0,
    )
    assert corrected["total_shed_mw"] > 0.0
    assert stepped["total_shed_mw"] == pytest.approx(0.0, abs=1e-6)
    assert stepped["reached_target"] is True


def test_overload_trip_reenergises_without_crew_and_old_case_uses_crew():
    case, fleet = _case_and_fleet()
    branch_rows = data.load_branch_outage_data()
    load_curve = data.load_rts_load_curve()
    quick = des.simulate_grid(
        case,
        fleet,
        branch_rows,
        load_curve,
        des.DesConfig(
            operator="O0",
            seed=1,
            horizon_h=168.0,
            load_offset_hour=des.STORM_WEEK_OFFSET_H,
            branch_rate_multiplier=50.0,
            overload_reenergise_h=1.0,
        ),
    )
    assert quick["n_overload_trips"] > 0
    assert quick["n_overload_reenergised"] > 0
    assert quick["n_overload_to_crew"] == 0
    old = des.simulate_grid(
        case,
        fleet,
        branch_rows,
        load_curve,
        des.DesConfig(
            operator="O0",
            seed=1,
            horizon_h=168.0,
            load_offset_hour=des.STORM_WEEK_OFFSET_H,
            branch_rate_multiplier=50.0,
            overload_reenergise_h=None,
        ),
    )
    assert old["n_overload_trips"] > 0
    assert old["n_overload_to_crew"] > 0
    assert old["n_overload_reenergised"] == 0


def test_corrective_redispatch_events_are_scheduled():
    case, fleet = _case_and_fleet()
    branch_rows = data.load_branch_outage_data()
    load_curve = data.load_rts_load_curve()
    result = des.simulate_grid(
        case,
        fleet,
        branch_rows,
        load_curve,
        des.DesConfig(
            operator="O1",
            seed=1,
            horizon_h=168.0,
            load_offset_hour=des.STORM_WEEK_OFFSET_H,
            branch_rate_multiplier=50.0,
        ),
    )
    assert result["n_redispatch_events"] > 0
    assert result["n_redispatch_reached"] > 0
    assert result["config"]["redispatch_interval_h"] == pytest.approx(5.0 / 60.0)


def test_soft_n1_keeps_base_shedding_equal_to_o1_for_one_to_four_outages():
    assert operators.N1_SLACK_PENALTY_USD_PER_MWH == pytest.approx(1000.0)
    assert operators.N1_SLACK_PENALTY_USD_PER_MWH < operators.VOLL_USD_PER_MWH
    case, fleet = _case_and_fleet()
    model = operators.OperatorModel(case, fleet)
    mask = (1 << len(fleet)) - 1
    all_positions = list(range(len(case.branches)))
    rng = np.random.default_rng(7)
    saw_slack = False
    for k in (1, 2, 3, 4):
        for _ in range(2):
            out = sorted(int(x) for x in rng.choice(all_positions, size=k, replace=False))
            active = tuple(p for p in all_positions if p not in out)
            o1 = model.dispatch(
                "O1", load_mw=2850.0, available_mask=mask, active_branches=active
            )
            o2 = model.dispatch(
                "O2", load_mw=2850.0, available_mask=mask, active_branches=active
            )
            assert abs(o1["total_shed_mw"] - o2["total_shed_mw"]) <= 0.1
            assert o2["n1_slack_mw"] >= 0.0
            if o2["n1_slack_mw"] > 1.0:
                saw_slack = True
    # At least one of the four-outage cases uses a positive soft N-1 slack.
    assert saw_slack

def test_committed_des_results_and_adequacy_check():
    results = json.loads((ROOT / "results" / "des_results.json").read_text(encoding="utf-8"))
    check = results["adequacy_check"]
    assert check["years"] == 300
    assert check["ci_contains_exact"] is True
    assert check["des"]["eens_mwh_per_year"]["ci_low"] <= check["exact"]["eens_mwh_per_year"]
    assert check["exact"]["eens_mwh_per_year"] <= check["des"]["eens_mwh_per_year"]["ci_high"]
    assert check["des"]["eens_mwh_per_year"]["ci_method"] == "bootstrap percentile"
    assert results["lodf_validation"]["n_compared"] == 37
    assert results["lodf_validation"]["max_abs_error_mw"] < 1e-8
    counts = results["model"]["actual_seed_counts"]
    assert counts["ordinary_years"]["O1"] >= 40
    assert counts["ordinary_years"]["O2"] >= 40
    for multiplier in ("20", "50", "100"):
        assert counts["storm_weeks"][multiplier]["O1"] >= 100
        assert counts["storm_weeks"][multiplier]["O2"] >= 100
    ordinary = results["ordinary"]["by_operator"]
    assert ordinary["O0"]["eens_mwh"]["mean"] > ordinary["O1"]["eens_mwh"]["mean"]
    assert (
        ordinary["O2"]["generation_cost_usd"]["mean"]
        > ordinary["O1"]["generation_cost_usd"]["mean"]
    )
    assert ordinary["O2"]["n1_unmet_hours"]["mean"] < ordinary["O1"]["n1_unmet_hours"]["mean"]
    assert ordinary["O1"]["eens_mwh"]["ci_method"] == "bootstrap percentile"
    assert "50" in results["storm"]
    for multiplier in ("20", "50", "100"):
        block = results["storm"][multiplier]["by_operator"]
        assert block["O1"]["eens_mwh"]["mean"] > block["O2"]["eens_mwh"]["mean"]
        assert block["O2"]["n1_unmet_hours"]["mean"] < block["O1"]["n1_unmet_hours"]["mean"]
    assert len(results["crew_sensitivity"]["storm_50"]) == 6
    assert len(results["ramp_sensitivity"]["storm_50"]) == 6
    decomposition = results["ordinary_eens_decomposition"]["operator_results"]
    for op in ("O1", "O2"):
        block = decomposition[op]
        assert (
            block["generation_shortage_mwh_per_year"]["mean"]
            > block["network_related_mwh_per_year"]["mean"]
        )
        assert (
            block["generation_shortage_mwh_per_year"]["mean"]
            < block["total_eens_mwh_per_year"]["mean"]
        )
    labels = [row["label"] for row in results["overload_reenergise_sensitivity"]]
    assert labels == ["0.25 h", "1 h", "4 h", "full repair"]
    values = {
        row["label"]: row["eens_mwh"]["mean"]
        for row in results["overload_reenergise_sensitivity"]
    }
    assert values["0.25 h"] < values["1 h"] < values["4 h"] < values["full repair"]
    money = results["money"]
    assert money["ordinary"]["n1_extra_cost_usd_per_year"]["mean"] > 0.0
    implied = money["ordinary"]["implied_cost_per_avoided_mwh"]
    assert implied["point_usd_per_avoided_mwh"] > implied["value_of_lost_load_usd_per_mwh"]
    assert implied["ci_low_usd_per_mwh"] > implied["value_of_lost_load_usd_per_mwh"]
    for multiplier in ("20", "50", "100"):
        block = money["storm_break_even"][multiplier]
        assert block["break_even_storm_weeks_per_year"]["determinable"] is True
        assert block["break_even_storm_weeks_per_year"]["point"] > 0.0
    assert "redispatch_hand_example" in results
    assert (ROOT / "docs" / "04_operating_the_grid.md").exists()
    assert (ROOT / "docs" / "img" / "des_operator_tradeoff.png").exists()
    assert (ROOT / "docs" / "img" / "des_crews_ramp.png").exists()
