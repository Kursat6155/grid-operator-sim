"""Compute exact RTS-79 adequacy indices and sequential Monte Carlo convergence."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from gridops import adequacy, data

ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
RESULTS_DIR = ROOT / "results"


def plot_convergence(history: list[dict], exact: dict, out_path) -> None:
    years = np.array([row["years"] for row in history], dtype=float)
    fig, axes = plt.subplots(1, 2, figsize=(9.0, 3.8))
    panels = [
        (
            "lole",
            "Loss of load expectation (h/yr)",
            exact["lole_hours_per_year"],
            "LOLE",
        ),
        (
            "eens",
            "Expected energy not supplied (MWh/yr)",
            exact["eens_mwh_per_year"],
            "EENS",
        ),
    ]
    for ax, (key, ylabel, exact_value, title) in zip(axes, panels):
        unit = "h" if key == "lole" else "mwh"
        mean = np.array([row[f"{key}_mean_{unit}"] for row in history])
        low = np.array([row[f"{key}_ci_low_{unit}"] for row in history])
        high = np.array([row[f"{key}_ci_high_{unit}"] for row in history])
        ax.fill_between(
            years,
            low,
            high,
            color="#56B4E9",
            alpha=0.3,
            label="95% confidence interval",
        )
        ax.plot(years, mean, color="#0072B2", lw=1.5, label="Sequential Monte Carlo mean")
        ax.axhline(
            exact_value,
            color="#D55E00",
            ls="--",
            lw=1.2,
            label="Exact capacity-outage table",
        )
        ax.set_xscale("log")
        ax.set_xlabel("Simulated years")
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.grid(alpha=0.25, lw=0.5)
        ax.legend(frameon=False, fontsize=7.2)
    fig.suptitle(
        "IEEE RTS-79 adequacy: sequential Monte Carlo convergence to the exact result",
        fontsize=9.8,
    )
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    units = data.load_rts_units()
    load_curve = data.load_rts_load_curve()
    hand = adequacy.two_unit_hand_example()
    exact = adequacy.exact_adequacy(units, load_curve)
    mc = adequacy.sequential_monte_carlo(
        units,
        load_curve,
        years=2000,
        seed=20190809,
        track_every=10,
    )
    with (RESULTS_DIR / "adequacy_convergence.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(mc["history"][0].keys()))
        writer.writeheader()
        writer.writerows(mc["history"])
    results = {
        "units": units,
        "load_curve": {
            "hours": int(len(load_curve)),
            "peak_mw": float(load_curve.max()),
            "mean_mw": float(load_curve.mean()),
            "min_mw": float(load_curve.min()),
            "weeks": 52,
            "days_per_week": 7,
            "hours_per_day": 24,
        },
        "two_unit_hand_example": hand,
        "exact": exact,
        "sequential_monte_carlo": {
            "years": mc["years"],
            "seed": mc["seed"],
            "lole_mean_h": mc["lole_mean_h"],
            "lole_std_h": mc["lole_std_h"],
            "lole_ci_low_h": mc["lole_ci_low_h"],
            "lole_ci_high_h": mc["lole_ci_high_h"],
            "eens_mean_mwh": mc["eens_mean_mwh"],
            "eens_std_mwh": mc["eens_std_mwh"],
            "eens_ci_low_mwh": mc["eens_ci_low_mwh"],
            "eens_ci_high_mwh": mc["eens_ci_high_mwh"],
            "ci_method": "mean +/- 1.96 * sample standard deviation / sqrt(years)",
        },
        "published_reference": {
            "source": "IEEE RTS-79 reliability test system (1979)",
            "lole_h_per_year": 9.394,
            "eens_mwh_per_year": 1176.0,
        },
    }
    (RESULTS_DIR / "adequacy_results.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
    plot_convergence(
        mc["history"], exact, DOCS_DIR / "img" / "adequacy_convergence.png"
    )
    print(
        "Two-unit hand example: LOLE =",
        round(hand["exact"]["lole_hours"], 4),
        "h, EENS =",
        round(hand["exact"]["eens_mwh"], 4),
        "MWh",
    )
    print(
        "Exact: LOLE =",
        round(exact["lole_hours_per_year"], 4),
        "h/yr, EENS =",
        round(exact["eens_mwh_per_year"], 2),
        "MWh/yr, states =",
        exact["n_capacity_states"],
    )
    mc_summary = results["sequential_monte_carlo"]
    print(
        f"Sequential MC ({mc['years']} years, seed {mc['seed']}): "
        f"LOLE {mc_summary['lole_mean_h']:.3f} "
        f"[{mc_summary['lole_ci_low_h']:.3f}, {mc_summary['lole_ci_high_h']:.3f}] h/yr; "
        f"EENS {mc_summary['eens_mean_mwh']:.1f} "
        f"[{mc_summary['eens_ci_low_mwh']:.1f}, {mc_summary['eens_ci_high_mwh']:.1f}] MWh/yr"
    )


if __name__ == "__main__":
    main()
