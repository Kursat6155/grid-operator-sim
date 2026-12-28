#!/usr/bin/env python3
"""Export data and test vectors for the browser game from the Python package.

Writes JSON files into web/data. Run from the repository root:
    python tools/export_game_vectors.py
    python tools/export_game_vectors.py --check

The --check form regenerates everything in memory and compares it with the
committed web/data files without writing. Structure must match exactly.
Numeric tolerances: frequency 1e-6 Hz, vector times 1e-9 s, network flows
1e-6 MW, angles 1e-8 rad, injections 1e-6 MW, cascade values 1e-6 MW and
1e-6 s, storm dispatch linear generation cost 0.01 USD and total shed
0.001 MW, and other numbers 1e-6 plus 1e-9 relative. Storm dispatch per-bus
arrays are not compared value by value because a solver may choose a
different equal-cost dispatch; the committed dispatch is still checked for
balance, and storm cascade vectors are recomputed from the committed
dispatch.

The script uses only the existing gridops package and scipy for one preventive
dispatch example. It never modifies data/raw or results/.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import linprog

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gridops import cascade, data, frequency, gb2019, network, operators, voltage  # noqa: E402
from gridops.constants import (  # noqa: E402
    LFDD_TRIGGER_HZ,
    NOMINAL_FREQUENCY_HZ,
    RTS_PEAK_LOAD_MW,
)

OUT = ROOT / "web" / "data"
EXPORT_FILES = (
    "network.json",
    "gb2019.json",
    "vectors_frequency.json",
    "vectors_network.json",
    "vectors_cascade.json",
    "vectors_storm_cascade.json",
    "vectors_voltage.json",
    "reference.json",
)
FREQUENCY_TOL_HZ = 1e-6
VECTOR_TIME_TOL_S = 1e-9
NETWORK_FLOW_TOL_MW = 1e-6
NETWORK_ANGLE_TOL_RAD = 1e-8
NETWORK_INJECTION_TOL_MW = 1e-6
CASCADE_TOL_MW = 1e-6
CASCADE_TIME_TOL_S = 1e-6
STORM_DISPATCH_COST_TOL_USD = 0.01
STORM_DISPATCH_SHED_TOL_MW = 0.001
VOLTAGE_TOL_KV = 1e-6
VOLTAGE_TRIP_TOL_S = 0.0
DEFAULT_NUM_TOL = 1e-6
DEFAULT_REL_TOL = 1e-9

SCHEMATIC_COORDS = {
    1: (0.2, 4.2),
    2: (1.2, 3.6),
    3: (1.7, 4.7),
    4: (1.2, 2.8),
    5: (0.2, 3.2),
    6: (0.1, 2.3),
    7: (0.0, 1.3),
    8: (1.0, 1.3),
    9: (2.2, 3.3),
    10: (1.4, 2.0),
    11: (3.2, 3.9),
    12: (4.2, 3.9),
    13: (5.4, 4.7),
    14: (4.0, 2.9),
    15: (2.7, 1.1),
    16: (3.4, 1.8),
    17: (4.0, 0.4),
    18: (5.0, 0.5),
    19: (6.2, 1.8),
    20: (7.1, 2.6),
    21: (4.5, 1.1),
    22: (5.6, 1.4),
    23: (6.4, 3.9),
    24: (2.9, 5.2),
}


def write_json(name: str, payload: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"wrote web/data/{name} ({len(json.dumps(payload)):,} bytes)")


def case_to_dict(case: network.PowerCase, labels: dict[int, str]) -> dict:
    return {
        "name": case.name,
        "base_mva": case.base_mva,
        "version": case.version,
        "buses": [
            {
                "id": bus.id,
                "type": bus.type,
                "pd": bus.pd,
                "qd": bus.qd,
                "base_kv": bus.base_kv,
                "vm": bus.vm,
            }
            for bus in case.buses
        ],
        "generators": [
            {
                "bus": gen.bus,
                "pg": gen.pg,
                "pmax": gen.pmax,
                "pmin": gen.pmin,
                "status": gen.status,
                "cost_c1": gen.cost_c1,
                "cost_c0": gen.cost_c0,
            }
            for gen in case.generators
        ],
        "branches": [
            {
                "position": branch.index,
                "id": labels.get(branch.index, str(branch.index)),
                "fbus": branch.fbus,
                "tbus": branch.tbus,
                "r": branch.r,
                "x": branch.x,
                "b": branch.b,
                "rate_a": branch.rate_a,
                "rate_b": branch.rate_b,
                "rate_c": branch.rate_c,
                "ratio": branch.ratio,
                "angle": branch.angle,
                "status": branch.status,
            }
            for branch in case.branches
        ],
        "coords": {str(k): list(v) for k, v in SCHEMATIC_COORDS.items()},
    }


def solve_margin_dispatch(
    case: network.PowerCase, margin: float, load_scale: float = 1.0
) -> dict:
    """Minimum-cost dispatch with every line flow limited to margin x rate_a."""
    matrices = network.build_dc_matrices(case, list(range(len(case.branches))))
    bus_idx = case.bus_index()
    n_bus = len(case.buses)
    active_gens = [i for i, g in enumerate(case.generators) if g.status == 1]
    n_gen = len(active_gens)
    load_mw = np.array([bus.pd for bus in case.buses], dtype=float) * load_scale
    reference = next(i for i, bus in enumerate(case.buses) if bus.type == 3)
    non_ref = [i for i in range(n_bus) if i != reference]
    n_theta = n_bus - 1
    n_var = n_gen + n_bus + n_theta
    c_obj = np.zeros(n_var)
    bounds: list[tuple[float, float | None]] = []
    for pos in active_gens:
        gen = case.generators[pos]
        c_obj[len(bounds)] = gen.cost_c1
        bounds.append((gen.pmin, gen.pmax))
    for i in range(n_bus):
        c_obj[len(bounds)] = 10000.0
        bounds.append((0.0, float(load_mw[i])))
    for _ in range(n_theta):
        bounds.append((None, None))
    eq_rows = []
    eq_rhs = []
    row = np.zeros(n_var)
    row[:n_gen] = 1.0
    row[n_gen : n_gen + n_bus] = 1.0
    eq_rows.append(row)
    eq_rhs.append(float(load_mw.sum()))
    b_sub = matrices["b_bus"][np.ix_(non_ref, non_ref)]
    gen_bus = [bus_idx[case.generators[pos].bus] for pos in active_gens]
    for r_idx, bus_i in enumerate(non_ref):
        row = np.zeros(n_var)
        for j, gb in enumerate(gen_bus):
            if gb == bus_i:
                row[j] = 1.0
        row[n_gen + bus_i] = 1.0
        row[n_gen + n_bus :] = -b_sub[r_idx, :]
        eq_rows.append(row)
        eq_rhs.append(float(load_mw[bus_i]))
    a_eq = np.vstack(eq_rows)
    b_eq = np.array(eq_rhs)
    f_sub = matrices["f_matrix"][:, non_ref]
    ub_rows = []
    ub_rhs = []
    for branch_row in range(len(case.branches)):
        limit = case.branches[branch_row].rate_a * margin
        row = np.zeros(n_var)
        row[n_gen + n_bus :] = f_sub[branch_row, :]
        ub_rows.append(row)
        ub_rows.append(-row)
        ub_rhs.append(limit)
        ub_rhs.append(limit)
    result = linprog(
        c_obj,
        A_ub=np.vstack(ub_rows),
        b_ub=np.array(ub_rhs),
        A_eq=a_eq,
        b_eq=b_eq,
        bounds=bounds,
        method="highs",
    )
    if not result.success:
        raise RuntimeError(f"margin dispatch failed: {result.message}")
    x = result.x
    pg = x[:n_gen]
    shed = x[n_gen : n_gen + n_bus]
    theta = np.zeros(n_bus)
    theta[non_ref] = x[n_gen + n_bus :]
    flows = matrices["f_matrix"] @ theta
    gen_by_bus = {
        case.buses[i].id: float(
            sum(pg[k] for k, pos in enumerate(active_gens) if gen_bus[k] == i)
        )
        for i in range(n_bus)
    }
    load_by_bus = {
        case.buses[i].id: float(load_mw[i] - shed[i]) for i in range(n_bus)
    }
    linear_cost = float(
        sum(case.generators[pos].cost_c1 * pg[k] for k, pos in enumerate(active_gens))
    )
    return {
        "margin": margin,
        "load_scale": load_scale,
        "generation_by_bus_mw": gen_by_bus,
        "load_by_bus_mw": load_by_bus,
        "linear_generation_cost": linear_cost,
        "total_shed_mw": float(shed.sum()),
        "max_branch_loading_fraction": float(
            max(abs(flows[i]) / case.branches[i].rate_a for i in range(len(case.branches)))
        ),
    }


def export_network() -> dict:
    case = network.parse_matpower(data.load_matpower_text())
    labels = {idx: row["branch_id"] for idx, row in enumerate(data.load_branch_outage_data())}
    operation = cascade.base_operation(case, load_scale=1.0)
    base_dispatch = {
        "load_scale": 1.0,
        "total_load_mw": float(sum(operation["load_by_bus_mw"].values())),
        "generation_by_bus_mw": operation["generation_by_bus_mw"],
        "load_by_bus_mw": operation["load_by_bus_mw"],
        "branch_flows_mw": operation["dispatch"]["branch_flows_mw"],
        "linear_generation_cost": operation["dispatch"]["linear_generation_cost"],
    }
    secure_dispatch = solve_margin_dispatch(case, 0.5, load_scale=1.0)

    # Level 4: a dispatch where loss of line 10 (6-10, branch position 9)
    # overloads line 1 (1-2, branch position 0) by a moderate amount. A seeded
    # second failure on line 14 or 15 pushes line 1 past its 60 s emergency
    # rating; each control action is limited to 10 MW and output ramps at
    # 5 MW/s, so several timed redispatches are needed.
    level4_gen = {
        1: 144.0,
        7: 300.0,
        13: 433.0,
        15: 108.0,
        16: 155.0,
        18: 400.0,
        21: 400.0,
        22: 250.0,
        23: 660.0,
    }
    level4_load = {bus.id: float(operation["load_by_bus_mw"][bus.id]) for bus in case.buses}
    level4_outage = 9
    level4_second = [13, 14]
    case_bus_ids = [bus.id for bus in case.buses]
    l4_inj = [
        level4_gen.get(bus_id, 0.0) - level4_load.get(bus_id, 0.0)
        for bus_id in case_bus_ids
    ]
    all_branch_positions = list(range(len(case.branches)))

    def l4_flows(outages: list[int]) -> dict[int, float]:
        active = [
            pos
            for pos in all_branch_positions
            if pos not in outages and case.branches[pos].status == 1
        ]
        dc = network.dc_power_flow(case, l4_inj, active_branches=active)
        return {pos: float(flow) for pos, flow in zip(dc.active_branches, dc.flows_mw)}

    l4_first_flows = l4_flows([level4_outage])
    l4_second_meta = []
    for pos in level4_second:
        flows = l4_flows([level4_outage, pos])
        l4_second_meta.append(
            {
                "branch_pos": pos,
                "branch_id": labels[pos],
                "after_flow_branch0_mw": abs(flows[0]),
            }
        )

    # Week 51 load factors from the IEEE RTS load curve (hour 50*168 .. 51*168).
    load_curve = data.load_rts_load_curve(peak_mw=RTS_PEAK_LOAD_MW)
    week51 = load_curve[50 * 168 : 51 * 168]
    load_factors = [float(v / RTS_PEAK_LOAD_MW) for v in week51]

    branch_rows = data.load_branch_outage_data()
    repair_by_pos = {idx: float(row["permanent_duration_h"]) for idx, row in enumerate(branch_rows)}
    storm_failures = [
        {"time_h": 40.0, "branch_pos": 1},
        {"time_h": 40.0, "branch_pos": 21},
        {"time_h": 55.0, "branch_pos": 20},
        {"time_h": 80.0, "branch_pos": 20},
        {"time_h": 80.0, "branch_pos": 22},
        {"time_h": 120.0, "branch_pos": 21},
        {"time_h": 120.0, "branch_pos": 26},
        {"time_h": 150.0, "branch_pos": 22},
    ]
    for item in storm_failures:
        item["branch_id"] = labels[item["branch_pos"]]
        item["repair_h"] = repair_by_pos[item["branch_pos"]]

    results_network = json.loads((ROOT / "results" / "network_results.json").read_text())
    worst_rows = []
    with (ROOT / "results" / "cascade_worst_pairs.csv").open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["load_level"] == "annual_peak":
                worst_rows.append(
                    {
                        "rank": int(row["rank"]),
                        "branch_ids": row["outage_branch_ids"],
                        "positions": [int(v) for v in row["outage_positions"].split(";")],
                        "load_shed_mw": float(row["load_shed_mw"]),
                        "n_tripped_extra": int(row["n_tripped_extra"]),
                        "tripped_branch_ids": row["tripped_branch_ids"],
                        "n_islands": int(row["n_islands"]),
                        "cascade_time_s": float(row["cascade_time_s"]),
                    }
                )

    payload = {
        "case_meta": {
            "name": case.name,
            "buses": len(case.buses),
            "generators": len(case.generators),
            "branches": len(case.branches),
            "base_mva": case.base_mva,
            "total_load_mw": RTS_PEAK_LOAD_MW,
            "schematic_note": "Fixed schematic bus layout, not geographic.",
        },
        "case": case_to_dict(case, labels),
        "branch_labels": {str(k): v for k, v in labels.items()},
        "schematic_coords": {str(k): list(v) for k, v in SCHEMATIC_COORDS.items()},
        "cascade_config": {
            "above_continuous_s": cascade.DEFAULT_CASCADE_CONFIG.above_continuous_s,
            "above_long_time_s": cascade.DEFAULT_CASCADE_CONFIG.above_long_time_s,
            "above_short_time_s": cascade.DEFAULT_CASCADE_CONFIG.above_short_time_s,
            "balance_tol_mw": cascade.DEFAULT_CASCADE_CONFIG.balance_tol_mw,
            "overload_tol_mw": cascade.DEFAULT_CASCADE_CONFIG.overload_tol_mw,
            "max_cascade_steps": cascade.DEFAULT_CASCADE_CONFIG.max_cascade_steps,
        },
        "base_dispatch": base_dispatch,
        "cheap_dispatch": base_dispatch,
        "secure_dispatch": secure_dispatch,
        "validation": results_network.get("validation", {}),
        "worst_pairs_annual_peak": worst_rows,
        "level4": {
            "outage_branch": level4_outage,
            "outage_label": labels[level4_outage],
            "load_scale": 1.0,
            "ramp_mw_per_s": 5.0,
            "max_action_mw": 10.0,
            "balance_bus": 1,
            "generation_by_bus_mw": {str(k): v for k, v in level4_gen.items()},
            "load_by_bus_mw": {str(k): v for k, v in level4_load.items()},
            "initial_overload": {
                "branch_pos": 0,
                "branch_id": labels[0],
                "flow_mw": abs(l4_first_flows[0]),
                "rate_a": case.branches[0].rate_a,
                "rate_b": case.branches[0].rate_b,
                "timer_s": 900.0,
            },
            "second_failure": {
                "window_s": [10, 16],
                "candidates": l4_second_meta,
            },
        },
        "level5": {
            "horizon_h": 168.0,
            "load_factors_week51": load_factors,
            "crew_travel_h": 1.0,
            "repair_by_branch_pos": {str(k): v for k, v in repair_by_pos.items()},
            "reference_operators_storm_50x": None,  # filled in reference.json
        },
    }
    payload["level5"].update(export_storm_model(case, labels, repair_by_pos))
    return payload


def export_storm_model(case, labels: dict[int, str], repair_by_pos: dict[int, float]) -> dict:
    """OperatorModel dispatches for all candidate-line subsets.

    O1 is the Python OperatorModel cheapest dispatch within continuous
    ratings. O2 is the same preventive LP with its N-1 limit set to the
    continuous rating less a 1% margin, so one single non-islanding line
    failure cannot start an overload timer in the cascade model.
    """
    candidate_positions = [1, 20, 21, 22, 26, 27]
    load_levels = [0.50, 0.625, 0.75, 0.875, 1.0]
    fleet = operators.build_unit_fleet(case, data.load_rts_units())
    model_o1 = operators.OperatorModel(case, fleet)
    model_o2 = operators.OperatorModel(
        case, fleet, n1_slack_penalty_usd_per_mwh=100_000_000.0
    )
    rate_a = np.array([b.rate_a for b in case.branches], dtype=float)
    model_o2.rate_a = rate_a.copy()
    model_o2.rate_b = rate_a * 0.99
    models = {"O1": model_o1, "O2": model_o2}
    all_units = (1 << len(fleet)) - 1
    all_branches = tuple(i for i, b in enumerate(case.branches) if b.status == 1)
    table = {"O1": [], "O2": []}
    for policy in ("O1", "O2"):
        model = models[policy]
        for mask in range(1 << len(candidate_positions)):
            outages = {
                candidate_positions[k]
                for k in range(len(candidate_positions))
                if (mask >> k) & 1
            }
            active = tuple(pos for pos in all_branches if pos not in outages)
            for level_idx, factor in enumerate(load_levels):
                try:
                    dispatch = model.dispatch(
                        policy,
                        load_mw=RTS_PEAK_LOAD_MW * factor,
                        available_mask=all_units,
                        active_branches=active,
                    )
                    gen = [round(float(v), 3) for v in dispatch["gen_by_bus"]]
                    load = [
                        round(float(v), 3) for v in dispatch["served_load_by_bus"]
                    ]
                    diff = round(sum(load) - sum(gen), 3)
                    if abs(diff) > 1e-12 and max(gen) > 0.0:
                        idx = max(range(len(gen)), key=lambda i: gen[i])
                        gen[idx] = round(gen[idx] + diff, 3)
                    entry = {
                        "mask": mask,
                        "load_idx": level_idx,
                        "gen_by_bus_mw": gen,
                        "load_by_bus_mw": load,
                        "linear_generation_cost": round(
                            float(dispatch["linear_generation_cost"]), 2
                        ),
                        "total_shed_mw": round(float(dispatch["total_shed_mw"]), 3),
                    }
                except Exception as exc:  # pragma: no cover - defensive
                    print(f"storm dispatch fallback mask={mask} level={level_idx} {policy}: {exc}")
                    entry = {
                        "mask": mask,
                        "load_idx": level_idx,
                        "gen_by_bus_mw": [0.0] * len(case.buses),
                        "load_by_bus_mw": [0.0] * len(case.buses),
                        "linear_generation_cost": 0.0,
                        "total_shed_mw": round(
                            float(sum(bus.pd for bus in case.buses)) * factor, 3
                        ),
                        "infeasible": True,
                    }
                table[policy].append(entry)
    candidates = [
        {
            "position": pos,
            "branch_id": labels[pos],
            "from_bus": case.branches[pos].fbus,
            "to_bus": case.branches[pos].tbus,
            "repair_h": float(repair_by_pos[pos]),
        }
        for pos in candidate_positions
    ]
    return {
        "candidate_branches": candidates,
        "load_level_factors": load_levels,
        "dispatch_bus_ids": [bus.id for bus in case.buses],
        "dispatch": table,
        "second_crew_cost_usd": 200000.0,
        "vom_usd_per_mwh": 10000.0,
        "failure_hours_template": [41.0, 60.0, 62.0],
        "failure_jitter_h": 0.25,
        "repair_scale_range": [1.4, 2.2],
    }

def observed_window(date: str, origin_s: float, max_s: float = 85.0) -> dict:
    record = data.load_gb_frequency(date)
    # Convert stamps to seconds after the event origin without constructing datetime arithmetic.
    origin_seconds = origin_s
    times = []
    for stamp in record.timestamps:
        day_seconds = stamp.hour * 3600 + stamp.minute * 60 + stamp.second
        times.append(day_seconds - origin_seconds)
    mask = [(t >= 0.0) and (t <= max_s + 1e-9) for t in times]
    return {
        "times": [float(t) for t, keep in zip(times, mask) if keep],
        "frequency_hz": [
            float(v) for v, keep in zip(record.frequency_hz, mask) if keep
        ],
    }


def export_gb2019() -> dict:
    events = data.load_gb_events()
    services = data.load_gb_response_services()
    conditions = data.load_system_conditions()
    accounts = gb2019.aug9_accounts(events, conditions)
    july = gb2019.july1_scenario(services, conditions)
    response_as_delivered = gb2019.response_components(
        services, conditions, "2019-08-09", "as_delivered"
    )
    response_as_held = gb2019.response_components(
        services, conditions, "2019-08-09", "as_held"
    )
    results_freq = json.loads((ROOT / "results" / "frequency_results.json").read_text())

    classified = []
    for row in events:
        published_time = row["timeline_time_s"]
        published_change = row["timeline_change_mw"]
        model_change = row["model_change_mw"]
        basis = row["timeline_basis"]
        if "inference" in basis.lower() or published_time is None:
            inferred = True
        else:
            inferred = False
        classified.append(
            {
                "event": row["event"],
                "timeline_time_s": published_time,
                "timeline_change_mw": published_change,
                "timeline_basis": basis,
                "model_time_s": row["model_time_s"],
                "model_change_mw": model_change,
                "inferred_from_trace": inferred,
            }
        )

    def account_dict(account):
        return {
            "name": account.name,
            "losses": [
                {"time_s": e.time_s, "loss_mw": e.loss_mw} for e in account.losses
            ],
            "triggers": [
                {
                    "trigger_hz": t.trigger_hz,
                    "change_mw": t.change_mw,
                    "name": t.name,
                }
                for t in account.triggers
            ],
            "lfdd_mw": account.lfdd_mw,
            "initial_loss_mw": account.initial_loss_mw,
            "notes": account.notes,
        }

    def response_dict(comp):
        return {
            "dynamic_mw": comp["dynamic_mw"],
            "enhanced_mw": comp["enhanced_mw"],
            "static_mw": comp["static_mw"],
            "fast_static_mw": comp["fast_static_mw"],
            "slow_static_mw": comp["slow_static_mw"],
            "static_blocks": [
                {
                    "mw": block.mw,
                    "trigger_hz": block.trigger_hz,
                    "delivery_s": block.delivery_s,
                    "name": block.name,
                }
                for block in comp["static_blocks"]
            ],
            "holding_mw": comp["holding_mw"],
            "split_basis": comp["split_basis"],
        }

    payload = {
        "origin": {
            "2019-07-01": "08:27:34 BST",
            "2019-08-09": "16:52:33 BST",
        },
        "observed": {
            "2019-07-01": observed_window("2019-07-01", gb2019.JULY_ORIGIN_S),
            "2019-08-09": observed_window("2019-08-09", gb2019.AUGUST_ORIGIN_S, 180.0),
        },
        "conditions": conditions,
        "events": classified,
        "response_services": services,
        "accounts": {
            "timeline": account_dict(accounts["timeline"]),
            "operator_inputs": account_dict(accounts["operator_inputs"]),
        },
        "response": {
            "as_delivered": response_dict(response_as_delivered),
            "as_held": response_dict(response_as_held),
        },
        "calibration": results_freq.get("calibration", {}),
        "what_if": results_freq.get("what_if", {}),
        "observed_metrics": results_freq.get("observed", {}),
        "july_scenario": {
            "inertia_gva_s": july["inertia_gva_s"],
            "demand_mw": july["demand_mw"],
            "loss_mw": july["loss_mw"],
            "f_initial_hz": 50.0,
            "response_as_held": response_dict(july["response"]),
            "lfdd_mw": 0.0,
        },
        "constants": {
            "f0_hz": NOMINAL_FREQUENCY_HZ,
            "demand_effect_mw_at_49_5_hz": 350.0,
            "reference_demand_mw": 29000.0,
            "lfdd_trigger_hz": LFDD_TRIGGER_HZ,
            "response_full_deviation_hz": 0.5,
        },
        "credits": {
            "data": "Supported by National Energy SO Open Data",
            "report": "National Grid ESO technical report on the events of 9 August 2019",
        },
    }
    return payload


def export_frequency_vectors(gb: dict) -> dict:
    aug = gb["accounts"]["operator_inputs"]
    timeline = gb["accounts"]["timeline"]
    delivered = gb["response"]["as_delivered"]
    held = gb["response"]["as_held"]
    july = gb["july_scenario"]

    def response_from(comp: dict, extra_fast_mw: float = 0.0, tau_dyn=2.0, tau_enh=0.5):
        return {
            "dynamic_mw": comp["dynamic_mw"],
            "enhanced_mw": comp["enhanced_mw"] + extra_fast_mw,
            "tau_dynamic_s": tau_dyn,
            "tau_enhanced_s": tau_enh,
            "static_blocks": comp["static_blocks"],
            "full_deviation_hz": 0.5,
            "delivery_scale": 1.0,
        }

    cases = [
        {
            "name": "july1_held",
            "duration_s": 85.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": july["inertia_gva_s"],
            "demand_mw": july["demand_mw"],
            "losses": [{"time_s": 0.0, "loss_mw": july["loss_mw"]}],
            "response": response_from(july["response_as_held"]),
            "lfdd_mw": 0.0,
            "f_initial_hz": 50.0,
        },
        {
            "name": "aug9_timeline_delivered",
            "duration_s": 85.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 210.0,
            "demand_mw": 29000.0,
            "losses": timeline["losses"],
            "response": response_from(delivered),
            "lfdd_mw": timeline["lfdd_mw"],
            "lfdd_trigger_hz": 48.8,
            "f_initial_hz": 50.0,
        },
        {
            "name": "aug9_operator_delivered",
            "duration_s": 120.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 210.0,
            "demand_mw": 29000.0,
            "losses": aug["losses"],
            "triggers": aug["triggers"],
            "response": response_from(delivered),
            "lfdd_mw": aug["lfdd_mw"],
            "lfdd_trigger_hz": 48.8,
            "f_initial_hz": 50.0,
        },
        {
            "name": "static_trigger_case",
            "duration_s": 40.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 150.0,
            "demand_mw": 29000.0,
            "losses": [{"time_s": 0.0, "loss_mw": 600.0}],
            "response": {
                "dynamic_mw": 150.0,
                "enhanced_mw": 0.0,
                "tau_dynamic_s": 4.0,
                "tau_enhanced_s": 1.0,
                "static_blocks": [
                    {
                        "mw": 200.0,
                        "trigger_hz": 49.9,
                        "delivery_s": 5.0,
                        "name": "test static",
                    }
                ],
                "full_deviation_hz": 0.5,
                "delivery_scale": 1.0,
            },
            "lfdd_mw": 0.0,
            "f_initial_hz": 50.0,
        },
        {
            "name": "lfdd_disconnection_case",
            "duration_s": 60.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 100.0,
            "demand_mw": 29000.0,
            "losses": [{"time_s": 0.0, "loss_mw": 900.0}],
            "response": {
                "dynamic_mw": 100.0,
                "enhanced_mw": 0.0,
                "tau_dynamic_s": 3.0,
                "tau_enhanced_s": 1.0,
                "static_blocks": [],
                "full_deviation_hz": 0.5,
                "delivery_scale": 1.0,
            },
            "lfdd_mw": 500.0,
            "lfdd_trigger_hz": 48.8,
            "f_initial_hz": 50.0,
        },
        {
            "name": "multiple_blocks_triggers",
            "duration_s": 90.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 120.0,
            "demand_mw": 25000.0,
            "losses": [
                {"time_s": 0.0, "loss_mw": 700.0},
                {"time_s": 10.0, "loss_mw": 200.0},
            ],
            "triggers": [
                {"trigger_hz": 49.4, "change_mw": -150.0, "name": "protection"},
                {"trigger_hz": 49.0, "change_mw": 200.0, "name": "demand block"},
            ],
            "response": {
                "dynamic_mw": 200.0,
                "enhanced_mw": 100.0,
                "tau_dynamic_s": 3.0,
                "tau_enhanced_s": 0.8,
                "static_blocks": [
                    {"mw": 150.0, "trigger_hz": 49.8, "delivery_s": 2.0, "name": "fast"},
                    {"mw": 100.0, "trigger_hz": 49.5, "delivery_s": 10.0, "name": "slow"},
                ],
                "full_deviation_hz": 0.5,
                "delivery_scale": 1.0,
            },
            "lfdd_mw": 300.0,
            "lfdd_trigger_hz": 48.8,
            "f_initial_hz": 50.0,
        },
        {
            "name": "no_response_analytic",
            "duration_s": 60.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 210.0,
            "demand_mw": 29000.0,
            "losses": [{"time_s": 0.0, "loss_mw": 500.0}],
            "response": {
                "dynamic_mw": 0.0,
                "enhanced_mw": 0.0,
                "tau_dynamic_s": 2.0,
                "tau_enhanced_s": 0.5,
                "static_blocks": [],
                "full_deviation_hz": 0.5,
                "delivery_scale": 1.0,
            },
            "lfdd_mw": 0.0,
            "f_initial_hz": 50.0,
        },
        {
            "name": "aug9_extra_fast_response",
            "duration_s": 120.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 210.0,
            "demand_mw": 29000.0,
            "losses": aug["losses"],
            "triggers": aug["triggers"],
            "response": response_from(delivered, extra_fast_mw=100.0),
            "lfdd_mw": aug["lfdd_mw"],
            "lfdd_trigger_hz": 48.8,
            "f_initial_hz": 50.0,
        },
        {
            "name": "aug9_extra_inertia",
            "duration_s": 120.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 300.0,
            "demand_mw": 29000.0,
            "losses": aug["losses"],
            "triggers": aug["triggers"],
            "response": response_from(delivered),
            "lfdd_mw": aug["lfdd_mw"],
            "lfdd_trigger_hz": 48.8,
            "f_initial_hz": 50.0,
        },
        {
            "name": "off_nominal_initial",
            "duration_s": 50.0,
            "dt_s": 0.05,
            "store_interval_s": 1.0,
            "inertia_gva_s": 180.0,
            "demand_mw": 27000.0,
            "losses": [{"time_s": 0.0, "loss_mw": 400.0}],
            "response": response_from(held, tau_dyn=4.0, tau_enh=1.0),
            "lfdd_mw": 0.0,
            "f_initial_hz": 49.9,
        },
    ]

    vectors = []
    for case in cases:
        response_params = frequency.ResponseParams(
            dynamic_mw=case["response"]["dynamic_mw"],
            enhanced_mw=case["response"]["enhanced_mw"],
            tau_dynamic_s=case["response"]["tau_dynamic_s"],
            tau_enhanced_s=case["response"]["tau_enhanced_s"],
            static_blocks=tuple(
                frequency.StaticBlock(
                    mw=block["mw"],
                    trigger_hz=block["trigger_hz"],
                    delivery_s=block["delivery_s"],
                    name=block.get("name", ""),
                )
                for block in case["response"]["static_blocks"]
            ),
            full_deviation_hz=case["response"]["full_deviation_hz"],
            delivery_scale=case["response"]["delivery_scale"],
        )
        trace = frequency.simulate_frequency(
            case["duration_s"],
            inertia_gva_s=case["inertia_gva_s"],
            demand_mw=case["demand_mw"],
            losses=tuple(
                frequency.LossEvent(e["time_s"], e["loss_mw"]) for e in case["losses"]
            ),
            response=response_params,
            lfdd_mw=case["lfdd_mw"],
            lfdd_trigger_hz=case.get("lfdd_trigger_hz", LFDD_TRIGGER_HZ),
            triggers=tuple(
                frequency.FrequencyTrigger(
                    trigger_hz=t["trigger_hz"],
                    change_mw=t["change_mw"],
                    name=t.get("name", ""),
                )
                for t in case.get("triggers", [])
            ),
            f_initial_hz=case["f_initial_hz"],
            dt_s=case["dt_s"],
            store_interval_s=case["store_interval_s"],
        )
        vector = dict(case)
        vector["expected"] = {
            "times": [float(v) for v in trace.times],
            "frequency_hz": [float(v) for v in trace.frequency_hz],
            "static_trigger_time_s": trace.static_trigger_time_s,
            "static_trigger_times_s": list(trace.static_trigger_times_s),
            "lfdd_trigger_time_s": trace.lfdd_trigger_time_s,
            "trigger_times_s": list(trace.trigger_times_s),
        }
        vectors.append(vector)
    return {"cases": vectors}


def export_network_vectors(net_payload: dict) -> dict:
    case = network.parse_matpower(data.load_matpower_text())
    bus_ids = [bus.id for bus in case.buses]
    n_bus = len(bus_ids)
    base = net_payload["base_dispatch"]

    def get_bus(mapping: dict, bus_id: int) -> float:
        return float(mapping.get(str(bus_id), mapping.get(bus_id, 0.0)))

    base_inj = np.array(
        [
            get_bus(base["generation_by_bus_mw"], bus.id)
            - get_bus(base["load_by_bus_mw"], bus.id)
            for bus in case.buses
        ]
    )
    rng = np.random.default_rng(20261224)

    def balanced_for_active(active: list[int], scale: float = 200.0) -> np.ndarray:
        raw = rng.normal(scale=scale, size=n_bus)
        edges = [
            (case.bus_index()[case.branches[pos].fbus], case.bus_index()[case.branches[pos].tbus])
            for pos in active
        ]
        comps = network.connected_components(n_bus, edges)
        inj = raw.copy()
        for comp in comps:
            inj[comp[0]] -= float(inj[comp].sum())
        return inj

    selected: list[tuple[str, list[int] | None, np.ndarray]] = []
    selected.append(("intact_base", None, base_inj))
    selected.append(("intact_random", None, balanced_for_active(list(range(38)))))
    for pos in [0, 1, 2, 3, 4, 5, 6, 8, 9, 11, 12, 14, 15, 17, 18, 20, 21, 22, 24, 27, 30, 37]:
        active = [i for i in range(38) if i != pos]
        if pos == 9:
            selected.append((f"outage_{pos}_base", active, base_inj))
        else:
            selected.append((f"outage_{pos}_random", active, balanced_for_active(active)))
    # Island cases: radial branch 10 isolates bus 7; remove all three lines at bus 1.
    for name, active in [
        ("island_bus7_radial", [i for i in range(38) if i != 10]),
        ("island_bus1_three_lines", [i for i in range(38) if i not in (0, 1, 2)]),
        ("island_bus7_and_bus1", [i for i in range(38) if i not in (0, 1, 2, 10)]),
    ]:
        selected.append((name, active, balanced_for_active(active)))

    cases = []
    for name, active, inj in selected:
        try:
            dc = network.dc_power_flow(case, inj, active_branches=active)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"skip network vector {name}: {exc}")
            continue
        cases.append(
            {
                "name": name,
                "active_branches": dc.active_branches,
                "injections_mw": [float(v) for v in dc.injections_mw],
                "expected": {
                    "flows_mw": [float(v) for v in dc.flows_mw],
                    "angles_rad": [float(dc.angles_rad[bus.id]) for bus in case.buses],
                    "components": dc.components,
                },
            }
        )
    return {"bus_ids": bus_ids, "cases": cases}


def export_cascade_vectors(net_payload: dict) -> dict:
    case = network.parse_matpower(data.load_matpower_text())
    operation = cascade.base_operation(case, load_scale=1.0)
    labels = {idx: row["branch_id"] for idx, row in enumerate(data.load_branch_outage_data())}
    all_pairs = cascade.all_n2(case)
    # Read sorted results to pick a mix of worst and ordinary pairs.
    rows = []
    with (ROOT / "results" / "cascade_n2.csv").open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["load_level"] != "annual_peak":
                continue
            pair = []
            for from_to in row["outage_from_to"].split(";"):
                label = from_to.split(":")[0]
                pos = next(k for k, v in labels.items() if v == label)
                pair.append(pos)
            rows.append((tuple(sorted(pair)), float(row["load_shed_mw"])))
    rows.sort(key=lambda item: (-item[1], item[0]))
    chosen: list[tuple[int, int]] = []
    for pair, _ in rows[:25]:
        if pair not in chosen:
            chosen.append(pair)
    # Spread over the rest of the sorted list.
    stride = max(1, len(rows) // 40)
    for idx in range(0, len(rows), stride):
        pair = rows[idx][0]
        if pair not in chosen:
            chosen.append(pair)
        if len(chosen) >= 65:
            break
    # Fill with low-position pairs if still short.
    for pair in all_pairs:
        tup = (int(pair[0]), int(pair[1]))
        if tup not in chosen:
            chosen.append(tup)
        if len(chosen) >= 65:
            break
    chosen = chosen[:65]

    vectors = []
    for pair in chosen:
        result = cascade.simulate_cascade(
            case,
            generation_by_bus_mw=operation["generation_by_bus_mw"],
            load_by_bus_mw=operation["load_by_bus_mw"],
            outaged_branches=pair,
        )
        line_events = [
            {
                "time_s": float(e["time_s"]),
                "tripped_branches": [int(v) for v in e["tripped_branches"]],
            }
            for e in result["events"]
            if e["kind"] == "line_trip"
        ]
        vectors.append(
            {
                "outaged_branches": [int(pair[0]), int(pair[1])],
                "labels": [labels[pair[0]], labels[pair[1]]],
                "expected": {
                    "stable": bool(result["stable"]),
                    "load_shed_mw": float(result["load_shed_mw"]),
                    "generation_tripped_mw": float(result["generation_tripped_mw"]),
                    "tripped_branches": [int(v) for v in result["tripped_branches"]],
                    "cascade_time_s": float(result["cascade_time_s"]),
                    "n_islands": int(result["n_islands"]),
                    "served_load_mw": float(result["served_load_mw"]),
                    "line_events": line_events,
                },
            }
        )
    return {
        "generation_by_bus_mw": {
            str(k): v for k, v in operation["generation_by_bus_mw"].items()
        },
        "load_by_bus_mw": {str(k): v for k, v in operation["load_by_bus_mw"].items()},
        "cases": vectors,
    }


def export_storm_cascade_vectors(net_payload: dict) -> dict:
    """Failure cascades for level 5 checked against cascade.simulate_cascade."""
    case = network.parse_matpower(data.load_matpower_text())
    level = net_payload["level5"]
    bus_ids = level["dispatch_bus_ids"]
    candidates = [c["position"] for c in level["candidate_branches"]]
    dispatch_lookup = {
        policy: {(entry["mask"], entry["load_idx"]): entry for entry in entries}
        for policy, entries in level["dispatch"].items()
    }
    masks = [0, 1, 2, 4, 8, 16, 32, 3, 5, 10, 20, 40, 7, 14, 28, 63]
    cases = []
    for policy in ("O1", "O2"):
        for idx, mask in enumerate(masks):
            load_idx = (idx * 2 + (1 if policy == "O2" else 0)) % len(
                level["load_level_factors"]
            )
            outaged_base = [
                candidates[k]
                for k in range(len(candidates))
                if (mask >> k) & 1
            ]
            if len(outaged_base) >= len(candidates):
                continue
            failed = candidates[(idx + len(outaged_base)) % len(candidates)]
            while failed in outaged_base:
                failed = candidates[(candidates.index(failed) + 1) % len(candidates)]
            outaged = sorted(set(outaged_base + [failed]))
            entry = dispatch_lookup[policy][(mask, load_idx)]
            gen = {
                bus_ids[i]: float(entry["gen_by_bus_mw"][i])
                for i in range(len(bus_ids))
            }
            load = {
                bus_ids[i]: float(entry["load_by_bus_mw"][i])
                for i in range(len(bus_ids))
            }
            result = cascade.simulate_cascade(
                case,
                generation_by_bus_mw=gen,
                load_by_bus_mw=load,
                outaged_branches=outaged,
            )
            line_events = [
                {
                    "time_s": float(e["time_s"]),
                    "tripped_branches": [int(v) for v in e["tripped_branches"]],
                }
                for e in result["events"]
                if e["kind"] == "line_trip"
            ]
            cases.append(
                {
                    "name": f"{policy}_mask{mask}_load{load_idx}_fail{failed}",
                    "policy": policy,
                    "mask": mask,
                    "load_idx": load_idx,
                    "failed_branch_pos": failed,
                    "outaged_branches": outaged,
                    "expected": {
                        "stable": bool(result["stable"]),
                        "load_shed_mw": float(result["load_shed_mw"]),
                        "initial_load_mw": float(result["initial_load_mw"]),
                        "served_load_mw": float(result["served_load_mw"]),
                        "generation_tripped_mw": float(result["generation_tripped_mw"]),
                        "tripped_branches": [int(v) for v in result["tripped_branches"]],
                        "cascade_time_s": float(result["cascade_time_s"]),
                        "n_islands": int(result["n_islands"]),
                        "line_events": line_events,
                    },
                }
            )
    return {"cases": cases}


def export_reference() -> dict:
    freq = json.loads((ROOT / "results" / "frequency_results.json").read_text())
    cascade_results = json.loads((ROOT / "results" / "cascade_results.json").read_text())
    network_results = json.loads((ROOT / "results" / "network_results.json").read_text())
    des = json.loads((ROOT / "results" / "des_results.json").read_text())

    storm = {}
    for mult in ("20", "50", "100"):
        storm[mult] = {}
        for op, data_block in des["storm"][mult]["by_operator"].items():
            storm[mult][op] = {
                key: {
                    "mean": value["mean"],
                    "ci_low": value["ci_low"],
                    "ci_high": value["ci_high"],
                    "std": value["std"],
                    "n": value["n"],
                }
                for key, value in data_block.items()
            }
    ordinary = {}
    for op, data_block in des["ordinary"]["by_operator"].items():
        ordinary[op] = {
            key: {
                "mean": value["mean"],
                "ci_low": value["ci_low"],
                "ci_high": value["ci_high"],
            }
            for key, value in data_block.items()
        }

    payload = {
        "frequency_runs": freq.get("runs", []),
        "frequency_observed": freq.get("observed", {}),
        "frequency_what_if": {
            "inertia_sweep": freq.get("what_if", {}).get("inertia_sweep", []),
            "extra_fast_response": freq.get("what_if", {}).get("extra_fast_response", {}),
            "rocof_conditional_experiment": freq.get("what_if", {}).get(
                "rocof_conditional_experiment", {}
            ),
        },
        "frequency_verification": freq.get("verification", {}),
        "network_validation": network_results.get("validation", {}),
        "cascade_rule": cascade_results.get("rule", {}),
        "cascade_levels": cascade_results.get("levels", {}),
        "cascade_example": cascade_results.get("example_scenario", {}),
        "des_ordinary": ordinary,
        "des_storm": storm,
        "des_crew_sensitivity_storm_50": des.get("crew_sensitivity", {}).get("storm_50", []),
        "des_ramp_sensitivity_storm_50": des.get("ramp_sensitivity", {}).get("storm_50", []),
        "des_adequacy": des.get("adequacy_check", {}),
        "publication_note": (
            "All reference values are from results/*.json generated by the Python package."
        ),
    }
    return payload


def export_voltage_vectors() -> dict:
    """Export voltage measures sampled every 1 s for the level 6 browser model."""
    parameters = {
        "base_gva": voltage.BASE_POWER_GVA,
        "base_kv": voltage.BASE_KV,
        "e_pu": voltage.E_PU,
        "x_pu": voltage.X_PU,
        "power_factor": voltage.POWER_FACTOR,
        "voltage_control_gain": voltage.VOLTAGE_CONTROL_GAIN,
        "b0": voltage.B0,
        "b_rise": voltage.B_RISE,
        "ramp_gw": voltage.RAMP_GW,
        "ramp_time_s": voltage.RAMP_TIME_S,
        "reactor_step_b": voltage.REACTOR_STEP_B,
        "manual_delay_s": voltage.MANUAL_DELAY_S,
        "auto_threshold_kv": voltage.AUTO_THRESHOLD_KV,
        "auto_dwell_s": voltage.AUTO_DWELL_S,
        "trip_dwell_s": voltage.TRIP_DWELL_S,
        "dt_s": voltage.DT_S,
        "duration_s": voltage.DURATION_S,
        "review_threshold_kv": voltage.REVIEW_THRESHOLD_KV,
        "groups_gw": list(voltage.GROUPS_GW),
        "thresholds_kv": list(voltage.TRIP_THRESHOLDS_KV),
        "sample_interval_s": 1.0,
    }
    sample_steps = int(round(1.0 / voltage.DT_S))
    measures = []
    for name in voltage.MEASURE_OVERRIDES:
        config = voltage.apply_measure(None, name)
        trace = voltage.simulate_voltage(config)
        times_s = []
        values_kv = []
        for sample_time in range(int(round(voltage.DURATION_S)) + 1):
            index = sample_time * sample_steps
            times_s.append(float(sample_time))
            values_kv.append(float(trace.voltages_kv[index]))
        measures.append(
            {
                "name": name,
                "config": {
                    "control_share": float(config.control_share),
                    "protection_review": bool(config.protection_review),
                    "auto_reactors": int(config.auto_reactors),
                    "manual_command_times_s": [
                        float(value) for value in config.manual_command_times_s
                    ],
                },
                "times_s": times_s,
                "voltages_kv": values_kv,
                "trip_times_s": [
                    None if value is None else float(value)
                    for value in trace.trip_times_s
                ],
                "first_trip_s": (
                    None if trace.first_trip_s is None else float(trace.first_trip_s)
                ),
                "lost_mw": float(trace.lost_mw),
                "max_kv": float(trace.max_kv),
                "reactors_connected": int(trace.reactors_connected),
            }
        )
    return {"parameters": parameters, "measures": measures}


def build_payloads() -> dict:
    network_payload = export_network()
    gb = export_gb2019()
    return {
        "network.json": network_payload,
        "gb2019.json": gb,
        "vectors_frequency.json": export_frequency_vectors(gb),
        "vectors_network.json": export_network_vectors(network_payload),
        "vectors_cascade.json": export_cascade_vectors(network_payload),
        "vectors_storm_cascade.json": export_storm_cascade_vectors(network_payload),
        "vectors_voltage.json": export_voltage_vectors(),
        "reference.json": export_reference(),
    }


def assert_structure_equal(committed, regenerated, name: str, path: str = "$") -> None:
    """Require identical keys, array lengths, strings, booleans and nulls."""
    if isinstance(committed, dict):
        if not isinstance(regenerated, dict):
            raise AssertionError(f"{name}{path}: expected object")
        if list(committed.keys()) != list(regenerated.keys()):
            raise AssertionError(
                f"{name}{path}: keys differ: committed={list(committed.keys())} "
                f"regenerated={list(regenerated.keys())}"
            )
        for key in committed:
            assert_structure_equal(committed[key], regenerated[key], name, f"{path}.{key}")
        return
    if isinstance(committed, list):
        if not isinstance(regenerated, list):
            raise AssertionError(f"{name}{path}: expected list")
        if len(committed) != len(regenerated):
            raise AssertionError(
                f"{name}{path}: array length differs: committed={len(committed)} "
                f"regenerated={len(regenerated)}"
            )
        for index, (left, right) in enumerate(zip(committed, regenerated)):
            assert_structure_equal(left, right, name, f"{path}[{index}]")
        return
    if isinstance(committed, bool) or committed is None or isinstance(committed, str):
        if type(committed) is not type(regenerated) or committed != regenerated:
            raise AssertionError(
                f"{name}{path}: value differs: committed={committed!r} regenerated={regenerated!r}"
            )
        return
    if isinstance(committed, (int, float)):
        if isinstance(regenerated, bool) or not isinstance(regenerated, (int, float)):
            raise AssertionError(f"{name}{path}: expected number")
        return
    raise AssertionError(f"{name}{path}: unsupported value type {type(committed)}")


def numeric_tolerance(name: str, path: str):
    """Return (absolute_tolerance, skip_numeric_comparison)."""
    if name == "vectors_frequency.json":
        if ".frequency_hz" in path:
            return FREQUENCY_TOL_HZ, False
        if ".times" in path or "trigger_time" in path or "trigger_times" in path:
            return VECTOR_TIME_TOL_S, False
    if name == "vectors_network.json":
        if ".flows_mw" in path:
            return NETWORK_FLOW_TOL_MW, False
        if ".angles_rad" in path:
            return NETWORK_ANGLE_TOL_RAD, False
        if ".injections_mw" in path:
            return NETWORK_INJECTION_TOL_MW, False
    if name in ("vectors_cascade.json", "vectors_storm_cascade.json"):
        if "time_s" in path:
            return CASCADE_TIME_TOL_S, False
        return CASCADE_TOL_MW, False
    if name == "vectors_voltage.json":
        if ".voltages_kv" in path:
            return VOLTAGE_TOL_KV, False
        if path.endswith(".times_s") or ".times_s[" in path:
            return VECTOR_TIME_TOL_S, False
        if "trip" in path:
            return VOLTAGE_TRIP_TOL_S, False
    if name == "network.json":
        if ".level5.dispatch." in path:
            if path.endswith(".linear_generation_cost"):
                return STORM_DISPATCH_COST_TOL_USD, False
            if path.endswith(".total_shed_mw"):
                return STORM_DISPATCH_SHED_TOL_MW, False
            if ".gen_by_bus_mw" in path or ".load_by_bus_mw" in path:
                return 0.0, True
    return DEFAULT_NUM_TOL, False


def compare_values(committed, regenerated, name: str, path: str = "$") -> None:
    if isinstance(committed, dict):
        for key in committed:
            compare_values(committed[key], regenerated[key], name, f"{path}.{key}")
        return
    if isinstance(committed, list):
        for index, (left, right) in enumerate(zip(committed, regenerated)):
            compare_values(left, right, name, f"{path}[{index}]")
        return
    if isinstance(committed, bool) or committed is None or isinstance(committed, str):
        return
    if isinstance(committed, (int, float)) and not isinstance(committed, bool):
        if isinstance(committed, int) and isinstance(regenerated, int):
            if committed != regenerated:
                raise AssertionError(
                    f"{name}{path}: integer differs: "
                    f"committed={committed} regenerated={regenerated}"
                )
            return
        base_tol, skip = numeric_tolerance(name, path)
        if skip:
            return
        left = float(committed)
        right = float(regenerated)
        scale = max(abs(left), abs(right))
        allowed = 0.0 if base_tol == 0.0 else base_tol + DEFAULT_REL_TOL * scale
        if abs(left - right) > allowed:
            raise AssertionError(
                f"{name}{path}: value differs beyond {allowed:g}: "
                f"committed={left!r} regenerated={right!r}"
            )


def validate_dispatch_entries(level5: dict, label: str) -> None:
    for policy, entries in level5["dispatch"].items():
        for entry in entries:
            gen_sum = sum(entry["gen_by_bus_mw"])
            load_sum = sum(entry["load_by_bus_mw"])
            if abs(gen_sum - load_sum) > 0.05:
                raise AssertionError(
                    f"{label} dispatch {policy} mask={entry['mask']} load={entry['load_idx']} "
                    f"is unbalanced by {gen_sum - load_sum:.3f} MW"
                )


def check_exports() -> None:
    committed = {}
    for name in EXPORT_FILES:
        path = OUT / name
        if not path.exists():
            raise AssertionError(f"missing committed export: web/data/{name}")
        committed[name] = json.loads(path.read_text(encoding="utf-8"))

    network_payload = export_network()
    gb = export_gb2019()
    raw_regenerated = {
        "network.json": network_payload,
        "gb2019.json": gb,
        "vectors_frequency.json": export_frequency_vectors(gb),
        "vectors_network.json": export_network_vectors(network_payload),
        "vectors_cascade.json": export_cascade_vectors(network_payload),
        # Cascade expectations are recomputed from the COMMITTED dispatch so a
        # solver that picks a different equal-cost dispatch cannot cause noise.
        "vectors_storm_cascade.json": export_storm_cascade_vectors(
            {"level5": committed["network.json"]["level5"]}
        ),
        "vectors_voltage.json": export_voltage_vectors(),
        "reference.json": export_reference(),
    }
    regenerated = {
        name: json.loads(json.dumps(payload)) for name, payload in raw_regenerated.items()
    }

    for name in EXPORT_FILES:
        assert_structure_equal(committed[name], regenerated[name], name)
        compare_values(committed[name], regenerated[name], name)
    validate_dispatch_entries(committed["network.json"]["level5"], "committed")
    validate_dispatch_entries(regenerated["network.json"]["level5"], "regenerated")

    print(
        "export check passed: structure exact; "
        f"frequency {FREQUENCY_TOL_HZ:g} Hz and time {VECTOR_TIME_TOL_S:g} s; "
        f"network flow {NETWORK_FLOW_TOL_MW:g} MW, angle {NETWORK_ANGLE_TOL_RAD:g} rad; "
        f"cascade {CASCADE_TOL_MW:g} MW and {CASCADE_TIME_TOL_S:g} s; "
        f"storm dispatch cost {STORM_DISPATCH_COST_TOL_USD:g} USD and shed "
        f"{STORM_DISPATCH_SHED_TOL_MW:g} MW; storm cascades recomputed from committed dispatch; "
        f"voltage {VOLTAGE_TOL_KV:g} kV with exact trips"
    )


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--check"]:
        check_exports()
        return
    if args:
        raise SystemExit("usage: python tools/export_game_vectors.py [--check]")
    payloads = build_payloads()
    for name in EXPORT_FILES:
        write_json(name, payloads[name])
    print("done")


if __name__ == "__main__":
    main()
