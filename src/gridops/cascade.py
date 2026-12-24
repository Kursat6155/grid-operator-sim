"""Quasi-static cascading line-outage simulation on the DC network.

The cascade rule is a documented modelling choice: a branch above its
continuous rating ``rate_a`` starts an overload timer; it trips after the
long-time emergency time when below ``rate_b`` or the short-time emergency
time when between ``rate_b`` and ``rate_c``, and after an immediate time when
above ``rate_c``. Islands are balanced by shedding load or tripping generation
proportionally. No operator redispatch is performed.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import numpy as np

from .network import (
    PowerCase,
    build_dc_matrices,
    connected_components,
    dc_power_flow,
    dispatch_lp,
)


@dataclass(frozen=True)
class CascadeConfig:
    """Time limits for overloads above each of the three branch ratings."""

    above_continuous_s: float = 900.0
    above_long_time_s: float = 60.0
    above_short_time_s: float = 1.0
    balance_tol_mw: float = 1e-6
    # A flow this close to a rating (1 kW) counts as on the rating, not above it.
    overload_tol_mw: float = 1e-3
    max_cascade_steps: int = 200


DEFAULT_CASCADE_CONFIG = CascadeConfig()


def overload_duration_s(
    abs_flow_mw: float,
    *,
    rate_a: float,
    rate_b: float,
    rate_c: float,
    config: CascadeConfig = DEFAULT_CASCADE_CONFIG,
) -> float | None:
    """Return overload time to trip for a line flow, or None if not overloaded."""
    flow = abs_flow_mw - config.overload_tol_mw
    if flow > rate_c > 0.0:
        return config.above_short_time_s
    if flow > rate_b > 0.0:
        return config.above_long_time_s
    if flow > rate_a > 0.0:
        return config.above_continuous_s
    return None


def base_operation(
    case: PowerCase,
    *,
    load_scale: float = 1.0,
    line_rating: str = "rate_a",
    vom_usd_per_mwh: float = 10000.0,
) -> dict:
    """Find the base dispatch with the redispatch LP and return fixed inputs."""
    dispatch = dispatch_lp(
        case,
        load_scale=load_scale,
        line_rating=line_rating,
        vom_usd_per_mwh=vom_usd_per_mwh,
    )
    return {
        "load_scale": load_scale,
        "dispatch": dispatch,
        "generation_by_bus_mw": dict(dispatch["generation_by_bus_mw"]),
        "load_by_bus_mw": {bus.id: bus.pd * load_scale for bus in case.buses},
        "base_shed_mw": float(dispatch["total_shed_mw"]),
    }


def _ensure_balanced(
    components: list[list[int]],
    gen_bus_mw: np.ndarray,
    load_bus_mw: np.ndarray,
    tolerance: float,
) -> tuple[float, float, list[dict]]:
    """Balance each island proportionally; return (load shed, gen tripped, log)."""
    load_shed_total = 0.0
    gen_tripped_total = 0.0
    log: list[dict] = []
    for comp in components:
        total_gen = float(gen_bus_mw[comp].sum())
        total_load = float(load_bus_mw[comp].sum())
        if total_load <= 0.0 and total_gen <= 0.0:
            continue
        if total_load > total_gen + tolerance:
            shed = total_load - total_gen
            factor = total_gen / total_load if total_load > 0.0 else 0.0
            load_bus_mw[comp] *= factor
            load_shed_total += shed
            log.append(
                {
                    "kind": "load_shed",
                    "buses": comp,
                    "mw": shed,
                    "factor": factor,
                }
            )
        elif total_gen > total_load + tolerance:
            tripped = total_gen - total_load
            factor = total_load / total_gen if total_gen > 0.0 else 0.0
            gen_bus_mw[comp] *= factor
            gen_tripped_total += tripped
            log.append(
                {
                    "kind": "generation_tripped",
                    "buses": comp,
                    "mw": tripped,
                    "factor": factor,
                }
            )
        else:
            # Remove tiny round-off so that the DC solve sees an exact island balance.
            if abs(total_load - total_gen) > 0.0 and total_load > 0.0:
                factor = total_gen / total_load
                load_bus_mw[comp] *= factor
    return load_shed_total, gen_tripped_total, log


def simulate_cascade(
    case: PowerCase,
    *,
    generation_by_bus_mw: dict[int, float],
    load_by_bus_mw: dict[int, float],
    outaged_branches: tuple[int, ...] | list[int] = (),
    config: CascadeConfig = DEFAULT_CASCADE_CONFIG,
) -> dict:
    """Simulate one cascade starting from a fixed dispatch and branch outages."""
    bus_idx = case.bus_index()
    n_bus = len(case.buses)
    gen_bus = np.array(
        [float(generation_by_bus_mw.get(bus.id, 0.0)) for bus in case.buses], dtype=float
    )
    load_bus = np.array(
        [float(load_by_bus_mw.get(bus.id, 0.0)) for bus in case.buses], dtype=float
    )
    initial_load = float(load_bus.sum())
    active = [i for i, branch in enumerate(case.branches) if branch.status == 1]
    outages = sorted({int(i) for i in outaged_branches})
    for outage in outages:
        if outage not in active:
            raise ValueError(f"branch {outage} is not active in the base case")
        active.remove(outage)
    overload_start: dict[int, float] = {}
    events: list[dict] = []
    current_time = 0.0
    total_load_shed = 0.0
    total_gen_tripped = 0.0
    conservation_max = 0.0
    final_flows: dict[int, float] = {}
    final_components: list[list[int]] = []
    steps = 0
    stable = False
    max_balance_events = []
    while steps <= config.max_cascade_steps:
        steps += 1
        edges = [
            (bus_idx[case.branches[pos].fbus], bus_idx[case.branches[pos].tbus])
            for pos in active
        ]
        components = connected_components(n_bus, edges)
        shed_now, trip_now, balance_log = _ensure_balanced(
            components, gen_bus, load_bus, config.balance_tol_mw
        )
        if shed_now > 0.0 or trip_now > 0.0:
            total_load_shed += shed_now
            total_gen_tripped += trip_now
            max_balance_events.extend(balance_log)
            events.append(
                {
                    "kind": "balance",
                    "time_s": float(current_time),
                    "tripped_branches": [],
                    "cumulative_load_shed_mw": float(total_load_shed),
                    "cumulative_generation_tripped_mw": float(total_gen_tripped),
                    "islands": len(components),
                }
            )
        for comp in components:
            residual = float(gen_bus[comp].sum() - load_bus[comp].sum())
            conservation_max = max(conservation_max, abs(residual))
        injections = gen_bus - load_bus
        dc = dc_power_flow(
            case,
            injections,
            active_branches=active,
            balance_tol_mw=max(1e-4, 10.0 * config.balance_tol_mw),
        )
        # Bus-level injection conservation check: B theta equals injection.
        matrix = build_dc_matrices(case, active)
        theta = np.array([dc.angles_rad[bus.id] for bus in case.buses])
        reconstructed = matrix["b_bus"] @ theta
        conservation_max = max(
            conservation_max, float(np.max(np.abs(reconstructed - injections)))
        )
        final_flows = {
            pos: float(dc.flows_mw[k]) for k, pos in enumerate(dc.active_branches)
        }
        final_components = components
        deadlines: dict[int, float] = {}
        for pos in active:
            branch = case.branches[pos]
            flow = abs(final_flows[pos])
            duration = overload_duration_s(
                flow,
                rate_a=branch.rate_a,
                rate_b=branch.rate_b,
                rate_c=branch.rate_c,
                config=config,
            )
            if duration is None:
                overload_start.pop(pos, None)
                continue
            start = overload_start.setdefault(pos, current_time)
            deadlines[pos] = start + duration
        if not deadlines:
            stable = True
            break
        # A line whose loading jumps to a higher tier may already have used up the
        # shorter limit. It then trips now; the clock never runs backwards.
        next_time = max(current_time, min(deadlines.values()))
        tripping = sorted(
            pos for pos, deadline in deadlines.items() if deadline <= next_time + 1e-9
        )
        current_time = next_time
        for pos in tripping:
            active.remove(pos)
            overload_start.pop(pos, None)
        events.append(
            {
                "kind": "line_trip",
                "time_s": float(current_time),
                "tripped_branches": [int(p) for p in tripping],
                "tripped_branch_ids": [
                    {
                        "position": int(p),
                        "from_bus": case.branches[p].fbus,
                        "to_bus": case.branches[p].tbus,
                    }
                    for p in tripping
                ],
                "cumulative_load_shed_mw": float(total_load_shed),
                "cumulative_generation_tripped_mw": float(total_gen_tripped),
                "islands": len(components),
            }
        )
    final_served_load = float(load_bus.sum())
    islands_out = []
    for comp in final_components:
        islands_out.append(
            {
                "bus_ids": [case.buses[i].id for i in comp],
                "generation_mw": float(gen_bus[comp].sum()),
                "served_load_mw": float(load_bus[comp].sum()),
                "balance_mw": float(gen_bus[comp].sum() - load_bus[comp].sum()),
            }
        )
    return {
        "outaged_branches": [int(pos) for pos in outages],
        "stable": stable,
        "steps": steps - 1,
        "cascade_time_s": float(current_time),
        "initial_load_mw": initial_load,
        "served_load_mw": final_served_load,
        "load_shed_mw": float(initial_load - final_served_load),
        "load_shed_by_proportional_balancing_mw": float(total_load_shed),
        "generation_tripped_mw": float(total_gen_tripped),
        "tripped_branches": [
            pos
            for event in events
            if event["kind"] == "line_trip"
            for pos in event["tripped_branches"]
        ],
        "events": events,
        "islands": islands_out,
        "n_islands": len(islands_out),
        "final_branch_flows_mw": final_flows,
        "conservation_max_mw": float(conservation_max),
        "balance_log": max_balance_events,
    }


def run_contingencies(
    case: PowerCase,
    operation: dict,
    contingencies: list[tuple[int, ...]],
    *,
    config: CascadeConfig = DEFAULT_CASCADE_CONFIG,
) -> list[dict]:
    """Run cascades for a list of branch-outage tuples and summarise each."""
    rows: list[dict] = []
    for outage in contingencies:
        result = simulate_cascade(
            case,
            generation_by_bus_mw=operation["generation_by_bus_mw"],
            load_by_bus_mw=operation["load_by_bus_mw"],
            outaged_branches=outage,
            config=config,
        )
        rows.append(
            {
                "outage": tuple(int(i) for i in outage),
                "load_shed_mw": result["load_shed_mw"],
                "generation_tripped_mw": result["generation_tripped_mw"],
                "load_shed_fraction": (
                    result["load_shed_mw"] / result["initial_load_mw"]
                    if result["initial_load_mw"] > 0
                    else 0.0
                ),
                "n_tripped_extra": len(result["tripped_branches"]),
                "tripped_branches": result["tripped_branches"],
                "cascade_time_s": result["cascade_time_s"],
                "n_islands": result["n_islands"],
                "stable": result["stable"],
                "conservation_max_mw": result["conservation_max_mw"],
                "result": result,
            }
        )
    return rows


def all_n1(case: PowerCase) -> list[tuple[int, ...]]:
    """All single active branch outages."""
    active = [i for i, branch in enumerate(case.branches) if branch.status == 1]
    return [(i,) for i in active]


def all_n2(case: PowerCase) -> list[tuple[int, ...]]:
    """All pairs of active branch outages."""
    active = [i for i, branch in enumerate(case.branches) if branch.status == 1]
    return list(combinations(active, 2))
