"""Run the overvoltage cascade study, write results JSON and draw figures."""

from __future__ import annotations

import json
import multiprocessing as mp
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from gridops import voltage

ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
RESULTS_DIR = ROOT / "results"

MEASURE_LABELS = {
    "none": "No action",
    "control_0.1": "Voltage control 10%",
    "control_0.2": "Voltage control 20%",
    "control_0.3": "Voltage control 30%",
    "control_0.5": "Voltage control 50%",
    "protection_review": "Protection review (440 kV)",
    "automatic_1": "Automatic reactors, 1 step",
    "automatic_2": "Automatic reactors, 2 steps",
    "manual_1_at_0s": "1 manual command at 0 s",
    "manual_4_at_10s": "4 manual commands at 10 s",
    "manual_4_at_15s": "4 manual commands at 15 s",
    "manual_4_at_20s": "4 manual commands at 20 s",
}

# Okabe-Ito colour-blind-safe palette.
BLUE = "#0072B2"
VERMILLION = "#D55E00"
BLUISH_GREEN = "#009E73"
ORANGE = "#E69F00"
PURPLE = "#CC79A7"
BLACK = "#000000"
GREY = "#777777"


def _robustness_case(config: voltage.VoltageConfig) -> dict[str, float]:
    lost: dict[str, float] = {}
    for name in voltage.MEASURE_OVERRIDES:
        trace = voltage.simulate_voltage(voltage.apply_measure(config, name))
        lost[name] = trace.lost_gw
    return lost


def latest_manual_command(steps: int) -> dict[str, float | None]:
    """Find the latest 0.1 s command time keeping losses at 0.355 GW or less."""
    limit_gw = 0.355
    latest: dict[str, float | None] = {
        "latest_time_s": None,
        "voltage_at_command_kv": None,
        "first_trip_time_s": None,
        "mw_lost": None,
    }
    for index in range(int(round(voltage.DURATION_S / voltage.DT_S)) + 1):
        q = round(index * voltage.DT_S, 1)
        config = voltage.VoltageConfig(manual_command_times_s=(q,) * steps)
        trace = voltage.simulate_voltage(config)
        if trace.lost_gw <= limit_gw + 1e-9:
            at_index = int(round(q / voltage.DT_S))
            latest = {
                "latest_time_s": q,
                "voltage_at_command_kv": round(trace.voltages_kv[at_index], 2),
                "first_trip_time_s": None
                if trace.first_trip_s is None
                else round(trace.first_trip_s, 1),
                "mw_lost": round(trace.lost_mw, 1),
            }
        else:
            # Later commands connect later and can only lose more groups.
            break
    return latest


def run_robustness(n_cases: int = 500, seed: int = 2025) -> dict:
    configs = voltage.robustness_configs(n_cases, seed)
    n_processes = min(4, os.cpu_count() or 1)
    context = mp.get_context("spawn")
    with context.Pool(processes=n_processes) as pool:
        rows = pool.map(_robustness_case, configs, chunksize=5)
    none_lost = [row["none"] for row in rows]
    measures: dict[str, dict] = {}
    for name in voltage.MEASURE_OVERRIDES:
        lost = [row[name] for row in rows]
        cascade_cases = sum(1 for value in lost if value > 0.355 + 1e-9)
        everything_cases = sum(1 for value in lost if value >= 5.01 - 1e-9)
        worse_cases = [
            index
            for index, (value, baseline) in enumerate(zip(lost, none_lost))
            if value > baseline + 1e-9
        ]
        measures[name] = {
            "cascade_cases": cascade_cases,
            "cascade_share": round(cascade_cases / n_cases, 4),
            "lose_everything_cases": everything_cases,
            "lose_everything_share": round(everything_cases / n_cases, 4),
            "worse_than_none_cases": len(worse_cases),
            "worse_than_none_case_indices": worse_cases,
        }
    return {
        "seed": seed,
        "n_cases": n_cases,
        "parameters": {
            "x_pu": [0.03, 0.05],
            "power_factor": [0.97, 0.99],
            "b_rise": [0.3, 0.5],
            "ramp_gw": [0.3, 0.7],
            "reactor_step_b": [0.10, 0.20],
            "threshold_offset_kv": [-1.5, 1.5],
            "thresholds_sorted": True,
            "manual_delay_s": [45.0, 75.0],
            "b_at_t0": voltage.B0,
        },
        "measures": measures,
    }


def plot_voltage_cascade(out_path: Path) -> None:
    cases = [
        ("none", "No action", BLACK, "-", 2.2),
        ("manual_4_at_15s", "4 manual commands at 15 s", BLUE, "--", 1.9),
        ("manual_4_at_20s", "4 manual commands at 20 s", VERMILLION, "-.", 1.9),
        ("control_0.5", "Voltage control 50%", BLUISH_GREEN, ":", 2.0),
    ]
    traces = {}
    fig, ax = plt.subplots(figsize=(10.0, 6.4))
    for name, label, color, style, width in cases:
        trace = voltage.simulate_voltage(voltage.apply_measure(None, name))
        traces[name] = trace
        ax.plot(
            trace.times_s,
            trace.voltages_kv,
            color=color,
            ls=style,
            lw=width,
            label=label,
        )
    ax.axhline(
        435.0,
        color=GREY,
        lw=0.8,
        ls=":",
        label="Spain upper limit 435 kV (occasional values)",
    )
    ax.axhline(
        420.0,
        color=GREY,
        lw=0.8,
        ls=(0, (3, 3)),
        label="Portugal upper limit 420 kV",
    )

    none_trace = traces["none"]
    reported = [
        (57.1, "57.1 s: 355 MW Granada"),
        (76.1, "76.1 s: 727 MW Badajoz"),
        (76.6, "76.6 s: 928 MW Segovia et al."),
    ]
    label_positions = [(8.0, 433.0), (8.0, 440.0), (8.0, 447.0)]
    for (trip_time, label), text_position in zip(reported, label_positions):
        index = int(round(trip_time / voltage.DT_S))
        y_value = none_trace.voltages_kv[index]
        ax.axvline(trip_time, color=GREY, lw=0.7, ls="--")
        ax.scatter([trip_time], [y_value], color=VERMILLION, s=28, zorder=5)
        ax.annotate(
            label,
            xy=(trip_time, y_value),
            xytext=text_position,
            fontsize=8,
            arrowprops={"arrowstyle": "->", "lw": 0.8, "color": GREY},
        )
    ax.set_xlim(0.0, 90.0)
    ax.set_ylim(405.0, 453.0)
    ax.set_xlabel("Time from 12:32:00 (s)")
    ax.set_ylabel("Southern area bus voltage (kV)")
    ax.set_title(
        "Overvoltage cascade model: voltage with no action, manual reactors and voltage control"
    )
    ax.grid(alpha=0.25, lw=0.5)
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.14),
        ncol=2,
        frameon=False,
        fontsize=8,
    )
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, facecolor="white", bbox_inches="tight")
    plt.close(fig)


def plot_voltage_robustness(robustness: dict, out_path: Path) -> None:
    names = list(voltage.MEASURE_OVERRIDES)
    shares = [100.0 * robustness["measures"][name]["cascade_share"] for name in names]
    labels = [MEASURE_LABELS[name] for name in names]
    order = sorted(range(len(names)), key=lambda i: shares[i])
    ordered_labels = [labels[i] for i in order]
    ordered_shares = [shares[i] for i in order]
    ordered_names = [names[i] for i in order]
    colors = [VERMILLION if name == "none" else BLUE for name in ordered_names]

    fig, ax = plt.subplots(figsize=(9.0, 6.0))
    bars = ax.barh(ordered_labels, ordered_shares, color=colors, height=0.65)
    for bar, share in zip(bars, ordered_shares):
        ax.text(
            bar.get_width() + 0.8,
            bar.get_y() + bar.get_height() / 2.0,
            f"{share:.1f}%",
            va="center",
            fontsize=8,
        )
    ax.set_xlim(0.0, 66.0)
    ax.set_xlabel("Share of 500 random cases losing more than 355 MW (%)")
    ax.set_title(
        "Robustness: share of cases with a cascade by measure\n"
        "(uniform independent parameters, seed 2025)"
    )
    ax.grid(axis="x", alpha=0.25, lw=0.5)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", labelsize=8.5)
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, facecolor="white")
    plt.close(fig)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "img").mkdir(parents=True, exist_ok=True)
    measures = voltage.run_measures()
    latest = {str(steps): latest_manual_command(steps) for steps in (1, 2, 4)}
    robustness = run_robustness()
    results = {
        "model": {
            "base_gva": voltage.BASE_POWER_GVA,
            "base_kv": voltage.BASE_KV,
            "e_pu": voltage.E_PU,
            "x_pu": voltage.X_PU,
            "power_factor": voltage.POWER_FACTOR,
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
            "groups_gw": list(voltage.GROUPS_GW),
            "thresholds_kv": list(voltage.TRIP_THRESHOLDS_KV),
            "review_threshold_kv": voltage.REVIEW_THRESHOLD_KV,
        },
        "measures": measures,
        "latest_manual_command": latest,
        "robustness": robustness,
    }
    (RESULTS_DIR / "voltage_results.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    plot_voltage_cascade(DOCS_DIR / "img" / "voltage_cascade.png")
    plot_voltage_robustness(robustness, DOCS_DIR / "img" / "voltage_robustness.png")
    print("Measure results:")
    for name, row in measures.items():
        print(
            f"  {name}: first trip {row['first_trip_time_s']} s, "
            f"{row['mw_lost']:.1f} MW lost, max {row['max_kv']:.2f} kV"
        )
    for steps, row in latest.items():
        print(
            f"Latest manual command ({steps} step(s)): {row['latest_time_s']} s "
            f"at {row['voltage_at_command_kv']} kV"
        )
    print("Robustness cascade shares:")
    for name, row in robustness["measures"].items():
        print(
            f"  {name}: cascade {row['cascade_share']:.3f}, "
            f"lose everything {row['lose_everything_share']:.3f}, "
            f"worse than none {row['worse_than_none_cases']}"
        )


if __name__ == "__main__":
    main()
