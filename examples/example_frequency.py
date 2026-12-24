"""Validate the frequency model on the two 2019 GB events and draw the key figure."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from gridops import data, frequency, gb2019

ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
RESULTS_DIR = ROOT / "results"

plt.rcParams.update(
    {
        "font.size": 8.5,
        "axes.titlesize": 9.5,
        "axes.labelsize": 8.5,
        "legend.fontsize": 7.5,
        "figure.dpi": 150,
        "savefig.dpi": 150,
    }
)


def observed_window(
    record: data.FrequencyRecord, origin: datetime
) -> tuple[np.ndarray, np.ndarray]:
    seconds = record.seconds_relative_to(origin)
    mask = (seconds >= 0.0) & (seconds <= gb2019.VALIDATION_WINDOW_S + 1e-9)
    return seconds[mask], record.frequency_hz[mask]


def scenario_metrics_row(
    run_id: str,
    account: str,
    delivery: str,
    metrics: dict,
) -> dict:
    model = metrics["model"]
    return {
        "run": run_id,
        "account": account,
        "delivery": delivery,
        "mae_hz": round(metrics["mae_hz"], 4),
        "first_nadir_hz": round(model["first_nadir_hz"], 4),
        "first_nadir_time_s": round(model["first_nadir_time_s"], 1),
        "minimum_hz": round(model["minimum_hz"], 4),
        "minimum_time_s": round(model["minimum_time_s"], 2),
        "time_to_48_8_s": (
            None
            if model["time_to_48_8_interp_s"] is None
            else round(model["time_to_48_8_interp_s"], 2)
        ),
        "end_hz": round(model["end_hz"], 4),
    }


def benchmark_metrics(
    *,
    observed_time: np.ndarray,
    observed: np.ndarray,
    times: np.ndarray,
    trace_hz: np.ndarray,
    name: str,
) -> dict:
    summary = frequency.summarize_event(times, trace_hz)
    mae = float(np.mean(np.abs(trace_hz - np.interp(times, observed_time, observed))))
    return {
        "run": name,
        "account": "benchmark",
        "delivery": "n/a",
        "mae_hz": round(mae, 4),
        "first_nadir_hz": round(summary["first_nadir_hz"], 4),
        "first_nadir_time_s": round(summary["first_nadir_time_s"], 1),
        "minimum_hz": round(summary["minimum_hz"], 4),
        "minimum_time_s": round(summary["minimum_time_s"], 2),
        "time_to_48_8_s": (
            None
            if summary["time_to_48_8_interp_s"] is None
            else round(summary["time_to_48_8_interp_s"], 2)
        ),
        "end_hz": round(summary["end_hz"], 4),
    }


def plot_frequency(
    curves: dict[str, np.ndarray],
    observed: dict,
    out_path,
) -> None:
    fig, axes = plt.subplots(2, 1, figsize=(7.6, 6.6), sharex=True)
    t = np.arange(0.0, 86.0, 1.0)
    ax = axes[0]
    ax.plot(t, observed["july_2019"], color="black", lw=1.6, label="Measured")
    ax.plot(
        t,
        curves["july1_model_hz"],
        color="#0072B2",
        lw=1.4,
        label="Calibrated model",
    )
    ax.set_ylabel("Frequency (Hz)")
    ax.set_title("1 July 2019: 1,000 MW loss (calibration event; lags set on this trace)")
    ax.grid(alpha=0.25, lw=0.5)
    ax.legend(loc="upper right", frameon=True, framealpha=0.95, edgecolor="none")

    ax = axes[1]
    ax.plot(t, observed["august_2019"], color="black", lw=1.6, label="Measured")
    ax.plot(
        t,
        curves["aug9_timeline_delivered"],
        color="#0072B2",
        lw=1.4,
        label="Timeline, as delivered",
    )
    ax.plot(
        t,
        curves["aug9_operator_inputs_delivered"],
        color="#D55E00",
        lw=1.3,
        ls="--",
        label="Operator inputs, as delivered",
    )
    ax.axhline(
        48.8,
        color="#CC3311",
        lw=0.9,
        ls=":",
        label="LFDD stage 1, 48.8 Hz",
    )
    ax.set_xlim(0, 85)
    ax.set_xlabel("Time after fault (s)")
    ax.set_ylabel("Frequency (Hz)")
    ax.set_title("9 August 2019: timeline and operator-input accounts, as delivered")
    ax.grid(alpha=0.25, lw=0.5)
    ax.legend(loc="upper right", frameon=True, framealpha=0.95, edgecolor="none")
    fig.suptitle(
        "One-machine frequency model against one-second GB measurements",
        fontsize=10.0,
    )
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    conditions = data.load_system_conditions()
    events = data.load_gb_events()
    services = data.load_gb_response_services()

    rec_july = data.load_gb_frequency("2019-07-01")
    rec_aug = data.load_gb_frequency("2019-08-09")
    origin_july = datetime(2019, 7, 1, 8, 27, 34, tzinfo=rec_july.timestamps[0].tzinfo)
    origin_aug = datetime(2019, 8, 9, 16, 52, 33, tzinfo=rec_aug.timestamps[0].tzinfo)
    t_july, f_july = observed_window(rec_july, origin_july)
    t_aug, f_aug = observed_window(rec_aug, origin_aug)

    # Calibration on 1 July only.
    best, calibration_rows = gb2019.calibrate_lags(f_july, services, conditions)
    tau_dynam = best["tau_dynamic_s"]
    tau_enh = best["tau_enhanced_s"]
    with (RESULTS_DIR / "frequency_calibration.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["tau_dynamic_s", "tau_enhanced_s", "rmse_hz", "mae_hz"],
        )
        writer.writeheader()
        writer.writerows(calibration_rows)

    # 1 July validation run.
    july = gb2019.july1_scenario(services, conditions, f_initial_hz=float(f_july[0]))
    july_response = gb2019.make_response(july["response"], tau_dynam, tau_enh)
    july_trace, july_metrics = gb2019.run_validation(
        inertia_gva_s=july["inertia_gva_s"],
        demand_mw=july["demand_mw"],
        losses=(frequency.LossEvent(0.0, july["loss_mw"]),),
        response=july_response,
        lfdd_mw=0.0,
        lfdd_trigger_hz=48.8,
        f_initial_hz=july["f_initial_hz"],
        obs_times_s=t_july,
        obs_frequency_hz=f_july,
    )
    runs_metrics: list[dict] = []
    runs_metrics.append(
        scenario_metrics_row("july1_model", "calibration", "as held", july_metrics)
    )
    grid = np.arange(0.0, 86.0, 1.0)
    july_slope = gb2019.initial_slope_benchmark(
        grid,
        inertia_gva_s=july["inertia_gva_s"],
        initial_loss_mw=july["loss_mw"],
        f_initial_hz=july["f_initial_hz"],
    )
    july_droop = gb2019.steady_state_droop_curve(
        grid,
        demand_mw=july["demand_mw"],
        losses=(frequency.LossEvent(0.0, july["loss_mw"]),),
        response=july_response,
    )
    for name, curve in (
        ("july1_initial_slope", july_slope),
        ("july1_steady_state_droop", july_droop),
    ):
        runs_metrics.append(
            benchmark_metrics(
                observed_time=t_july,
                observed=f_july,
                times=grid,
                trace_hz=curve,
                name=name,
            )
        )

    # 9 August accounts and delivery modes.
    cfg = gb2019.aug9_conditions(conditions)
    accounts = gb2019.aug9_accounts(events, conditions)
    components_by_mode = {
        mode: gb2019.response_components(services, conditions, "2019-08-09", mode)
        for mode in ("as_held", "as_delivered")
    }
    responses_by_mode = {
        mode: gb2019.make_response(comp, tau_dynam, tau_enh)
        for mode, comp in components_by_mode.items()
    }
    run_traces: dict[str, np.ndarray] = {}
    detailed_runs: list[dict] = []
    for account_name in ("timeline", "operator_inputs"):
        account = accounts[account_name]
        for mode in ("as_held", "as_delivered"):
            response = responses_by_mode[mode]
            trace, metrics = gb2019.run_validation(
                inertia_gva_s=cfg["inertia_gva_s"],
                demand_mw=cfg["demand_mw"],
                losses=account.losses,
                response=response,
                lfdd_mw=account.lfdd_mw,
                lfdd_trigger_hz=cfg["lfdd_trigger_hz"],
                triggers=account.triggers,
                f_initial_hz=float(f_aug[0]),
                obs_times_s=t_aug,
                obs_frequency_hz=f_aug,
            )
            run_id = f"aug9_{account_name}_{mode}"
            runs_metrics.append(
                scenario_metrics_row(
                    run_id, account_name, mode.replace("_", " "), metrics
                )
            )
            run_traces[run_id] = np.interp(grid, trace.times, trace.frequency_hz)
            detailed_runs.append(
                {
                    "run": run_id,
                    "account": account_name,
                    "mode": mode,
                    "metrics": metrics,
                    "lfdd_trigger_time_s": trace.lfdd_trigger_time_s,
                    "static_trigger_times_s": list(trace.static_trigger_times_s),
                    "trigger_times_s": list(trace.trigger_times_s),
                    "events": [
                        {"time_s": e.time_s, "loss_mw": e.loss_mw} for e in account.losses
                    ],
                    "initial_loss_mw": account.initial_loss_mw,
                    "lfdd_mw": account.lfdd_mw,
                    "response": {
                        "dynamic_mw": response.dynamic_mw,
                        "enhanced_mw": response.enhanced_mw,
                        "static_blocks": [
                            {
                                "name": block.name,
                                "mw": block.mw,
                                "trigger_hz": block.trigger_hz,
                                "delivery_s": block.delivery_s,
                            }
                            for block in response.static_blocks
                        ],
                    },
                    "notes": account.notes,
                }
            )
        delivered_response = responses_by_mode["as_delivered"]
        slope = gb2019.initial_slope_benchmark(
            grid,
            inertia_gva_s=cfg["inertia_gva_s"],
            initial_loss_mw=account.initial_loss_mw,
            f_initial_hz=float(f_aug[0]),
        )
        droop = gb2019.steady_state_droop_curve(
            grid,
            demand_mw=cfg["demand_mw"],
            losses=account.losses,
            response=delivered_response,
        )
        for label, curve in (
            (f"aug9_{account_name}_delivered_initial_slope", slope),
            (f"aug9_{account_name}_delivered_steady_state_droop", droop),
        ):
            runs_metrics.append(
                benchmark_metrics(
                    observed_time=t_aug,
                    observed=f_aug,
                    times=grid,
                    trace_hz=curve,
                    name=label,
                )
            )

    # What-if studies from the operator-inputs account, as delivered.
    operator_account = accounts["operator_inputs"]
    operator_response = responses_by_mode["as_delivered"]
    inertia_values = (100.0, 125.0, 150.0, 175.0, 200.0, 210.0, 225.0, 250.0, 275.0, 300.0)
    inertia_rows = gb2019.inertia_sweep(
        operator_account,
        conditions=conditions,
        response=operator_response,
        inertia_values_gva_s=inertia_values,
        duration_s=180.0,
    )
    with (RESULTS_DIR / "frequency_inertia_sweep.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "case",
                "with_second_loss",
                "inertia_gva_s",
                "minimum_hz",
                "minimum_time_s",
                "below_48_8",
            ],
        )
        writer.writeheader()
        writer.writerows(inertia_rows)
    extra_180 = gb2019.extra_fast_response_to_hold_48_8(
        operator_account,
        conditions=conditions,
        response=operator_response,
        duration_s=180.0,
    )
    extra_85 = gb2019.extra_fast_response_to_hold_48_8(
        operator_account,
        conditions=conditions,
        response=operator_response,
        duration_s=85.0,
    )
    rocof_experiment = gb2019.rocof_conditional_experiment(
        operator_account,
        conditions=conditions,
        response=operator_response,
        inertia_values_gva_s=(100.0, 125.0, 150.0, 175.0, 200.0, 210.0, 250.0, 300.0),
    )
    with (RESULTS_DIR / "frequency_rocof_experiment.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "inertia_gva_s",
                "average_rocof_hz_per_s",
                "rocof_block_trips",
                "minimum_hz",
                "minimum_time_s",
                "below_48_8",
            ],
        )
        writer.writeheader()
        writer.writerows(rocof_experiment["rows"])
    verification = gb2019.verification_checks()

    # Save validation run table.
    run_fields = [
        "run",
        "account",
        "delivery",
        "mae_hz",
        "first_nadir_hz",
        "first_nadir_time_s",
        "minimum_hz",
        "minimum_time_s",
        "time_to_48_8_s",
        "end_hz",
    ]
    with (RESULTS_DIR / "frequency_runs.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=run_fields, restval="")
        writer.writeheader()
        writer.writerows(runs_metrics)

    observed_summary = {
        "july_2019": {
            "metrics": frequency.summarize_event(t_july, f_july),
            "n_samples": int(len(t_july)),
        },
        "august_2019": {
            "metrics": frequency.summarize_event(t_aug, f_aug),
            "n_samples": int(len(t_aug)),
        },
    }
    results = {
        "model": {
            "equation": "2E/f0 df/dt = P_response(t) - loss(t) + D(f0 - f)",
            "f0_hz": 50.0,
            "demand_effect_mw_at_49_5_hz": 350.0,
            "reference_demand_mw": 29000.0,
            "lfdd_trigger_hz": 48.8,
            "full_response_deviation_hz": 0.5,
            "response_scale_applies_to": "dynamic, enhanced and every static block",
            "static_blocks": (
                "separate latched blocks with their own trigger, delivery time and MW; "
                "49.6 Hz within 1 s and 49.7 Hz within 30 s on 9 August"
            ),
            "validation_window_s": 85.0,
            "validation_dt_s": gb2019.VALIDATION_DT_S,
            "time_origin": {
                "july_2019": "2019-07-01 08:27:34 +0100",
                "august_2019": "2019-08-09 16:52:33 +0100",
            },
            "timing_assumption": (
                "events are applied at the first fixed grid point at or after "
                "their timestamp; the 85 s window starts at the whole second "
                "before the reported fault"
            ),
            "initial_condition": "measured frequency at t = 0",
        },
        "calibration": {
            "event": "2019-07-01 1,000 MW loss",
            "grid_tau_dynamic_s": list(gb2019.CALIBRATION_TAU_DYNAMIC_S),
            "grid_tau_enhanced_s": list(gb2019.CALIBRATION_TAU_ENHANCED_S),
            "objective": "RMSE over 0..85 s",
            "dt_s": gb2019.CALIBRATION_DT_S,
            "constraint": "tau_enhanced < tau_dynamic",
            "best": best,
            "july_holding_split_assumption": (
                "9 August as-held service mix scaled by 1087/1022 for every "
                "service including the 285 MW static block (assumption)"
            ),
            "boundary_note": (
                "the first calibration gave 2.0 s on the lower edge of the dynamic "
                "grid; the dynamic grid was extended to 1.0 s and the optimum moved "
                "to an interior point, while the enhanced lag 0.5 s is on its lower edge"
            ),
        },
        "response_as_held": {
            "dynamic_mw": components_by_mode["as_held"]["dynamic_mw"],
            "enhanced_mw": components_by_mode["as_held"]["enhanced_mw"],
            "fast_static_mw": components_by_mode["as_held"]["fast_static_mw"],
            "slow_static_mw": components_by_mode["as_held"]["slow_static_mw"],
        },
        "response_as_delivered": {
            "dynamic_mw": components_by_mode["as_delivered"]["dynamic_mw"],
            "enhanced_mw": components_by_mode["as_delivered"]["enhanced_mw"],
            "fast_static_mw": components_by_mode["as_delivered"]["fast_static_mw"],
            "slow_static_mw": components_by_mode["as_delivered"]["slow_static_mw"],
            "label": "per-service MW delivered within 30 s",
        },
        "revision_note": (
            "A first version used one lumped static block (49.7 Hz, 30 s) and gave a "
            "deceptively good timeline MAE (0.039 Hz at 89% delivery) because two "
            "errors cancelled. The static triggers and delivery times were then "
            "corrected from the published response-services table, after the 9 August "
            "trace had been seen. The 9 August event is therefore no longer an "
            "untouched hold-out for the static blocks; the lags are still set on 1 July only."
        ),
        "observed": observed_summary,
        "runs": runs_metrics,
        "detailed_august_runs": detailed_runs,
        "what_if": {
            "label": "model results, not observations",
            "account": "operator_inputs, as delivered",
            "inertia_sweep_limitation": (
                "the lost generation is fixed in the inertia sweep; in reality "
                "RoCoF protection trips less at higher inertia"
            ),
            "inertia_sweep": inertia_rows,
            "extra_fast_response": {
                "account": "operator_inputs as delivered",
                "lfdd_disabled_in_search": True,
                "protection_trigger_49_hz_included": True,
                "horizon_180_s": extra_180,
                "horizon_85_s": extra_85,
            },
            "rocof_conditional_experiment": rocof_experiment,
        },
        "verification": verification,
    }
    (RESULTS_DIR / "frequency_results.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )

    trace_curves = {
        "july1_model_hz": np.interp(grid, july_trace.times, july_trace.frequency_hz),
        "aug9_timeline_delivered": run_traces["aug9_timeline_as_delivered"],
        "aug9_operator_inputs_delivered": run_traces["aug9_operator_inputs_as_delivered"],
    }
    plot_frequency(
        trace_curves,
        {"july_2019": f_july, "august_2019": f_aug},
        DOCS_DIR / "img" / "frequency_validation.png",
    )
    print("Calibrated lags:", best)
    for row in runs_metrics:
        print(
            f"{row['run']:42s} MAE={row['mae_hz']:.4f} Hz  "
            f"min={row['minimum_hz']:.3f} Hz  t48.8={row['time_to_48_8_s']}"
        )
    print("Extra fast response (180 s):", extra_180["extra_fast_response_mw"], "MW")
    print("Extra fast response (85 s):", extra_85["extra_fast_response_mw"], "MW")
    print(
        "RoCoF trip threshold inertia:",
        rocof_experiment["trip_threshold_inertia_gva_s"],
        "GVA.s",
    )


if __name__ == "__main__":
    main()
