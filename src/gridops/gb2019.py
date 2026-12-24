"""GB system conditions and scenarios for the 2019 frequency events.

The functions take already loaded records (see :mod:`gridops.data`) and return
plain dictionaries and arrays. They contain no file access and no plotting.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .constants import LFDD_TRIGGER_HZ, NOMINAL_FREQUENCY_HZ
from .frequency import (
    FrequencyTrace,
    FrequencyTrigger,
    LossEvent,
    ResponseParams,
    StaticBlock,
    demand_damping_mw_per_hz,
    mae_against,
    simulate_frequency,
    summarize_event,
)

JULY_ORIGIN_S = 8 * 3600.0 + 27 * 60.0 + 34.0
AUGUST_ORIGIN_S = 16 * 3600.0 + 52 * 60.0 + 33.0

# Coarse calibration grid for the two response lags. The dynamic grid was
# extended below 2 s after the first optimum lay on its lower edge.
CALIBRATION_TAU_DYNAMIC_S = (1.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0)
CALIBRATION_TAU_ENHANCED_S = (0.5, 1.0, 2.0, 3.0, 4.0, 6.0)
CALIBRATION_DT_S = 0.1
VALIDATION_DT_S = 0.05
VALIDATION_WINDOW_S = 85.0


@dataclass(frozen=True)
class EventAccount:
    """A loss sequence and response inputs for one account of 9 August 2019."""

    name: str
    losses: tuple[LossEvent, ...]
    lfdd_mw: float
    initial_loss_mw: float
    notes: str
    triggers: tuple[FrequencyTrigger, ...] = ()


def response_components(
    services: list[dict],
    conditions: dict,
    date: str,
    mode: str = "as_delivered",
) -> dict:
    """Aggregate the published response services for one event and delivery mode.

    ``mode`` is ``"as_held"`` (held primary response, with the 285 MW
    secondary static block taken from its secondary holding) or
    ``"as_delivered"`` (per-service MW delivered within 30 s). For 1 July the
    held 9 August service mix is scaled by 1087/1022 as a documented
    assumption, including the 285 MW static block.
    """
    if mode not in ("as_held", "as_delivered"):
        raise ValueError(f"unknown delivery mode {mode!r}")
    if date not in ("2019-08-09", "2019-07-01"):
        raise ValueError(f"unknown event date {date!r}")

    dynamic = 0.0
    enhanced = 0.0
    fast = 0.0
    slow = 0.0
    fast_trigger = 49.6
    fast_delivery = 1.0
    slow_trigger = 49.7
    slow_delivery = 30.0
    for row in services:
        label = row["service"].lower()
        if "dynamic" in label:
            value = (
                row["held_primary_mw"]
                if mode == "as_held"
                else row["delivered_within_30s_mw"]
            )
            dynamic += value
        elif "enhanced" in label:
            value = (
                row["held_primary_mw"]
                if mode == "as_held"
                else row["delivered_within_30s_mw"]
            )
            enhanced += value
        elif "static" in label:
            if mode == "as_held":
                held = row["held_primary_mw"]
                if held <= 0.0:
                    held = row["held_secondary_mw"]
                value = held
            else:
                value = row["delivered_within_30s_mw"]
            if row["trigger_hz"] is not None:
                trigger = float(row["trigger_hz"])
                delivery = float(row["delivery_time_s"])
            else:
                trigger = slow_trigger
                delivery = slow_delivery
            if trigger <= fast_trigger + 1e-9 and delivery <= fast_delivery + 1e-9:
                fast += value
                fast_trigger = trigger
                fast_delivery = delivery
            else:
                slow += value
                slow_trigger = trigger
                slow_delivery = delivery
        else:
            raise ValueError(f"unrecognised response service {row['service']!r}")

    split_basis = "published 9 August service values"
    if date == "2019-07-01":
        holding_july = float(conditions["frequency_response_holding_primary"]["value_2019-07-01"])
        holding_aug = float(conditions["frequency_response_holding_primary"]["value_2019-08-09"])
        factor = holding_july / holding_aug
        dynamic *= factor
        enhanced *= factor
        fast *= factor
        slow *= factor
        split_basis = (
            "9 August as-held service mix scaled by 1087/1022 across every "
            "service including the 285 MW static block (assumption)"
        )

    blocks: list[StaticBlock] = []
    if fast > 0.0:
        blocks.append(
            StaticBlock(
                mw=fast,
                trigger_hz=fast_trigger,
                delivery_s=fast_delivery,
                name="fast static (49.6 Hz, 1 s)",
            )
        )
    if slow > 0.0:
        blocks.append(
            StaticBlock(
                mw=slow,
                trigger_hz=slow_trigger,
                delivery_s=slow_delivery,
                name="secondary static (49.7 Hz, 30 s)",
            )
        )
    holding = (
        float(conditions["frequency_response_holding_primary"][f"value_{date}"])
        if date == "2019-08-09"
        else dynamic + enhanced + fast + slow
    )
    return {
        "date": date,
        "mode": mode,
        "holding_mw": float(holding),
        "dynamic_mw": float(dynamic),
        "enhanced_mw": float(enhanced),
        "fast_static_mw": float(fast),
        "slow_static_mw": float(slow),
        "static_mw": float(fast + slow),
        "static_blocks": tuple(blocks),
        "split_basis": split_basis,
    }


def make_response(
    components: dict,
    tau_dynamic_s: float,
    tau_enhanced_s: float,
    *,
    delivery_scale: float = 1.0,
) -> ResponseParams:
    """Build response parameters from aggregated service components and lags."""
    return ResponseParams(
        dynamic_mw=float(components["dynamic_mw"]),
        enhanced_mw=float(components["enhanced_mw"]),
        tau_dynamic_s=float(tau_dynamic_s),
        tau_enhanced_s=float(tau_enhanced_s),
        static_blocks=tuple(components["static_blocks"]),
        delivery_scale=float(delivery_scale),
    )


def july1_scenario(
    services: list[dict],
    conditions: dict,
    f_initial_hz: float = NOMINAL_FREQUENCY_HZ,
) -> dict:
    """Build the 1 July 2019 1,000 MW loss scenario with assumed service split."""
    comp = response_components(services, conditions, "2019-07-01", "as_held")
    loss = conditions["actual_loss"]["value_2019-07-01"]
    return {
        "date": "2019-07-01",
        "inertia_gva_s": float(conditions["inertia"]["value_2019-07-01"]),
        "demand_mw": float(conditions["demand"]["value_2019-07-01"]) * 1000.0,
        "loss_mw": float(loss),
        "f_initial_hz": f_initial_hz,
        "response": comp,
        "holding_mw": float(conditions["frequency_response_holding_primary"]["value_2019-07-01"]),
        "lfdd_mw": 0.0,
    }


def aug9_accounts(events: list[dict], conditions: dict) -> dict[str, EventAccount]:
    """Build the timeline and operator-inputs accounts for 9 August 2019.

    The timeline account uses only the report timeline values. The
    operator-inputs account uses the operator's later model inputs, some of
    which were inferred from the frequency trace. Its -200 MW protection item
    is applied by a 49.0 Hz frequency trigger rather than a clock time; the
    low-frequency demand disconnection row is a 48.8 Hz trigger.
    """
    timeline_events: list[LossEvent] = []
    model_events: list[LossEvent] = []
    model_triggers: list[FrequencyTrigger] = []
    timeline_lfdd = 0.0
    model_lfdd = 0.0
    for row in events:
        label = row["event"].lower()
        is_lfdd = "low frequency demand disconnection" in label
        if is_lfdd:
            if row["timeline_change_mw"] is not None:
                timeline_lfdd = float(row["timeline_change_mw"])
            if row["model_change_mw"] is not None:
                model_lfdd = float(row["model_change_mw"])
            continue
        if row["timeline_time_s"] is not None and row["timeline_change_mw"] not in (None, 0):
            t = row["timeline_time_s"] - AUGUST_ORIGIN_S
            timeline_events.append(LossEvent(max(t, 0.0), -float(row["timeline_change_mw"])))
        if row["model_time_s"] is not None and row["model_change_mw"] not in (None, 0):
            if "49.0 hz" in label:
                model_triggers.append(
                    FrequencyTrigger(
                        trigger_hz=49.0,
                        change_mw=float(row["model_change_mw"]),
                        name="protection effect operating at 49.0 Hz",
                    )
                )
                continue
            t = row["model_time_s"] - AUGUST_ORIGIN_S
            model_events.append(LossEvent(max(t, 0.0), -float(row["model_change_mw"])))
    timeline_events.sort(key=lambda e: e.time_s)
    model_events.sort(key=lambda e: e.time_s)

    def initial_loss(events_: list[LossEvent]) -> float:
        return float(sum(e.loss_mw for e in events_ if e.time_s <= 1.0 + 1e-9))

    return {
        "timeline": EventAccount(
            name="timeline",
            losses=tuple(timeline_events),
            lfdd_mw=timeline_lfdd,
            initial_loss_mw=initial_loss(timeline_events),
            notes="Report timeline values only; inferred items excluded.",
        ),
        "operator_inputs": EventAccount(
            name="operator_inputs",
            losses=tuple(model_events),
            lfdd_mw=model_lfdd,
            initial_loss_mw=initial_loss(model_events),
            triggers=tuple(model_triggers),
            notes=(
                "Operator later model inputs, including items inferred from the "
                "frequency trace; partly circular. The -200 MW protection item "
                "is triggered at 49.0 Hz."
            ),
        ),
    }


def aug9_conditions(
    conditions: dict,
    *,
    services: list[dict] | None = None,
    mode: str = "as_delivered",
) -> dict:
    """Return inertia, demand, LFDD trigger and response components for 9 August."""
    payload = {
        "inertia_gva_s": float(conditions["inertia"]["value_2019-08-09"]),
        "demand_mw": float(conditions["demand"]["value_2019-08-09"]) * 1000.0,
        "lfdd_trigger_hz": float(conditions["lfdd_first_stage_trigger"]["value_2019-08-09"]),
        "mode": mode,
    }
    if services is not None:
        payload.update(response_components(services, conditions, "2019-08-09", mode))
    return payload


def calibrate_lags(
    observations: np.ndarray,
    services: list[dict],
    conditions: dict,
    *,
    grid_dynamic_s: tuple[float, ...] = CALIBRATION_TAU_DYNAMIC_S,
    grid_enhanced_s: tuple[float, ...] = CALIBRATION_TAU_ENHANCED_S,
    dt_s: float = CALIBRATION_DT_S,
) -> tuple[dict, list[dict]]:
    """Choose the two response lags on the 1 July 2019 1,000 MW step.

    ``observations`` must be the frequency at integer seconds 0..85 starting
    at ``JULY_ORIGIN_S``. The objective is root-mean-square error over those
    86 samples. Only pairs with a faster enhanced lag than dynamic lag are
    considered.
    """
    scenario = july1_scenario(services, conditions, f_initial_hz=float(observations[0]))
    times = np.arange(0.0, VALIDATION_WINDOW_S + 1e-9, 1.0)
    rows: list[dict] = []
    best: dict | None = None
    for tau_dyn in grid_dynamic_s:
        for tau_enh in grid_enhanced_s:
            if tau_enh >= tau_dyn:
                continue
            response = make_response(scenario["response"], tau_dyn, tau_enh)
            trace = simulate_frequency(
                VALIDATION_WINDOW_S,
                inertia_gva_s=scenario["inertia_gva_s"],
                demand_mw=scenario["demand_mw"],
                losses=(LossEvent(0.0, scenario["loss_mw"]),),
                response=response,
                lfdd_mw=0.0,
                f_initial_hz=scenario["f_initial_hz"],
                dt_s=dt_s,
            )
            model_at_obs = np.interp(times, trace.times, trace.frequency_hz)
            rmse = float(np.sqrt(np.mean((model_at_obs - observations[: len(times)]) ** 2)))
            mae = float(np.mean(np.abs(model_at_obs - observations[: len(times)])))
            row = {
                "tau_dynamic_s": tau_dyn,
                "tau_enhanced_s": tau_enh,
                "rmse_hz": rmse,
                "mae_hz": mae,
            }
            rows.append(row)
            if best is None or rmse < best["rmse_hz"]:
                best = dict(row)
    if best is None:
        raise RuntimeError("calibration grid produced no valid lag pair")
    return best, rows


def run_validation(
    *,
    inertia_gva_s: float,
    demand_mw: float,
    losses: tuple[LossEvent, ...],
    response: ResponseParams,
    lfdd_mw: float,
    lfdd_trigger_hz: float,
    triggers: tuple[FrequencyTrigger, ...] = (),
    f_initial_hz: float,
    obs_times_s: np.ndarray,
    obs_frequency_hz: np.ndarray,
    dt_s: float = VALIDATION_DT_S,
    duration_s: float = VALIDATION_WINDOW_S,
) -> tuple[FrequencyTrace, dict]:
    """Run one event account and return the trace and comparison metrics."""
    trace = simulate_frequency(
        duration_s,
        inertia_gva_s=inertia_gva_s,
        demand_mw=demand_mw,
        losses=losses,
        response=response,
        lfdd_mw=lfdd_mw,
        lfdd_trigger_hz=lfdd_trigger_hz,
        triggers=triggers,
        f_initial_hz=f_initial_hz,
        dt_s=dt_s,
    )
    model_metrics = summarize_event(trace.times, trace.frequency_hz, max_time_s=duration_s)
    obs_metrics = summarize_event(obs_times_s, obs_frequency_hz, max_time_s=duration_s)
    mae = mae_against(
        trace.times, trace.frequency_hz, obs_times_s, obs_frequency_hz, max_time_s=duration_s
    )
    metrics = {
        "mae_hz": mae,
        "model": model_metrics,
        "observed": obs_metrics,
        "lfdd_trigger_time_s": trace.lfdd_trigger_time_s,
        "trigger_times_s": list(trace.trigger_times_s),
        "static_trigger_times_s": list(trace.static_trigger_times_s),
    }
    return trace, metrics


def initial_slope_benchmark(
    times_s: np.ndarray,
    *,
    inertia_gva_s: float,
    initial_loss_mw: float,
    f0_hz: float = NOMINAL_FREQUENCY_HZ,
    f_initial_hz: float = NOMINAL_FREQUENCY_HZ,
) -> np.ndarray:
    """Straight line from the initial slope with no response or demand effect."""
    slope = -f0_hz * initial_loss_mw / (2.0 * inertia_gva_s * 1000.0)
    return f_initial_hz + slope * np.asarray(times_s, dtype=float)


def steady_state_droop_curve(
    times_s: np.ndarray,
    *,
    demand_mw: float,
    losses: tuple[LossEvent, ...],
    response: ResponseParams,
    f0_hz: float = NOMINAL_FREQUENCY_HZ,
) -> np.ndarray:
    """Algebraic steady-state frequency with no inertia and no time lags.

    At each time the proportional response plus latched static blocks plus
    demand damping balances the cumulative loss. Once a static block triggers
    it stays active at its steady-state value. Low frequency demand
    disconnection is not included in this benchmark.
    """
    damping = demand_damping_mw_per_hz(demand_mw)
    proportional = (response.dynamic_mw + response.enhanced_mw) * response.delivery_scale
    blocks = response.static_blocks
    active = [False] * len(blocks)

    def equilibrium(loss: float) -> float:
        lo, hi = 35.0, f0_hz
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            dev = max(f0_hz - mid, 0.0)
            proportional_out = proportional * min(dev / response.full_deviation_hz, 1.0)
            static_out = sum(
                block.mw * response.delivery_scale
                for block, on in zip(blocks, active)
                if on
            )
            balance = proportional_out + static_out + damping * dev - loss
            if balance < 0.0:
                hi = mid
            else:
                lo = mid
        return 0.5 * (lo + hi)

    out = np.empty(len(times_s), dtype=float)
    for idx, t in enumerate(np.asarray(times_s, dtype=float)):
        loss = sum(e.loss_mw for e in losses if e.time_s <= t + 1e-9)
        if loss <= 0.0:
            out[idx] = f0_hz
            continue
        frequency = equilibrium(loss)
        while True:
            changed = False
            for j, block in enumerate(blocks):
                if not active[j] and frequency <= block.trigger_hz:
                    active[j] = True
                    changed = True
            if not changed:
                break
            frequency = equilibrium(loss)
        out[idx] = frequency
    return out


def second_loss_cutoff_s(account: EventAccount) -> float:
    """Return the time separating the initial fault loss from later losses."""
    return 2.0


def losses_without_second_loss(account: EventAccount) -> tuple[LossEvent, ...]:
    """Remove post-fault later losses from an account, keeping the first loss."""
    cutoff = second_loss_cutoff_s(account)
    return tuple(e for e in account.losses if e.time_s <= cutoff + 1e-9)


def inertia_sweep(
    account: EventAccount,
    *,
    conditions: dict,
    response: ResponseParams,
    inertia_values_gva_s: tuple[float, ...],
    dt_s: float = VALIDATION_DT_S,
    duration_s: float = 180.0,
) -> list[dict]:
    """Frequency minimum against inertia, with and without later losses.

    The lost generation is held fixed across inertia values; this is a model
    limitation because RoCoF protection in reality trips less at higher inertia.
    """
    demand = float(conditions["demand"]["value_2019-08-09"]) * 1000.0
    lfdd_trigger = float(conditions["lfdd_first_stage_trigger"]["value_2019-08-09"])
    rows: list[dict] = []
    for with_second in (True, False):
        losses = account.losses if with_second else losses_without_second_loss(account)
        label = "with_later_losses" if with_second else "without_later_losses"
        for inertia_value in inertia_values_gva_s:
            trace = simulate_frequency(
                duration_s,
                inertia_gva_s=inertia_value,
                demand_mw=demand,
                losses=losses,
                response=response,
                lfdd_mw=account.lfdd_mw,
                lfdd_trigger_hz=lfdd_trigger,
                triggers=account.triggers,
                dt_s=dt_s,
            )
            min_idx = int(np.argmin(trace.frequency_hz))
            rows.append(
                {
                    "case": label,
                    "with_second_loss": with_second,
                    "inertia_gva_s": float(inertia_value),
                    "minimum_hz": float(trace.frequency_hz[min_idx]),
                    "minimum_time_s": float(trace.times[min_idx]),
                    "below_48_8": bool(trace.frequency_hz[min_idx] < LFDD_TRIGGER_HZ),
                }
            )
    return rows


def extra_fast_response_to_hold_48_8(
    account: EventAccount,
    *,
    conditions: dict,
    response: ResponseParams,
    dt_s: float = VALIDATION_DT_S,
    duration_s: float = 180.0,
    tol_mw: float = 0.5,
    upper_mw: float = 2500.0,
) -> dict:
    """Bisection for extra enhanced-lag response that keeps frequency >= 48.8 Hz.

    Low frequency demand disconnection is disabled during the search so that
    the result is the response needed before any demand is disconnected.
    """
    inertia = float(conditions["inertia"]["value_2019-08-09"])
    demand = float(conditions["demand"]["value_2019-08-09"]) * 1000.0
    lfdd_trigger = float(conditions["lfdd_first_stage_trigger"]["value_2019-08-09"])

    def minimum_for(extra_mw: float) -> float:
        trace = simulate_frequency(
            duration_s,
            inertia_gva_s=inertia,
            demand_mw=demand,
            losses=account.losses,
            response=response.with_extra_fast_mw(extra_mw),
            lfdd_mw=0.0,
            lfdd_trigger_hz=lfdd_trigger,
            triggers=account.triggers,
            dt_s=dt_s,
        )
        return float(np.min(trace.frequency_hz))

    base_min = minimum_for(0.0)
    if base_min >= LFDD_TRIGGER_HZ:
        return {
            "extra_fast_response_mw": 0.0,
            "base_minimum_without_lfdd_hz": base_min,
            "final_minimum_hz": base_min,
            "iterations": 0,
            "converged": True,
        }
    if minimum_for(upper_mw) < LFDD_TRIGGER_HZ:
        return {
            "extra_fast_response_mw": None,
            "base_minimum_without_lfdd_hz": base_min,
            "final_minimum_hz": minimum_for(upper_mw),
            "iterations": 0,
            "converged": False,
        }
    lo, hi = 0.0, upper_mw
    iterations = 0
    while hi - lo > tol_mw:
        mid = 0.5 * (lo + hi)
        iterations += 1
        if minimum_for(mid) >= LFDD_TRIGGER_HZ:
            hi = mid
        else:
            lo = mid
    return {
        "extra_fast_response_mw": float(hi),
        "base_minimum_without_lfdd_hz": base_min,
        "final_minimum_hz": minimum_for(hi),
        "iterations": iterations,
        "converged": True,
    }


def _remove_rocof_loss(
    account: EventAccount, rocof_loss_mw: float, rocof_time_s: float
) -> tuple[LossEvent, ...]:
    kept: list[LossEvent] = []
    removed = 0
    for event in account.losses:
        if (
            removed == 0
            and abs(event.loss_mw - rocof_loss_mw) <= 1e-6
            and abs(event.time_s - rocof_time_s) <= 0.05
        ):
            removed += 1
            continue
        kept.append(event)
    if removed == 0:
        raise ValueError("RoCoF loss event not found in account")
    return tuple(kept)


def rocof_conditional_experiment(
    account: EventAccount,
    *,
    conditions: dict,
    response: ResponseParams,
    inertia_values_gva_s: tuple[float, ...],
    rocof_loss_mw: float = 430.0,
    rocof_time_s: float = 1.0,
    threshold_hz_per_s: float = 0.125,
    window_s: float = 0.5,
    dt_s: float = VALIDATION_DT_S,
    duration_s: float = 180.0,
) -> dict:
    """Let the RoCoF loss block trip only if the 500 ms average RoCoF exceeds a threshold.

    The initial losses without the RoCoF block are simulated from the first
    non-zero loss to ``window_s`` later. If the average rate of change exceeds
    ``threshold_hz_per_s`` in magnitude, the block trips at its original time
    and the full account is simulated; otherwise the block stays on line.
    """
    demand = float(conditions["demand"]["value_2019-08-09"]) * 1000.0
    lfdd_trigger = float(conditions["lfdd_first_stage_trigger"]["value_2019-08-09"])
    losses_without = _remove_rocof_loss(account, rocof_loss_mw, rocof_time_s)
    positive_times = [e.time_s for e in losses_without if e.loss_mw > 0.0]
    start_s = min(positive_times) if positive_times else 0.0
    probe_duration = float(np.ceil((start_s + window_s) / dt_s) * dt_s)

    def evaluate(inertia_value: float) -> dict:
        probe = simulate_frequency(
            probe_duration,
            inertia_gva_s=inertia_value,
            demand_mw=demand,
            losses=losses_without,
            response=response,
            lfdd_mw=0.0,
            lfdd_trigger_hz=lfdd_trigger,
            triggers=(),
            dt_s=dt_s,
        )
        f_start = float(np.interp(start_s, probe.times, probe.frequency_hz))
        f_end = float(np.interp(start_s + window_s, probe.times, probe.frequency_hz))
        average_rocof = (f_start - f_end) / window_s
        trips = bool(average_rocof > threshold_hz_per_s)
        losses = account.losses if trips else losses_without
        trace = simulate_frequency(
            duration_s,
            inertia_gva_s=inertia_value,
            demand_mw=demand,
            losses=losses,
            response=response,
            lfdd_mw=account.lfdd_mw,
            lfdd_trigger_hz=lfdd_trigger,
            triggers=account.triggers,
            dt_s=dt_s,
        )
        return {
            "inertia_gva_s": float(inertia_value),
            "average_rocof_hz_per_s": float(average_rocof),
            "rocof_block_trips": trips,
            "minimum_hz": float(np.min(trace.frequency_hz)),
            "minimum_time_s": float(trace.times[int(np.argmin(trace.frequency_hz))]),
            "below_48_8": bool(np.min(trace.frequency_hz) < LFDD_TRIGGER_HZ),
        }

    rows = [evaluate(float(value)) for value in inertia_values_gva_s]

    # Bisection for the largest inertia at which the block still trips.
    def trips_at(inertia_value: float) -> bool:
        probe = simulate_frequency(
            probe_duration,
            inertia_gva_s=inertia_value,
            demand_mw=demand,
            losses=losses_without,
            response=response,
            lfdd_mw=0.0,
            lfdd_trigger_hz=lfdd_trigger,
            triggers=(),
            dt_s=dt_s,
        )
        f_start = float(np.interp(start_s, probe.times, probe.frequency_hz))
        f_end = float(np.interp(start_s + window_s, probe.times, probe.frequency_hz))
        return bool((f_start - f_end) / window_s > threshold_hz_per_s)

    lo, hi = 1.0, 2000.0
    threshold_valid = trips_at(lo) and not trips_at(hi)
    if threshold_valid:
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if trips_at(mid):
                lo = mid
            else:
                hi = mid
    return {
        "label": "model experiment",
        "window_s": window_s,
        "window_start_after_first_loss_s": start_s,
        "threshold_hz_per_s": threshold_hz_per_s,
        "rocof_loss_mw": rocof_loss_mw,
        "rocof_time_s": rocof_time_s,
        "rows": rows,
        "trip_threshold_inertia_gva_s": float(0.5 * (lo + hi)) if threshold_valid else None,
        "threshold_found": threshold_valid,
        "note": (
            "the lost generation is fixed; the RoCoF block stays on line above the "
            "reported inertia threshold"
        ),
    }


def verification_checks(
    *,
    inertia_gva_s: float = 210.0,
    demand_mw: float = 29000.0,
    loss_mw: float = 737.0,
    duration_s: float = 85.0,
) -> dict:
    """Analytic exponential check and step-halving convergence for the integrator."""
    from .frequency import analytic_no_response

    zero_response = ResponseParams(
        dynamic_mw=0.0,
        enhanced_mw=0.0,
        tau_dynamic_s=10.0,
        tau_enhanced_s=1.0,
        static_blocks=(),
    )
    analytic_results = []
    for dt in (0.2, 0.1, 0.05):
        trace = simulate_frequency(
            duration_s,
            inertia_gva_s=inertia_gva_s,
            demand_mw=demand_mw,
            losses=(LossEvent(0.0, loss_mw),),
            response=zero_response,
            lfdd_mw=0.0,
            dt_s=dt,
        )
        exact = analytic_no_response(
            trace.times,
            inertia_gva_s=inertia_gva_s,
            demand_mw=demand_mw,
            loss_mw=loss_mw,
        )
        analytic_results.append(
            {
                "dt_s": dt,
                "max_abs_error_hz": float(np.max(np.abs(trace.frequency_hz - exact))),
                "end_error_hz": float(trace.frequency_hz[-1] - exact[-1]),
            }
        )
    # Step halving on a case with response, two static blocks and LFDD.
    response = ResponseParams(
        dynamic_mw=543.0,
        enhanced_mw=227.0,
        tau_dynamic_s=8.0,
        tau_enhanced_s=2.0,
        static_blocks=(
            StaticBlock(231.0, 49.6, 1.0, "fast static"),
            StaticBlock(285.0, 49.7, 30.0, "secondary static"),
        ),
    )
    losses = (LossEvent(0.0, 1481.0), LossEvent(58.0, 210.0))
    traces = {}
    for dt in (0.2, 0.1, 0.05, 0.025):
        traces[dt] = simulate_frequency(
            duration_s,
            inertia_gva_s=inertia_gva_s,
            demand_mw=demand_mw,
            losses=losses,
            response=response,
            lfdd_mw=931.0,
            dt_s=dt,
        )
    grid = np.arange(0.0, duration_s + 1e-9, 1.0)
    step_rows = []
    for dt_coarse, dt_fine in ((0.2, 0.1), (0.1, 0.05), (0.05, 0.025)):
        f_coarse = np.interp(grid, traces[dt_coarse].times, traces[dt_coarse].frequency_hz)
        f_fine = np.interp(grid, traces[dt_fine].times, traces[dt_fine].frequency_hz)
        step_rows.append(
            {
                "dt_coarse_s": dt_coarse,
                "dt_fine_s": dt_fine,
                "max_abs_diff_hz": float(np.max(np.abs(f_coarse - f_fine))),
            }
        )
    return {"analytic": analytic_results, "step_halving": step_rows}
