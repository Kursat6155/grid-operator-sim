"""Tests for the MATPOWER parser, DC/AC power flow and dispatch LP."""

from __future__ import annotations

import numpy as np
import pytest

from gridops import data, network


def _bus(bus_id, bus_type, pd=0.0, qd=0.0):
    return network.Bus(
        id=bus_id,
        type=bus_type,
        pd=pd,
        qd=qd,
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


def _gen(bus, pmax, pmin=0.0, c1=0.0, pg=0.0):
    return network.Generator(
        bus=bus,
        pg=pg,
        qg=0.0,
        qmax=100.0,
        qmin=-100.0,
        vg=1.0,
        mbase=100.0,
        status=1,
        pmax=pmax,
        pmin=pmin,
        cost_c2=0.0,
        cost_c1=c1,
        cost_c0=0.0,
    )


def _branch(index, fbus, tbus, x, rate_a=1000.0, rate_b=1000.0, rate_c=1000.0, r=0.0):
    return network.Branch(
        index=index,
        fbus=fbus,
        tbus=tbus,
        r=r,
        x=x,
        b=0.0,
        rate_a=rate_a,
        rate_b=rate_b,
        rate_c=rate_c,
        ratio=0.0,
        angle=0.0,
        status=1,
        angmin=-30.0,
        angmax=30.0,
    )


def three_bus_hand_case() -> network.PowerCase:
    buses = (
        _bus(1, 3),
        _bus(2, 1, pd=50.0),
        _bus(3, 1, pd=50.0),
    )
    generators = (_gen(1, 200.0, c1=10.0),)
    branches = (
        _branch(0, 1, 2, 0.1, rate_a=100.0, r=0.01),
        _branch(1, 1, 3, 0.2, rate_a=100.0, r=0.02),
        _branch(2, 2, 3, 0.4, rate_a=100.0, r=0.04),
    )
    return network.PowerCase(
        name="three_bus",
        base_mva=100.0,
        buses=buses,
        generators=generators,
        branches=branches,
    )


def test_parser_reads_rts_case(tmp_path):
    text = data.load_matpower_text()
    # Add a commented-out line to exercise comment stripping.
    text = text.replace("mpc.bus = [", "% comment\nmpc.bus = [", 1)
    case = network.parse_matpower(text)
    assert case.name == "pglib_opf_case24_ieee_rts"
    assert case.base_mva == 100.0
    assert len(case.buses) == 24
    assert len(case.generators) == 33
    assert len(case.branches) == 38
    assert case.buses[0].id == 1 and case.buses[0].pd == 108.0
    assert case.buses[-1].id == 24 and case.buses[-1].base_kv == 230.0
    assert case.generators[0].pmax == 20.0
    assert case.branches[0].rate_a == 175.0 and case.branches[0].rate_b == 193.0
    assert case.branches[0].rate_c == 200.0
    assert case.generators[0].cost_c1 == 130.0
    assert len(case.areas) == 4
    assert sum(bus.pd for bus in case.buses) == pytest.approx(2850.0)
    assert sum(gen.pmax for gen in case.generators) == pytest.approx(3405.0)


def test_dc_three_bus_hand_solution():
    case = three_bus_hand_case()
    result = network.dc_power_flow(case, {1: 100.0, 2: -50.0, 3: -50.0})
    flows = {pos: result.flows_mw[k] for k, pos in enumerate(result.active_branches)}
    # Hand solution: theta2 = -0.057142857, theta3 = -0.085714286 rad.
    assert result.angles_rad[2] == pytest.approx(-0.057142857142857, abs=1e-10)
    assert result.angles_rad[3] == pytest.approx(-0.085714285714286, abs=1e-10)
    assert flows[0] == pytest.approx(57.142857142857, abs=1e-8)
    assert flows[1] == pytest.approx(42.857142857143, abs=1e-8)
    assert flows[2] == pytest.approx(7.142857142857, abs=1e-8)
    # Bus power balance from the flows.
    assert flows[0] + flows[1] == pytest.approx(100.0)
    assert -flows[0] + flows[2] == pytest.approx(-50.0)
    assert -flows[1] - flows[2] == pytest.approx(-50.0)


def test_dc_island_solution_and_imbalance_check():
    case = three_bus_hand_case()
    result = network.dc_power_flow(
        case,
        {1: 50.0, 2: -50.0, 3: 0.0},
        active_branches=[0],
        balance_tol_mw=1e-6,
    )
    assert len(result.components) == 2
    flows = {pos: result.flows_mw[k] for k, pos in enumerate(result.active_branches)}
    assert flows[0] == pytest.approx(50.0)
    with pytest.raises(ValueError, match="unbalanced"):
        network.dc_power_flow(case, {1: 60.0, 2: -50.0, 3: 0.0}, active_branches=[0])


def test_ac_power_flow_rts_and_dc_comparison():
    case = network.parse_matpower(data.load_matpower_text())
    ac = network.ac_power_flow(case)
    assert ac["converged"]
    assert ac["iterations"] <= 10
    assert ac["max_mismatch_pu"] < 1e-8
    assert ac["total_loss_mw"] > 0.0
    assert np.allclose(ac["vm"], 1.0, atol=0.1)
    # Global active power balance: generation = load + losses.
    assert sum(ac["p_gen_mw"]) == pytest.approx(2850.0 + ac["total_loss_mw"], abs=1e-6)
    # Branch losses sum to the total loss.
    assert sum(row["p_loss_mw"] for row in ac["branch_flows"]) == pytest.approx(
        ac["total_loss_mw"], abs=1e-6
    )
    slack_idx = next(i for i, bus in enumerate(case.buses) if bus.type == 3)
    injections = {
        case.buses[i].id: ac["p_gen_mw"][i] - case.buses[i].pd for i in range(len(case.buses))
    }
    injections[case.buses[slack_idx].id] -= ac["total_loss_mw"]
    dc = network.dc_power_flow(case, injections)
    ac_by_branch = {row["branch_index"]: row["p_from_mw"] for row in ac["branch_flows"]}
    errors = np.array(
        [abs(dc.flows_mw[k] - ac_by_branch[pos]) for k, pos in enumerate(dc.active_branches)]
    )
    assert np.median(errors) < 3.0
    assert np.max(errors) < 15.0


def test_ac_power_flow_three_bus_hand_case():
    case = three_bus_hand_case()
    ac = network.ac_power_flow(case)
    assert ac["converged"]
    assert ac["max_mismatch_pu"] < 1e-9
    assert ac["total_loss_mw"] > 0.0
    assert sum(ac["p_gen_mw"]) == pytest.approx(100.0 + ac["total_loss_mw"], abs=1e-6)


def test_dispatch_lp_hand_case_redispatch_and_shedding():
    buses = (_bus(1, 3), _bus(2, 1, pd=80.0))
    generators = (_gen(1, 100.0, c1=10.0), _gen(2, 100.0, c1=100.0))
    branches = (_branch(0, 1, 2, 0.1, rate_a=30.0),)
    case = network.PowerCase(
        name="two_bus_lp", base_mva=100.0, buses=buses, generators=generators, branches=branches
    )
    result = network.dispatch_lp(case)
    assert result["success"]
    assert result["total_shed_mw"] == pytest.approx(0.0, abs=1e-7)
    pg = {row["bus"]: row["pg_mw"] for row in result["generators"]}
    assert pg[1] == pytest.approx(30.0, abs=1e-5)
    assert pg[2] == pytest.approx(50.0, abs=1e-5)
    assert result["linear_generation_cost"] == pytest.approx(5300.0, abs=1e-4)
    assert abs(result["branch_flows_mw"][0]) == pytest.approx(30.0, abs=1e-5)
    # Tighten the line and limit the expensive unit so 30 MW must be shed.
    buses2 = (_bus(1, 3), _bus(2, 1, pd=80.0))
    generators2 = (_gen(1, 100.0, c1=10.0), _gen(2, 40.0, c1=100.0))
    branches2 = (_branch(0, 1, 2, 0.1, rate_a=10.0),)
    case2 = network.PowerCase(
        name="two_bus_lp_shed",
        base_mva=100.0,
        buses=buses2,
        generators=generators2,
        branches=branches2,
    )
    shed_result = network.dispatch_lp(case2)
    assert shed_result["total_shed_mw"] == pytest.approx(30.0, abs=1e-4)
    assert shed_result["shed_by_bus"][2] == pytest.approx(30.0, abs=1e-4)


def test_rts_dispatch_at_peak_and_stressed():
    case = network.parse_matpower(data.load_matpower_text())
    for scale in (1.0, 1.10):
        result = network.dispatch_lp(case, load_scale=scale)
        assert result["total_shed_mw"] == pytest.approx(0.0, abs=1e-6)
        assert result["total_load_mw"] == pytest.approx(2850.0 * scale)
        assert sum(row["pg_mw"] for row in result["generators"]) == pytest.approx(
            2850.0 * scale
        )
        for flow, pos in zip(result["branch_flows_mw"], result["active_branches"]):
            assert abs(flow) <= case.branches[pos].rate_a + 1e-5
