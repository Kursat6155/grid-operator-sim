"""Run all N-1 and N-2 branch outages at peak and stressed load, draw figures."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from gridops import cascade, data, network

ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
RESULTS_DIR = ROOT / "results"

# Fixed schematic coordinates for the 24 IEEE RTS buses (not geographic).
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


def branch_labels() -> dict[int, str]:
    rows = data.load_branch_outage_data()
    return {idx: row["branch_id"] for idx, row in enumerate(rows)}


def pair_label(pair: tuple[int, ...], labels: dict[int, str]) -> str:
    return "+".join(labels[pos] for pos in pair)


def run_level(case, labels, load_level: str, load_scale: float, config) -> dict:
    operation = cascade.base_operation(case, load_scale=load_scale)
    n1 = cascade.run_contingencies(case, operation, cascade.all_n1(case), config=config)
    n2 = cascade.run_contingencies(case, operation, cascade.all_n2(case), config=config)
    return {"operation": operation, "n1": n1, "n2": n2}


def csv_rows(
    case, level: str, load_scale: float, rows: list[dict], labels: dict[int, str]
) -> list[dict]:
    out = []
    for row in sorted(rows, key=lambda r: (-r["load_shed_mw"], r["outage"])):
        out.append(
            {
                "load_level": level,
                "load_scale": load_scale,
                "outage_branch_ids": pair_label(row["outage"], labels),
                "outage_from_to": ";".join(
                    f"{labels[pos]}:{case.branches[pos].fbus}-{case.branches[pos].tbus}"
                    for pos in row["outage"]
                ),
                "load_shed_mw": round(row["load_shed_mw"], 4),
                "load_shed_fraction": round(row["load_shed_fraction"], 6),
                "generation_tripped_mw": round(row["generation_tripped_mw"], 4),
                "n_tripped_extra": row["n_tripped_extra"],
                "tripped_branch_ids": ";".join(labels[pos] for pos in row["tripped_branches"]),
                "cascade_time_s": round(row["cascade_time_s"], 3),
                "n_islands": row["n_islands"],
                "stable": row["stable"],
                "conservation_max_mw": f"{row['conservation_max_mw']:.3e}",
            }
        )
    return out


def plot_network_map(case, labels, worst: dict, out_path) -> None:
    fig, ax = plt.subplots(figsize=(8.6, 6.4))
    for branch in case.branches:
        x1, y1 = SCHEMATIC_COORDS[branch.fbus]
        x2, y2 = SCHEMATIC_COORDS[branch.tbus]
        ax.plot([x1, x2], [y1, y2], color="#9aa0a6", lw=1.1, zorder=1)
    peak_pair = worst["annual_peak"]["outage"]
    stressed_pair = worst["stressed_110pct"]["outage"]
    for pair, color, style, width, label in (
        (
            peak_pair,
            "#0072B2",
            "-",
            3.2,
            f"Peak worst pair ({pair_label(peak_pair, labels)}): "
            f"{worst['annual_peak']['load_shed_mw']:.0f} MW shed",
        ),
        (
            stressed_pair,
            "#D55E00",
            "--",
            2.6,
            f"Stressed 110% worst pair ({pair_label(stressed_pair, labels)}): "
            f"{worst['stressed_110pct']['load_shed_mw']:.0f} MW shed",
        ),
    ):
        for pos in pair:
            branch = case.branches[pos]
            x1, y1 = SCHEMATIC_COORDS[branch.fbus]
            x2, y2 = SCHEMATIC_COORDS[branch.tbus]
            ax.plot([x1, x2], [y1, y2], color=color, ls=style, lw=width, zorder=3)
        ax.plot([], [], color=color, ls=style, lw=width, label=label)
    for bus in case.buses:
        x, y = SCHEMATIC_COORDS[bus.id]
        size = 240 if bus.type == 3 else 190
        ax.scatter([x], [y], s=size, color="white", edgecolor="#202124", zorder=4)
        ax.text(x, y, str(bus.id), ha="center", va="center", fontsize=8, zorder=5)
    ax.set_title(
        "IEEE RTS-24 network (fixed schematic layout, not geographic)\n"
        "Worst N-2 pairs at annual peak and at 110% of peak load"
    )
    ax.legend(loc="lower left", frameon=False, fontsize=8)
    ax.set_xlim(-0.4, 7.6)
    ax.set_ylim(-0.1, 5.7)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def plot_cascade_example(
    result: dict, labels: dict[int, str], pair: tuple[int, ...], out_path
) -> None:
    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    events = result["events"]
    step_t: list[float] = [0.0]
    step_y: list[float] = [0.0]
    for event in events:
        if event["kind"] == "balance":
            if event["time_s"] > step_t[-1]:
                step_t.append(event["time_s"])
                step_y.append(step_y[-1])
            step_y[-1] = event["cumulative_load_shed_mw"]
    trip_events = [e for e in events if e["kind"] == "line_trip"]
    max_t = max([e["time_s"] for e in trip_events] + [0.0])
    if step_t[-1] < max_t:
        step_t.append(max_t)
        step_y.append(step_y[-1])
    ax.step(step_t, step_y, where="post", color="#0072B2", lw=1.8)
    ax.scatter(step_t, step_y, color="#0072B2", s=18, zorder=3)
    ax.set_xscale("symlog", linthresh=1.0, linscale=0.6)
    ax.set_xlim(-0.05, max(max_t, 1.0) * 1.5)
    ax.set_xlabel("Cascade time (s, symmetric log scale)")
    ax.set_ylabel("Cumulative load shed (MW)")
    ax.grid(alpha=0.25, lw=0.5)
    for i, event in enumerate(trip_events):
        label = "+".join(labels[pos] for pos in event["tripped_branches"])
        y = event["cumulative_load_shed_mw"]
        ax.annotate(
            f"t={event['time_s']:.0f} s: {label}",
            xy=(event["time_s"], y),
            xytext=(6, -16 if i % 2 == 0 else 12),
            textcoords="offset points",
            fontsize=7.3,
            arrowprops={"arrowstyle": "->", "lw": 0.6, "color": "#555555"},
        )
    ax.set_title(
        f"Cascade example: outages {pair_label(pair, labels)} at 110% peak load\n"
        f"Final load shed {result['load_shed_mw']:.1f} MW, "
        f"{result['n_islands']} islands, {len(result['tripped_branches'])} extra line trips"
    )
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    case = network.parse_matpower(data.load_matpower_text())
    labels = branch_labels()
    config = cascade.DEFAULT_CASCADE_CONFIG
    levels = {
        "annual_peak": 1.0,
        "stressed_110pct": 1.10,
    }
    all_rows = {}
    summary = {}
    worst_info = {}
    for level, scale in levels.items():
        result = run_level(case, labels, level, scale, config)
        all_rows[level] = result
        n1_sorted = sorted(result["n1"], key=lambda r: (-r["load_shed_mw"], r["outage"]))
        n2_sorted = sorted(result["n2"], key=lambda r: (-r["load_shed_mw"], r["outage"]))
        n1_worst = n1_sorted[0]
        n2_worst = n2_sorted[0]
        worst_info[level] = {
            "outage": n2_worst["outage"],
            "load_shed_mw": n2_worst["load_shed_mw"],
            "load_shed_fraction": n2_worst["load_shed_fraction"],
            "n_tripped_extra": n2_worst["n_tripped_extra"],
            "cascade_time_s": n2_worst["cascade_time_s"],
            "tripped_branches": n2_worst["tripped_branches"],
        }
        summary[level] = {
            "load_scale": scale,
            "total_load_mw": result["operation"]["load_by_bus_mw"]
            and sum(result["operation"]["load_by_bus_mw"].values()),
            "base_shed_mw": result["operation"]["base_shed_mw"],
            "base_linear_cost": result["operation"]["dispatch"]["linear_generation_cost"],
            "n1_count": len(result["n1"]),
            "n1_with_load_shed": sum(1 for r in result["n1"] if r["load_shed_mw"] > 1e-6),
            "n1_max_load_shed_mw": n1_worst["load_shed_mw"],
            "n1_median_load_shed_mw": float(
                np.median([r["load_shed_mw"] for r in result["n1"]])
            ),
            "n2_count": len(result["n2"]),
            "n2_with_load_shed": sum(1 for r in result["n2"] if r["load_shed_mw"] > 1e-6),
            "n2_max_load_shed_mw": n2_worst["load_shed_mw"],
            "n2_max_load_shed_fraction": n2_worst["load_shed_fraction"],
            "n2_median_load_shed_mw": float(
                np.median([r["load_shed_mw"] for r in result["n2"]])
            ),
            "worst_pair": worst_info[level]["outage"],
            "worst_pair_labels": pair_label(worst_info[level]["outage"], labels),
            "worst_pair_extra_tripped": worst_info[level]["tripped_branches"],
            "conservation_max_mw": max(
                max(r["conservation_max_mw"] for r in result["n1"]),
                max(r["conservation_max_mw"] for r in result["n2"]),
            ),
            "all_stable": all(r["stable"] for r in result["n1"] + result["n2"]),
        }
        for kind, rows in (("n1", result["n1"]), ("n2", result["n2"])):
            path = RESULTS_DIR / f"cascade_{kind}.csv"
            out_rows = csv_rows(case, level, scale, rows, labels)
            fields = list(out_rows[0].keys())
            if level == "annual_peak":
                with path.open("w", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(out_rows)
            else:
                with path.open("a", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writerows(out_rows)

    # Worst-pairs table: top 15 for each load level.
    worst_rows = []
    for level in levels:
        sorted_rows = sorted(
            all_rows[level]["n2"],
            key=lambda r: (-r["load_shed_mw"], r["outage"]),
        )
        for rank, row in enumerate(sorted_rows[:15], start=1):
            worst_rows.append(
                {
                    "load_level": level,
                    "rank": rank,
                    "outage_branch_ids": pair_label(row["outage"], labels),
                    "outage_positions": ";".join(str(pos) for pos in row["outage"]),
                    "load_shed_mw": round(row["load_shed_mw"], 4),
                    "load_shed_fraction": round(row["load_shed_fraction"], 6),
                    "n_tripped_extra": row["n_tripped_extra"],
                    "tripped_branch_ids": ";".join(labels[pos] for pos in row["tripped_branches"]),
                    "cascade_time_s": round(row["cascade_time_s"], 3),
                    "n_islands": row["n_islands"],
                }
            )
    with (RESULTS_DIR / "cascade_worst_pairs.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=list(worst_rows[0].keys()))
        writer.writeheader()
        writer.writerows(worst_rows)

    example_pair = worst_info["stressed_110pct"]["outage"]
    example_result = cascade.simulate_cascade(
        case,
        generation_by_bus_mw=all_rows["stressed_110pct"]["operation"]["generation_by_bus_mw"],
        load_by_bus_mw=all_rows["stressed_110pct"]["operation"]["load_by_bus_mw"],
        outaged_branches=example_pair,
        config=config,
    )
    (RESULTS_DIR / "cascade_example.json").write_text(
        json.dumps(example_result, indent=2), encoding="utf-8"
    )

    results = {
        "rule": {
            "description": (
                "A branch above rate_a starts an overload timer; it trips after "
                "900 s when between rate_a and rate_b, after 60 s when between "
                "rate_b and rate_c, and after 1 s when above rate_c. Branch "
                "above rate_a only is not tripped instantly."
            ),
            "continuous_s": config.above_continuous_s,
            "long_time_emergency_s": config.above_long_time_s,
            "short_time_emergency_s": config.above_short_time_s,
            "island_policy": (
                "each island is balanced separately: shed load proportionally "
                "if demand exceeds generation, otherwise trip generation "
                "proportionally; no operator redispatch"
            ),
            "modelling_choice": True,
        },
        "levels": summary,
        "worst_pairs_top15": worst_rows,
        "example_scenario": {
            "load_level": "stressed_110pct",
            "outage_positions": list(example_pair),
            "outage_branch_ids": pair_label(example_pair, labels),
            "summary": {
                "load_shed_mw": example_result["load_shed_mw"],
                "n_islands": example_result["n_islands"],
                "tripped_branches": example_result["tripped_branches"],
                "conservation_max_mw": example_result["conservation_max_mw"],
            },
        },
    }
    (RESULTS_DIR / "cascade_results.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
    plot_network_map(case, labels, worst_info, DOCS_DIR / "img" / "network_map_worst_n2.png")
    plot_cascade_example(
        example_result,
        labels,
        example_pair,
        DOCS_DIR / "img" / "cascade_example.png",
    )
    for level, row in summary.items():
        print(
            f"{level}: N-1 max shed {row['n1_max_load_shed_mw']:.1f} MW "
            f"({row['n1_with_load_shed']} of {row['n1_count']} with shed); "
            f"N-2 max shed {row['n2_max_load_shed_mw']:.1f} MW "
            f"({row['n2_with_load_shed']} of {row['n2_count']} with shed); "
            f"worst {row['worst_pair_labels']}; conservation <= "
            f"{row['conservation_max_mw']:.2e} MW"
        )


if __name__ == "__main__":
    main()
