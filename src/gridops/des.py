"""Discrete-event simulation of a year of RTS-24 operation.

The event queue is a small binary heap with deterministic priority and
sequence tie-breaking. Simulated events are unit failures and repairs, branch
permanent outages and crew repairs, hourly load steps, overload line-trip
timers, fixed-time re-energisation after an overload trip and five-minute
redispatch steps toward an operator policy's normal target. The simulation
calls the operator policies in :mod:`gridops.operators` and the crew queue in
:mod:`gridops.crews`.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

import numpy as np

from .crews import CrewConfig, CrewPool
from .network import PowerCase
from .operators import CorrectiveInfeasible, OperatorModel

RTS_YEAR_HOURS = 8736.0
STORM_WEEK_OFFSET_H = 50 * 168  # week 51, the 100 % weekly peak


@dataclass(order=True)
class ScheduledEvent:
    """One event in the discrete-event queue."""

    time_h: float
    priority: int
    sequence: int
    kind: str = field(compare=False)
    payload: dict = field(compare=False, default_factory=dict)
    token: int = field(compare=False, default=0)


class EventQueue:
    """Minimal binary-heap event queue with time, priority and sequence order."""

    def __init__(self) -> None:
        self._heap: list[ScheduledEvent] = []
        self._sequence = 0

    def push(
        self,
        time_h: float,
        priority: int,
        kind: str,
        payload: dict | None = None,
        token: int = 0,
    ) -> ScheduledEvent:
        event = ScheduledEvent(
            time_h=float(time_h),
            priority=int(priority),
            sequence=self._sequence,
            kind=kind,
            payload={} if payload is None else dict(payload),
            token=int(token),
        )
        self._sequence += 1
        heapq.heappush(self._heap, event)
        return event

    def pop(self) -> ScheduledEvent:
        return heapq.heappop(self._heap)

    def peek_time(self) -> float:
        return self._heap[0].time_h if self._heap else math.inf

    def empty(self) -> bool:
        return not self._heap

    def __len__(self) -> int:
        return len(self._heap)


def event_queue_hand_example() -> dict:
    """Five-event hand example showing time, priority and sequence ordering."""
    queue = EventQueue()
    queue.push(1.0, 1, "load_step", {"hour": 1})
    queue.push(0.5, 0, "crew_available", {"crew": 1})
    queue.push(1.0, 0, "alarm", {"id": "A"})
    queue.push(0.25, 2, "branch_repair", {"branch": 7})
    queue.push(0.25, 1, "unit_failure", {"unit": 3})
    popped = []
    while not queue.empty():
        event = queue.pop()
        popped.append(
            {
                "time_h": event.time_h,
                "priority": event.priority,
                "kind": event.kind,
                "payload": event.payload,
            }
        )
    return {"events_pushed": 5, "order": popped}


@dataclass(frozen=True)
class DesConfig:
    """Configuration for one discrete-event simulation run."""

    operator: str = "O0"
    seed: int = 1
    horizon_h: float = RTS_YEAR_HOURS
    load_offset_hour: int = 0
    branch_rate_multiplier: float = 1.0
    unit_failures: bool = True
    branch_failures: bool = True
    line_limits: bool = True
    n_crews: int = 2
    crew_travel_h: float = 1.0
    crew_queue_rule: str = "fcfs"
    ramp_fraction_per_hour: float = 0.5
    overload_continuous_s: float = 900.0
    overload_long_time_s: float = 60.0
    overload_short_time_s: float = 1.0
    overload_reenergise_h: float | None = 1.0
    redispatch_interval_h: float = 5.0 / 60.0


def _rng(seed: int, *tags: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence([int(seed), *[int(t) for t in tags]]))


def _overload_duration_s(
    flow_mw: float,
    *,
    rate_a: float,
    rate_b: float,
    rate_c: float,
    config: DesConfig,
) -> float | None:
    if flow_mw > rate_c > 0.0:
        return config.overload_short_time_s
    if flow_mw > rate_b > 0.0:
        return config.overload_long_time_s
    if flow_mw > rate_a > 0.0:
        return config.overload_continuous_s
    return None


def _pre_action_overload(
    model: OperatorModel,
    active_branches: tuple[int, ...],
    previous_pg: np.ndarray,
    previous_served_load: np.ndarray,
    current_load_mw: float,
    config: DesConfig,
) -> tuple[float, tuple[int, ...]]:
    """Return (earliest overload timer, branches above rate_b) before action.

    Island imbalance is resolved first with the same proportional balance
    used when the operator holds its previous injection, so the flows are a
    fair picture of the post-trip state the corrective action faces.
    """
    original = model.load_by_bus(current_load_mw)
    try:
        balanced = model.balance_islands(
            active_branches, previous_pg, previous_served_load, original
        )
        injections = model.bus_injections(
            balanced["pg_by_unit"], balanced["served_load_by_bus"]
        )
        flows, topo = model.flows(active_branches, injections)
    except ValueError:
        return 1.0, ()
    earliest = None
    relaxed: list[int] = []
    for row, pos in enumerate(topo.active):
        branch = model.case.branches[pos]
        abs_flow = abs(float(flows[row]))
        duration = _overload_duration_s(
            abs_flow,
            rate_a=branch.rate_a,
            rate_b=branch.rate_b,
            rate_c=branch.rate_c,
            config=config,
        )
        if duration is not None:
            hours = duration / 3600.0
            earliest = hours if earliest is None else min(earliest, hours)
        if abs_flow > branch.rate_b + 1e-6:
            relaxed.append(int(pos))
    return (
        earliest if earliest is not None else 1.0,
        tuple(sorted(relaxed)),
    )


def _sample_pregen_unit_events(
    fleet,
    seed: int,
    horizon_h: float,
) -> tuple[np.ndarray, list[tuple[float, str, dict]]]:
    """Pre-generate exogenous unit failure/repair events and initial states."""
    available = np.ones(len(fleet), dtype=bool)
    events: list[tuple[float, str, dict]] = []
    for unit in fleet:
        rng = _rng(seed, 1, unit.index)
        down = bool(rng.random() < unit.forced_outage_rate)
        available[unit.index] = not down
        t = 0.0
        while t < horizon_h:
            if down:
                duration = float(rng.exponential(unit.mttr_h))
                t += duration
                if t < horizon_h:
                    events.append((t, "unit_repair", {"unit": unit.index}))
                down = False
            else:
                duration = float(rng.exponential(unit.mttf_h))
                t += duration
                if t < horizon_h:
                    events.append((t, "unit_fail", {"unit": unit.index}))
                down = True
    events.sort(key=lambda item: item[0])
    return available, events


def _pregen_branch_failure_events(
    branch_rows: list[dict],
    seed: int,
    horizon_h: float,
    multiplier: float,
    active_branch_positions: list[int],
) -> list[tuple[float, dict]]:
    events: list[tuple[float, dict]] = []
    row_by_pos = {idx: row for idx, row in enumerate(branch_rows)}
    for pos in active_branch_positions:
        row = row_by_pos.get(pos)
        if row is None:
            continue
        annual_rate = float(row["permanent_outages_per_year"]) * float(multiplier)
        if annual_rate <= 0.0:
            continue
        rate_per_hour = annual_rate / RTS_YEAR_HOURS
        rng = _rng(seed, 2, pos)
        t = 0.0
        mean_duration = max(1e-6, float(row["permanent_duration_h"]))
        while True:
            t += float(rng.exponential(1.0 / rate_per_hour))
            if t >= horizon_h:
                break
            repair_h = float(rng.exponential(mean_duration))
            events.append((t, {"branch_pos": int(pos), "repair_h": repair_h}))
    events.sort(key=lambda item: item[0])
    return events


def _relief_score_factory(
    model: OperatorModel,
    active_branches: tuple[int, ...],
    dispatch: dict,
    available_mask: int,
):
    """Return a function scoring the relief from restoring a waiting branch."""
    topo_before = model.topology(active_branches)
    n_before = len(topo_before.components)
    injections = model.bus_injections(
        dispatch["pg_by_unit"], dispatch["served_load_by_bus"]
    )
    flows_before = np.array(
        [dispatch["flows_by_branch"][pos] for pos in topo_before.active], dtype=float
    )
    overload_before = 0.0
    for row, pos in enumerate(topo_before.active):
        overload_before += max(0.0, abs(float(flows_before[row])) - model.rate_a[pos])

    def score(job) -> float:
        pos = job.branch_pos
        candidate_active = tuple(sorted(set(active_branches) | {pos}))
        topo_after = model.topology(candidate_active)
        shed_relief = (
            float(dispatch["total_shed_mw"])
            if len(topo_after.components) < n_before
            else 0.0
        )
        overload_relief = 0.0
        try:
            flows_after, topo_after_flow = model.flows(candidate_active, injections)
            overload_after = 0.0
            for row, branch_pos in enumerate(topo_after_flow.active):
                overload_after += max(
                    0.0, abs(float(flows_after[row])) - model.rate_a[branch_pos]
                )
            overload_relief = overload_before - overload_after
        except ValueError:
            overload_relief = 0.0
        return shed_relief + overload_relief

    return score


def simulate_grid(
    case: PowerCase,
    fleet,
    branch_rows: list[dict],
    load_curve_mw: np.ndarray,
    config: DesConfig,
    *,
    model: OperatorModel | None = None,
) -> dict:
    """Simulate one horizon (a year or a storm week) with one operator policy."""
    if model is None:
        model = OperatorModel(
            case,
            fleet,
            ramp_fraction_per_hour=config.ramp_fraction_per_hour,
        )
    else:
        model.ramp_fraction = float(config.ramp_fraction_per_hour)
    policy = config.operator.upper()
    if policy not in ("O0", "O1", "O2"):
        raise ValueError(f"unknown operator policy {config.operator!r}")
    horizon = float(config.horizon_h)
    n_hours = int(round(horizon))
    if abs(n_hours - horizon) > 1e-9:
        raise ValueError("horizon_h must be an integer number of hours")
    loads = np.asarray(load_curve_mw, dtype=float)
    if config.load_offset_hour < 0 or config.load_offset_hour + n_hours > len(loads):
        raise ValueError("load_offset_hour and horizon_h exceed the load curve")

    queue = EventQueue()
    # Hourly load events.
    for hour in range(n_hours):
        if config.line_limits or policy != "O0":
            pass
        index = config.load_offset_hour + hour
        queue.push(
            float(hour),
            0,
            "load",
            {"hour_index": index, "load_mw": float(loads[index])},
        )
    # Unit and branch exogenous events.
    if config.unit_failures:
        unit_available, unit_events = _sample_pregen_unit_events(fleet, config.seed, horizon)
    else:
        unit_available = np.ones(len(fleet), dtype=bool)
        unit_events = []
    for time_h, kind, payload in unit_events:
        queue.push(time_h, 1, kind, payload)
    active_positions = [i for i, b in enumerate(case.branches) if b.status == 1]
    active_branches: set[int] = set(active_positions)
    if config.branch_failures:
        branch_events = _pregen_branch_failure_events(
            branch_rows,
            config.seed,
            horizon,
            config.branch_rate_multiplier,
            active_positions,
        )
        for time_h, payload in branch_events:
            queue.push(time_h, 2, "branch_failure", payload)
    repair_rngs = {
        pos: _rng(config.seed, 3, pos) for pos in active_positions
    }
    branch_row_by_pos = {pos: branch_rows[pos] for pos in active_positions}
    crews = CrewPool(
        CrewConfig(
            n_crews=config.n_crews,
            travel_h=config.crew_travel_h,
            queue_rule=config.crew_queue_rule,
        )
    )

    schedule_counter = 0
    overload_start: dict[int, float] = {}
    overload_token: dict[int, int] = {}
    overload_deadline: dict[int, float] = {}
    reenergise_token: dict[int, int] = {}
    redispatch_token = 0
    dispatch: dict | None = None
    previous_pg = np.zeros(len(fleet), dtype=float)
    previous_served_load = model.load_by_bus(0.0)
    current_load_mw = float(loads[config.load_offset_hour])

    een_mwh = 0.0
    generation_cost_usd = 0.0
    objective_cost_usd = 0.0
    load_energy_mwh = 0.0
    served_energy_mwh = 0.0
    loss_of_load_hours = 0.0
    n1_unmet_h = 0.0
    prev_time = 0.0
    n_cascades = 0
    n_overload_trips = 0
    n_overload_reenergised = 0
    n_overload_to_crew = 0
    n_redispatch_events = 0
    n_redispatch_reached = 0
    n_redispatch_failures = 0
    n_n1_unmet_periods = 0
    n_unit_failures = 0
    n_unit_repairs = 0
    n_branch_failures = 0
    n_branch_repairs = 0
    largest_event_shed_mw = 0.0
    max_shed_mw = 0.0
    max_units_out = int(np.sum(~unit_available))
    max_branches_out = 0
    max_n1_violation_mw = 0.0
    current_n1_violation_mw = 0.0
    current_n1_unmet = False
    events_processed = 0

    def available_mask() -> int:
        mask = 0
        for idx, flag in enumerate(unit_available):
            if flag:
                mask |= 1 << idx
        return mask

    def clear_timer(pos: int) -> None:
        overload_start.pop(pos, None)
        overload_token.pop(pos, None)
        overload_deadline.pop(pos, None)

    def submit_repair(pos: int, now_h: float, repair_h: float) -> None:
        crews.submit(pos, now_h, repair_h)
        max_branches_out_holder[0] = max(max_branches_out_holder[0], len(active_branches))

    max_branches_out_holder = [0]

    def schedule_redispatch(now_h: float) -> None:
        nonlocal schedule_counter, redispatch_token
        if float(config.redispatch_interval_h) <= 0.0:
            return
        schedule_counter += 1
        redispatch_token = schedule_counter
        queue.push(
            now_h + float(config.redispatch_interval_h),
            3,
            "redispatch",
            {"policy": policy},
            token=schedule_counter,
        )

    def accumulate_until(time_h: float) -> None:
        nonlocal een_mwh, generation_cost_usd, objective_cost_usd
        nonlocal load_energy_mwh, served_energy_mwh, loss_of_load_hours
        nonlocal n1_unmet_h
        if dispatch is None or time_h <= prev_time:
            return
        dt = time_h - prev_time
        shed = float(dispatch["total_shed_mw"])
        een_mwh += shed * dt
        generation_cost_usd += float(dispatch["linear_generation_cost"]) * dt
        objective_cost_usd += float(dispatch["objective"]) * dt
        load_energy_mwh += current_load_mw * dt
        served_energy_mwh += max(0.0, current_load_mw - shed) * dt
        if shed > 1e-6:
            loss_of_load_hours += dt
        if current_n1_unmet:
            n1_unmet_h += dt

    def update_overload_timers(now_h: float) -> None:
        nonlocal schedule_counter
        if dispatch is None:
            return
        if not config.line_limits:
            for pos in list(overload_start):
                clear_timer(pos)
            return
        active_tuple = tuple(sorted(active_branches))
        topo = model.topology(active_tuple)
        flows = np.array(
            [dispatch["flows_by_branch"][pos] for pos in topo.active], dtype=float
        )
        active_set = set(topo.active)
        # Clear timers for branches no longer active.
        for pos in list(overload_start):
            if pos not in active_set:
                clear_timer(pos)
        for row, pos in enumerate(topo.active):
            branch = case.branches[pos]
            abs_flow = abs(float(flows[row]))
            duration_s = None
            if abs_flow > branch.rate_a + 1e-6:
                duration_s = _overload_duration_s(
                    abs_flow,
                    rate_a=branch.rate_a,
                    rate_b=branch.rate_b,
                    rate_c=branch.rate_c,
                    config=config,
                )
            if duration_s is None:
                if pos in overload_start:
                    clear_timer(pos)
                continue
            if pos not in overload_start:
                overload_start[pos] = now_h
                overload_deadline[pos] = now_h + duration_s / 3600.0
                schedule_counter += 1
                overload_token[pos] = schedule_counter
                queue.push(
                    overload_deadline[pos],
                    4,
                    "overload",
                    {"branch_pos": int(pos)},
                    token=schedule_counter,
                )
            else:
                deadline = max(now_h, overload_start[pos] + duration_s / 3600.0)
                old_deadline = overload_deadline.get(pos)
                if old_deadline is None or abs(deadline - old_deadline) > 1e-12:
                    overload_deadline[pos] = deadline
                    schedule_counter += 1
                    overload_token[pos] = schedule_counter
                    queue.push(
                        deadline,
                        4,
                        "overload",
                        {"branch_pos": int(pos)},
                        token=schedule_counter,
                    )

    # Initial state: load at hour 0 arrives as the first event at t = 0.
    while not queue.empty():
        time_h = queue.peek_time()
        if time_h >= horizon - 1e-12:
            break
        accumulate_until(time_h)
        prev_time = time_h
        # Pop all events due at this timestamp (including ties).
        due: list[ScheduledEvent] = []
        while not queue.empty() and queue.peek_time() <= time_h + 1e-9:
            due.append(queue.pop())
        load_changed = False
        unit_changed = False
        branch_tripped = False
        branch_restored = False
        cascade_in_batch = False
        redispatch_due = False
        for event in due:
            events_processed += 1
            kind = event.kind
            payload = event.payload
            if kind == "load":
                current_load_mw = float(payload["load_mw"])
                load_changed = True
            elif kind == "unit_fail":
                unit_idx = int(payload["unit"])
                if unit_available[unit_idx]:
                    unit_available[unit_idx] = False
                    n_unit_failures += 1
                    unit_changed = True
            elif kind == "unit_repair":
                unit_idx = int(payload["unit"])
                if not unit_available[unit_idx]:
                    unit_available[unit_idx] = True
                    n_unit_repairs += 1
                    unit_changed = True
            elif kind == "branch_failure":
                pos = int(payload["branch_pos"])
                if pos in active_branches:
                    active_branches.remove(pos)
                    clear_timer(pos)
                    reenergise_token.pop(pos, None)
                    submit_repair(pos, time_h, float(payload["repair_h"]))
                    branch_tripped = True
                    n_branch_failures += 1
            elif kind == "overload":
                pos = int(payload["branch_pos"])
                if (
                    event.token == overload_token.get(pos)
                    and pos in active_branches
                ):
                    active_branches.remove(pos)
                    clear_timer(pos)
                    branch_tripped = True
                    cascade_in_batch = True
                    n_overload_trips += 1
                    if config.overload_reenergise_h is None:
                        # Old full-repair case: the overloaded line waits for
                        # a crew for its permanent repair duration.
                        repair_h = float(
                            repair_rngs[pos].exponential(
                                max(
                                    1e-6,
                                    float(
                                        branch_row_by_pos[pos]["permanent_duration_h"]
                                    ),
                                )
                            )
                        )
                        submit_repair(pos, time_h, repair_h)
                        n_overload_to_crew += 1
                    else:
                        # A line tripped by an overload relay is re-energised
                        # after a fixed time without a repair crew.
                        schedule_counter += 1
                        reenergise_token[pos] = schedule_counter
                        queue.push(
                            time_h + float(config.overload_reenergise_h),
                            3,
                            "reenergise",
                            {"branch_pos": int(pos)},
                            token=schedule_counter,
                        )
            elif kind == "reenergise":
                pos = int(payload["branch_pos"])
                if (
                    event.token == reenergise_token.get(pos)
                    and pos not in active_branches
                ):
                    reenergise_token.pop(pos, None)
                    active_branches.add(pos)
                    clear_timer(pos)
                    branch_restored = True
                    n_overload_reenergised += 1
            elif kind == "crew_complete":
                pos = int(payload["branch_pos"])
                if pos not in active_branches:
                    active_branches.add(pos)
                    clear_timer(pos)
                    reenergise_token.pop(pos, None)
                    branch_restored = True
                    n_branch_repairs += 1
            elif kind == "redispatch":
                if event.token == redispatch_token and redispatch_token != 0:
                    redispatch_token = 0
                    redispatch_due = True
        if cascade_in_batch:
            n_cascades += 1
        max_units_out = max(max_units_out, int(np.sum(~unit_available)))
        max_branches_out = max(max_branches_out, len(active_positions) - len(active_branches))

        state_changed = (
            dispatch is None
            or load_changed
            or unit_changed
            or branch_tripped
            or branch_restored
        )
        dispatch_updated = False
        if state_changed:
            # A new exogenous or topology event cancels a pending redispatch.
            redispatch_due = False
            redispatch_token = 0
            mask = available_mask()
            active_tuple = tuple(sorted(active_branches))
            if policy == "O0" and not config.line_limits and not config.branch_failures:
                dispatch = model.merit_order_dispatch(mask, current_load_mw)
                dispatch["policy"] = "O0"
            elif policy == "O0" and branch_tripped and not (load_changed or unit_changed):
                # No action after a line trip: hold the previous injections and
                # rebalance islands only.
                original = model.load_by_bus(current_load_mw)
                balanced = model.balance_islands(
                    active_tuple,
                    previous_pg,
                    previous_served_load,
                    original,
                )
                balanced["policy"] = "O0"
                injections = model.bus_injections(
                    balanced["pg_by_unit"], balanced["served_load_by_bus"]
                )
                flows_active, topo = model.flows(active_tuple, injections)
                balanced["flows_by_branch"] = model._flows_full(topo, flows_active)
                balanced["active_branches"] = topo.active
                dispatch = balanced
            elif branch_tripped and dispatch is not None and policy in ("O1", "O2"):
                available_time, relaxed = _pre_action_overload(
                    model,
                    active_tuple,
                    previous_pg,
                    previous_served_load,
                    current_load_mw,
                    config,
                )
                corrective_ok = False
                try:
                    dispatch = model.dispatch(
                        policy,
                        load_mw=current_load_mw,
                        available_mask=mask,
                        active_branches=active_tuple,
                        previous_pg=previous_pg,
                        corrective=True,
                        available_time_h=available_time,
                        relaxed_branches=relaxed,
                    )
                    corrective_ok = True
                except CorrectiveInfeasible:
                    # The operator cannot meet the first line limit within
                    # the ramp budget before the overload timers expire; hold
                    # the previous injection and let the timers run.
                    original = model.load_by_bus(current_load_mw)
                    balanced = model.balance_islands(
                        active_tuple,
                        previous_pg,
                        previous_served_load,
                        original,
                    )
                    balanced["policy"] = policy
                    injections_hold = model.bus_injections(
                        balanced["pg_by_unit"], balanced["served_load_by_bus"]
                    )
                    flows_hold, topo_hold = model.flows(active_tuple, injections_hold)
                    balanced["flows_by_branch"] = model._flows_full(
                        topo_hold, flows_hold
                    )
                    balanced["active_branches"] = topo_hold.active
                    balanced["corrective_infeasible"] = True
                    dispatch = balanced
                if corrective_ok:
                    schedule_redispatch(time_h)
            else:
                dispatch = model.dispatch(
                    policy,
                    load_mw=current_load_mw,
                    available_mask=mask,
                    active_branches=active_tuple,
                    previous_pg=None,
                    corrective=False,
                )
            dispatch_updated = True
        elif redispatch_due and dispatch is not None and policy in ("O1", "O2"):
            mask = available_mask()
            active_tuple = tuple(sorted(active_branches))
            try:
                new_dispatch = model.redispatch_step(
                    policy,
                    load_mw=current_load_mw,
                    available_mask=mask,
                    active_branches=active_tuple,
                    previous_pg=previous_pg,
                    elapsed_h=float(config.redispatch_interval_h),
                )
                n_redispatch_events += 1
                dispatch = new_dispatch
                if new_dispatch.get("reached_target"):
                    n_redispatch_reached += 1
                else:
                    schedule_redispatch(time_h)
                dispatch_updated = True
            except (CorrectiveInfeasible, RuntimeError):
                n_redispatch_failures += 1
        if dispatch_updated and dispatch is not None:
            active_tuple = tuple(sorted(active_branches))
            previous_pg = np.asarray(dispatch["pg_by_unit"], dtype=float).copy()
            previous_served_load = np.asarray(
                dispatch["served_load_by_bus"], dtype=float
            ).copy()
            max_shed_mw = max(max_shed_mw, float(dispatch["total_shed_mw"]))
            largest_event_shed_mw = max(
                largest_event_shed_mw, float(dispatch["total_shed_mw"])
            )
            if policy == "O2" and dispatch.get("soft_n1") and not dispatch.get("corrective"):
                slack = float(dispatch.get("n1_slack_mw", 0.0) or 0.0)
                if slack > 1e-5:
                    violation = model.max_n1_violation(dispatch, active_tuple)
                else:
                    violation = 0.0
                current_n1_violation_mw = float(violation)
                current_n1_unmet = bool(current_n1_violation_mw > 1e-4 or slack > 1e-4)
            elif policy in ("O0", "O1", "O2") and "flows_by_branch" in dispatch:
                violation = model.max_n1_violation(dispatch, active_tuple)
                current_n1_violation_mw = float(violation)
                current_n1_unmet = current_n1_violation_mw > 1e-4
            else:
                current_n1_violation_mw = 0.0
                current_n1_unmet = False
            max_n1_violation_mw = max(max_n1_violation_mw, current_n1_violation_mw)
            if current_n1_unmet:
                n_n1_unmet_periods += 1
        update_overload_timers(time_h)

        # Assign waiting repair jobs to available crews.
        if crews.waiting_count() > 0:
            if config.crew_queue_rule == "largest_relief" and dispatch is not None:
                active_tuple = tuple(sorted(active_branches))
                score_fn = _relief_score_factory(
                    model, active_tuple, dispatch, available_mask()
                )
            else:
                score_fn = None
            assignments = crews.assign(time_h, score_fn=score_fn)
            for assignment in assignments:
                queue.push(
                    float(assignment["completion_h"]),
                    3,
                    "crew_complete",
                    {
                        "branch_pos": int(assignment["branch_pos"]),
                        "job_id": int(assignment["job_id"]),
                    },
                )

    accumulate_until(horizon)
    result = {
        "config": {
            "operator": policy,
            "seed": int(config.seed),
            "horizon_h": horizon,
            "load_offset_hour": int(config.load_offset_hour),
            "branch_rate_multiplier": float(config.branch_rate_multiplier),
            "unit_failures": bool(config.unit_failures),
            "branch_failures": bool(config.branch_failures),
            "line_limits": bool(config.line_limits),
            "n_crews": int(config.n_crews),
            "crew_travel_h": float(config.crew_travel_h),
            "crew_queue_rule": config.crew_queue_rule,
            "ramp_fraction_per_hour": float(config.ramp_fraction_per_hour),
            "overload_reenergise_h": config.overload_reenergise_h,
            "redispatch_interval_h": float(config.redispatch_interval_h),
        },
        "eens_mwh": float(een_mwh),
        "generation_cost_usd": float(generation_cost_usd),
        "objective_cost_usd": float(objective_cost_usd),
        "load_energy_mwh": float(load_energy_mwh),
        "served_energy_mwh": float(served_energy_mwh),
        "loss_of_load_hours": float(loss_of_load_hours),
        "n1_unmet_hours": float(n1_unmet_h),
        "max_n1_violation_mw": float(max_n1_violation_mw),
        "n_n1_unmet_periods": int(n_n1_unmet_periods),
        "n_cascades": int(n_cascades),
        "n_overload_trips": int(n_overload_trips),
        "n_overload_reenergised": int(n_overload_reenergised),
        "n_overload_to_crew": int(n_overload_to_crew),
        "n_redispatch_events": int(n_redispatch_events),
        "n_redispatch_reached": int(n_redispatch_reached),
        "n_redispatch_failures": int(n_redispatch_failures),
        "n_unit_failures": int(n_unit_failures),
        "n_unit_repairs": int(n_unit_repairs),
        "n_branch_failures": int(n_branch_failures),
        "n_branch_repairs": int(n_branch_repairs),
        "largest_event_shed_mw": float(largest_event_shed_mw),
        "max_shed_mw": float(max_shed_mw),
        "max_units_out": int(max_units_out),
        "max_branches_out": int(max_branches_out),
        "crew_stats": crews.stats(),
        "events_processed": int(events_processed),
        "dispatch_lp_calls": int(model.n_dispatch_lp),
        "dispatch_cache_size": int(len(model._dispatch_cache)),
    }
    return result


def goodness_of_check_config(
    operator: str = "O0",
    seed: int = 1,
    horizon_h: float = RTS_YEAR_HOURS,
) -> DesConfig:
    """Configuration for the adequacy check: branches perfect, line limits off."""
    return DesConfig(
        operator=operator,
        seed=seed,
        horizon_h=horizon_h,
        branch_failures=False,
        line_limits=False,
        n_crews=1,
        crew_travel_h=0.0,
    )
