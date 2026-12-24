"""Validate DC power flow against AC Newton, solve the dispatch LP and save results."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from gridops import data, network

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "results"


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    case = network.parse_matpower(data.load_matpower_text())
    ac = network.ac_power_flow(case)
    if not ac["converged"]:
        raise RuntimeError("AC power flow did not converge")
    bus_ids = ac["bus_ids"]
    slack_idx = next(i for i, bus in enumerate(case.buses) if bus.type == 3)
    injections = {
        bus_ids[i]: float(ac["p_gen_mw"][i] - case.buses[i].pd) for i in range(len(case.buses))
    }
    # The DC model has no losses; place the AC loss on the slack bus so that
    # both models see the same net injections.
    injections[bus_ids[slack_idx]] -= ac["total_loss_mw"]
    dc = network.dc_power_flow(case, injections)
    ac_by_branch = {row["branch_index"]: row for row in ac["branch_flows"]}
    rows: list[dict] = []
    for k, pos in enumerate(dc.active_branches):
        branch = case.branches[pos]
        ac_flow = ac_by_branch[pos]["p_from_mw"]
        dc_flow = float(dc.flows_mw[k])
        error = dc_flow - ac_flow
        rows.append(
            {
                "branch_position": pos,
                "from_bus": branch.fbus,
                "to_bus": branch.tbus,
                "rate_a_mw": branch.rate_a,
                "ac_p_from_mw": ac_flow,
                "dc_p_from_mw": dc_flow,
                "error_mw": error,
                "abs_error_mw": abs(error),
                "abs_error_pct_rating": 100.0 * abs(error) / branch.rate_a,
                "abs_error_pct_ac_flow": (
                    100.0 * abs(error) / abs(ac_flow) if abs(ac_flow) > 1e-6 else None
                ),
            }
        )
    with (RESULTS_DIR / "network_validation.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    worst_abs = max(rows, key=lambda r: r["abs_error_mw"])
    worst_rating = max(rows, key=lambda r: r["abs_error_pct_rating"])
    abs_errors = np.array([r["abs_error_mw"] for r in rows])
    pct_rating = np.array([r["abs_error_pct_rating"] for r in rows])
    validation = {
        "ac": {
            "converged": bool(ac["converged"]),
            "iterations": int(ac["iterations"]),
            "max_mismatch_pu": float(ac["max_mismatch_pu"]),
            "total_loss_mw": float(ac["total_loss_mw"]),
            "slack_bus": case.buses[slack_idx].id,
            "slack_p_mw": float(ac["p_gen_mw"][slack_idx]),
        },
        "dc_vs_ac": {
            "n_branches": len(rows),
            "median_abs_error_mw": float(np.median(abs_errors)),
            "mean_abs_error_mw": float(np.mean(abs_errors)),
            "max_abs_error_mw": float(worst_abs["abs_error_mw"]),
            "max_abs_error_branch": [worst_abs["from_bus"], worst_abs["to_bus"]],
            "median_abs_error_pct_rating": float(np.median(pct_rating)),
            "max_abs_error_pct_rating": float(worst_rating["abs_error_pct_rating"]),
            "max_abs_error_pct_rating_branch": [
                worst_rating["from_bus"],
                worst_rating["to_bus"],
            ],
            "loss_allocation": "AC total loss subtracted from the slack bus injection",
        },
    }
    dispatch_results = {}
    for label, scale in (("annual_peak", 1.0), ("stressed_110pct", 1.10)):
        dispatch = network.dispatch_lp(case, load_scale=scale, line_rating="rate_a")
        max_loading = max(
            abs(flow) / case.branches[pos].rate_a
            for flow, pos in zip(dispatch["branch_flows_mw"], dispatch["active_branches"])
        )
        dispatch_results[label] = {
            "load_scale": scale,
            "total_load_mw": dispatch["total_load_mw"],
            "total_shed_mw": dispatch["total_shed_mw"],
            "linear_generation_cost": dispatch["linear_generation_cost"],
            "max_branch_loading_pct": 100.0 * max_loading,
            "generation_by_bus_mw": dispatch["generation_by_bus_mw"],
            "branch_flows_mw": dispatch["branch_flows_mw"],
            "active_branches": dispatch["active_branches"],
            "line_rating": dispatch["line_rating"],
            "solver": dispatch["solver"],
        }
    base_dispatch = network.dispatch_lp(case, load_scale=1.0, line_rating="rate_a")
    results = {
        "case": {
            "name": case.name,
            "base_mva": case.base_mva,
            "buses": len(case.buses),
            "generators": len(case.generators),
            "branches": len(case.branches),
            "total_load_mw": float(sum(bus.pd for bus in case.buses)),
            "total_capacity_mw": float(sum(gen.pmax for gen in case.generators)),
            "ratings": "rate_a continuous, rate_b long-time emergency, rate_c short-time emergency",
        },
        "validation": validation,
        "dispatch": dispatch_results,
        "base_dispatch_summary": {
            "total_shed_mw": base_dispatch["total_shed_mw"],
            "linear_generation_cost": base_dispatch["linear_generation_cost"],
            "generation_by_bus_mw": base_dispatch["generation_by_bus_mw"],
        },
    }
    (RESULTS_DIR / "network_results.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
    print(
        f"AC: converged={ac['converged']} in {ac['iterations']} iterations; "
        f"loss={ac['total_loss_mw']:.2f} MW"
    )
    print(
        "DC vs AC: median abs error "
        f"{validation['dc_vs_ac']['median_abs_error_mw']:.2f} MW, "
        f"max {validation['dc_vs_ac']['max_abs_error_mw']:.2f} MW "
        f"({validation['dc_vs_ac']['max_abs_error_pct_rating']:.2f}% of rating)"
    )
    for label, row in dispatch_results.items():
        print(
            f"LP {label}: load={row['total_load_mw']:.0f} MW, "
            f"shed={row['total_shed_mw']:.2f} MW, "
            f"cost={row['linear_generation_cost']:.1f} $/h, "
            f"max loading={row['max_branch_loading_pct']:.1f}%"
        )


if __name__ == "__main__":
    main()
