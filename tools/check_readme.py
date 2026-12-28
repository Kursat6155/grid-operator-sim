#!/usr/bin/env python3
"""Verify documented tables and headline numbers against results/*.

Reads README.md and every page in docs/ and compares marked tables and headline
values with the generated files in results/. Run from the repository root.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
DOCS = ROOT / "docs"
README = ROOT / "README.md"


def parse_marked_table(text: str, marker: str) -> list[list[str]]:
    if marker not in text:
        raise AssertionError(f"marker not found: {marker}")
    after = text.split(marker, 1)[1]
    lines = []
    started = False
    for line in after.splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            lines.append(stripped)
            started = True
        elif started:
            break
    if len(lines) < 3:
        raise AssertionError(f"table after {marker} is missing or too short")
    rows = []
    for line in lines:
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        rows.append(cells)
    return rows


def assert_table(text: str, marker: str, expected: list[list[str]]) -> None:
    actual = parse_marked_table(text, marker)
    if actual != expected:
        for i in range(max(len(actual), len(expected))):
            a = actual[i] if i < len(actual) else "<missing>"
            e = expected[i] if i < len(expected) else "<missing>"
            if a != e:
                raise AssertionError(
                    f"table {marker} row {i} differs:\n  doc:    {a}\n  result: {e}"
                )
        raise AssertionError(f"table {marker} shape differs")


def load_csv(name: str) -> list[dict[str, str]]:
    with (RESULTS / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_json(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def frequency_run_by_name() -> dict[str, dict[str, str]]:
    return {row["run"]: row for row in load_csv("frequency_runs.csv")}


def expected_frequency_runs() -> list[list[str]]:
    rows = [
        [
            "Run",
            "Account",
            "Delivery",
            "MAE (Hz)",
            "First nadir (Hz)",
            "Nadir time (s)",
            "Minimum (Hz)",
            "Minimum time (s)",
            "Time to 48.8 Hz (s)",
            "End (Hz)",
        ]
    ]
    for r in load_csv("frequency_runs.csv"):
        t48 = "no" if r["time_to_48_8_s"] == "" else f"{float(r['time_to_48_8_s']):.2f}"
        rows.append(
            [
                r["run"],
                r["account"],
                r["delivery"],
                f"{float(r['mae_hz']):.4f}",
                f"{float(r['first_nadir_hz']):.4f}",
                f"{float(r['first_nadir_time_s']):.1f}",
                f"{float(r['minimum_hz']):.4f}",
                f"{float(r['minimum_time_s']):.2f}",
                t48,
                f"{float(r['end_hz']):.4f}",
            ]
        )
    return rows


def expected_inertia_sweep() -> list[list[str]]:
    rows = load_csv("frequency_inertia_sweep.csv")
    by_inertia: dict[float, dict[str, dict[str, str]]] = {}
    for row in rows:
        by_inertia.setdefault(float(row["inertia_gva_s"]), {})[row["case"]] = row
    out = [
        [
            "Inertia (GVA.s)",
            "Minimum with second loss (Hz)",
            "Minimum without second loss (Hz)",
            "Below 48.8 Hz (with / without)",
        ]
    ]
    for inertia in sorted(by_inertia):
        with_row = by_inertia[inertia]["with_later_losses"]
        without_row = by_inertia[inertia]["without_later_losses"]
        below = (
            ("yes" if with_row["below_48_8"] == "True" else "no")
            + " / "
            + ("yes" if without_row["below_48_8"] == "True" else "no")
        )
        out.append(
            [
                f"{inertia:g}",
                f"{float(with_row['minimum_hz']):.3f}",
                f"{float(without_row['minimum_hz']):.3f}",
                below,
            ]
        )
    return out


def expected_frequency_rocof() -> list[list[str]]:
    out = [
        [
            "Inertia (GVA.s)",
            "500 ms average RoCoF (Hz/s)",
            "RoCoF block trips",
            "Minimum (Hz)",
            "Below 48.8 Hz",
        ]
    ]
    for r in load_csv("frequency_rocof_experiment.csv"):
        out.append(
            [
                f"{float(r['inertia_gva_s']):g}",
                f"{float(r['average_rocof_hz_per_s']):.4f}",
                "yes" if r["rocof_block_trips"] == "True" else "no",
                f"{float(r['minimum_hz']):.3f}",
                "yes" if r["below_48_8"] == "True" else "no",
            ]
        )
    return out


def expected_hand_example() -> list[list[str]]:
    hand = load_json("adequacy_results.json")["two_unit_hand_example"]
    load_mw = float(hand["load_mw"])
    out = [
        [
            "Available capacity (MW)",
            "Probability",
            "Deficit at 120 MW (MW)",
            "Expected unserved (MWh/h)",
        ]
    ]
    for row in hand["outage_table"]:
        probability = float(row["probability"])
        available = float(row["available_mw"])
        deficit = max(load_mw - available, 0.0)
        out.append(
            [
                f"{available:.0f}",
                f"{probability:.2f}",
                f"{deficit:.0f}",
                f"{probability * deficit:.2f}",
            ]
        )
    return out


def expected_adequacy_results() -> list[list[str]]:
    data = load_json("adequacy_results.json")
    exact = data["exact"]
    mc = data["sequential_monte_carlo"]
    pub = data["published_reference"]
    return [
        ["Metric", "Exact", "Sequential Monte Carlo mean", "95% CI", "Published"],
        [
            "LOLE (h/yr)",
            f"{exact['lole_hours_per_year']:.4f}",
            f"{mc['lole_mean_h']:.3f}",
            f"[{mc['lole_ci_low_h']:.3f}, {mc['lole_ci_high_h']:.3f}]",
            f"{pub['lole_h_per_year']:.3f}",
        ],
        [
            "EENS (MWh/yr)",
            f"{exact['eens_mwh_per_year']:.1f}",
            f"{mc['eens_mean_mwh']:.1f}",
            f"[{mc['eens_ci_low_mwh']:.1f}, {mc['eens_ci_high_mwh']:.1f}]",
            f"{pub['eens_mwh_per_year']:.0f}",
        ],
    ]


def expected_network_validation() -> list[list[str]]:
    data = load_json("network_results.json")
    ac = data["validation"]["ac"]
    dc = data["validation"]["dc_vs_ac"]
    return [
        ["Metric", "Value"],
        ["AC Newton iterations", str(ac["iterations"])],
        ["AC total loss (MW)", f"{ac['total_loss_mw']:.2f}"],
        ["DC versus AC median absolute error (MW)", f"{dc['median_abs_error_mw']:.2f}"],
        ["DC versus AC maximum absolute error (MW)", f"{dc['max_abs_error_mw']:.2f}"],
        ["Median error (share of rating)", f"{dc['median_abs_error_pct_rating']:.2f}%"],
        ["Maximum error (share of rating)", f"{dc['max_abs_error_pct_rating']:.2f}%"],
    ]


def expected_dispatch() -> list[list[str]]:
    data = load_json("network_results.json")["dispatch"]
    labels = [("annual_peak", "Annual peak (100%)"), ("stressed_110pct", "Stressed (110%)")]
    rows = [
        [
            "Case",
            "Load (MW)",
            "Shed (MW)",
            "Linear generation cost (USD/h)",
            "Maximum branch loading (%)",
        ]
    ]
    for key, label in labels:
        row = data[key]
        rows.append(
            [
                label,
                f"{row['total_load_mw']:.0f}",
                f"{row['total_shed_mw']:.2f}",
                f"{row['linear_generation_cost']:.1f}",
                f"{row['max_branch_loading_pct']:.1f}",
            ]
        )
    return rows


def expected_cascade_summary() -> list[list[str]]:
    data = load_json("cascade_results.json")["levels"]
    labels = [("annual_peak", "Annual peak"), ("stressed_110pct", "Stressed 110%")]
    rows = [
        [
            "Load level",
            "N-1 cases",
            "N-1 with shed",
            "N-1 max shed (MW)",
            "N-2 cases",
            "N-2 with shed",
            "N-2 max shed (MW)",
            "Worst pair",
            "Extra trips",
            "Conservation max (MW)",
        ]
    ]
    for key, label in labels:
        row = data[key]
        rows.append(
            [
                label,
                str(row["n1_count"]),
                str(row["n1_with_load_shed"]),
                f"{row['n1_max_load_shed_mw']:.1f}",
                str(row["n2_count"]),
                str(row["n2_with_load_shed"]),
                f"{row['n2_max_load_shed_mw']:.1f}",
                row["worst_pair_labels"],
                str(len(row["worst_pair_extra_tripped"])),
                f"{row['conservation_max_mw']:.2e}",
            ]
        )
    return rows


def expected_worst_pairs(limit: int = 8) -> list[list[str]]:
    level_labels = {"annual_peak": "Annual peak", "stressed_110pct": "Stressed 110%"}
    rows = [
        [
            "Load level",
            "Rank",
            "Outage pair",
            "Load shed (MW)",
            "Load shed share (%)",
            "Extra trips",
            "Extra trip branches",
            "Cascade time (s)",
            "Islands",
        ]
    ]
    for r in load_csv("cascade_worst_pairs.csv"):
        if int(r["rank"]) > limit:
            continue
        rows.append(
            [
                level_labels.get(r["load_level"], r["load_level"]),
                r["rank"],
                r["outage_branch_ids"],
                f"{float(r['load_shed_mw']):.1f}",
                f"{100.0 * float(r['load_shed_fraction']):.2f}%",
                r["n_tripped_extra"],
                r["tripped_branch_ids"].replace(";", ", "),
                f"{float(r['cascade_time_s']):.1f}",
                r["n_islands"],
            ]
        )
    return rows


def expected_event_queue_example() -> list[list[str]]:
    data = load_json("des_results.json")["event_queue_hand_example"]["order"]
    rows = [["Order", "Time (h)", "Priority", "Event"]]
    for idx, event in enumerate(data, start=1):
        rows.append(
            [
                str(idx),
                f"{float(event['time_h']):.2f}",
                str(event["priority"]),
                event["kind"],
            ]
        )
    return rows


def expected_crew_hand_example() -> list[list[str]]:
    data = load_json("des_results.json")["crew_hand_example"]["results"]
    rows = [["Queue rule", "Branch", "Start (h)", "Completion (h)", "Wait (h)"]]
    for rule in ("fcfs", "largest_relief"):
        for item in data[rule]["assignments"]:
            rows.append(
                [
                    rule.replace("_", " "),
                    item["branch"],
                    f"{float(item['start_h']):.1f}",
                    f"{float(item['completion_h']):.1f}",
                    f"{float(item['wait_h']):.1f}",
                ]
            )
    return rows


def expected_redispatch_hand_example() -> list[list[str]]:
    data = load_json("des_results.json")["redispatch_hand_example"]
    rows = [
        [
            "Step",
            "Pg 1 (MW)",
            "Pg 2 (MW)",
            "Line flow (MW)",
            "Shed (MW)",
        ],
        [
            "Base, two lines",
            f"{float(data['base']['pg_mw'][0]):.1f}",
            f"{float(data['base']['pg_mw'][1]):.1f}",
            f"{float(data['base']['line_flows_mw'][0]):.1f} each",
            f"{float(data['base']['shed_mw']):.1f}",
        ],
        [
            "Corrective at 60 s, relaxed to rateB",
            f"{float(data['corrective_step']['pg_mw'][0]):.2f}",
            f"{float(data['corrective_step']['pg_mw'][1]):.2f}",
            f"{float(data['corrective_step']['flow_mw']):.1f}",
            f"{float(data['corrective_step']['shed_mw']):.2f}",
        ],
        [
            "Redispatch at 300 s, target rateA",
            f"{float(data['redispatch_step']['pg_mw'][0]):.1f}",
            f"{float(data['redispatch_step']['pg_mw'][1]):.1f}",
            f"{float(data['redispatch_step']['flow_mw']):.1f}",
            f"{float(data['redispatch_step']['shed_mw']):.2f}",
        ],
    ]
    return rows


def expected_des_adequacy() -> list[list[str]]:
    data = load_json("des_results.json")["adequacy_check"]
    exact = data["exact"]
    eens = data["des"]["eens_mwh_per_year"]
    lole = data["des"]["loss_of_load_hours_per_year"]
    rows = [
        [
            "Metric",
            "Exact",
            "DES mean",
            "95% CI",
            "Years",
            "CI contains exact",
        ],
        [
            "EENS (MWh/yr)",
            f"{exact['eens_mwh_per_year']:.1f}",
            f"{eens['mean']:.1f}",
            f"[{eens['ci_low']:.1f}, {eens['ci_high']:.1f}]",
            str(data["years"]),
            "yes" if data["ci_contains_exact"] else "no",
        ],
        [
            "Loss-of-load hours (h/yr)",
            f"{exact['lole_hours_per_year']:.4f}",
            f"{lole['mean']:.4f}",
            f"[{lole['ci_low']:.4f}, {lole['ci_high']:.4f}]",
            str(data["years"]),
            "yes"
            if lole["ci_low"] <= exact["lole_hours_per_year"] <= lole["ci_high"]
            else "no",
        ],
    ]
    return rows


def _mean_ci(metric: dict, scale: float = 1.0, decimals: int = 1) -> str:
    return (
        f"{metric['mean'] / scale:.{decimals}f} "
        f"[{metric['ci_low'] / scale:.{decimals}f}, "
        f"{metric['ci_high'] / scale:.{decimals}f}]"
    )


def expected_des_ordinary() -> list[list[str]]:
    data = load_json("des_results.json")["ordinary"]["by_operator"]
    rows = [
        [
            "Operator",
            "EENS (MWh/yr)",
            "Generation cost (M USD/yr)",
            "Cascades (per yr)",
            "Largest event (MW)",
        ]
    ]
    for op in ("O0", "O1", "O2"):
        block = data[op]
        rows.append(
            [
                op,
                _mean_ci(block["eens_mwh"]),
                _mean_ci(block["generation_cost_usd"], 1e6, 2),
                f"{block['n_cascades']['mean']:.2f}",
                f"{block['largest_event_shed_mw']['mean']:.1f}",
            ]
        )
    return rows


def expected_des_storm() -> list[list[str]]:
    data = load_json("des_results.json")["storm"]
    rows = [
        [
            "Multiplier",
            "Operator",
            "EENS (MWh/week)",
            "Generation cost (M USD/week)",
            "Cascades (per week)",
            "Largest event (MW)",
        ]
    ]
    for multiplier in ("20", "50", "100"):
        for op in ("O0", "O1", "O2"):
            block = data[multiplier]["by_operator"][op]
            rows.append(
                [
                    multiplier + "x",
                    op,
                    _mean_ci(block["eens_mwh"]),
                    _mean_ci(block["generation_cost_usd"], 1e6, 2),
                    f"{block['n_cascades']['mean']:.2f}",
                    f"{block['largest_event_shed_mw']['mean']:.1f}",
                ]
            )
    return rows


def expected_des_paired() -> list[list[str]]:
    data = load_json("des_results.json")
    scenarios = [("Ordinary", data["ordinary"])]
    for multiplier in ("20", "50", "100"):
        scenarios.append((f"Storm {multiplier}x", data["storm"][multiplier]))
    rows = [
        [
            "Scenario",
            "Pair",
            "EENS difference (MWh)",
            "Cost difference (M USD)",
            "Cascade difference",
            "Largest event difference (MW)",
        ]
    ]
    for label, scenario in scenarios:
        for pair in ("O1-O0", "O2-O1", "O2-O0"):
            block = scenario["paired_differences"][pair]
            rows.append(
                [
                    label,
                    pair,
                    _mean_ci(block["eens_mwh"]),
                    _mean_ci(block["generation_cost_usd"], 1e6, 3),
                    f"{block['n_cascades']['mean']:.2f} "
                    f"[{block['n_cascades']['ci_low']:.2f}, "
                    f"{block['n_cascades']['ci_high']:.2f}]",
                    _mean_ci(block["largest_event_shed_mw"]),
                ]
            )
    return rows


def expected_des_crew() -> list[list[str]]:
    data = load_json("des_results.json")["crew_sensitivity"]["storm_50"]
    rows = [
        [
            "Queue rule",
            "Crews",
            "EENS (MWh/week)",
            "Generation cost (M USD/week)",
            "Max queue",
            "Total wait (h)",
        ]
    ]
    for rule in ("fcfs", "largest_relief"):
        for entry in sorted(
            [item for item in data if item["queue_rule"] == rule],
            key=lambda item: int(item["n_crews"]),
        ):
            rows.append(
                [
                    rule.replace("_", " "),
                    str(entry["n_crews"]),
                    _mean_ci(entry["eens_mwh"]),
                    _mean_ci(entry["generation_cost_usd"], 1e6, 2),
                    f"{entry['crew_max_queue']['mean']:.2f}",
                    f"{entry['crew_total_wait_h']['mean']:.1f}",
                ]
            )
    return rows


def expected_des_ramp() -> list[list[str]]:
    data = load_json("des_results.json")["ramp_sensitivity"]["storm_50"]
    rows = [
        [
            "Operator",
            "Ramp fraction",
            "EENS (MWh/week)",
            "Generation cost (M USD/week)",
            "Cascades (per week)",
        ]
    ]
    for op in ("O1", "O2"):
        for entry in sorted(
            [item for item in data if item["operator"] == op],
            key=lambda item: float(item["ramp_fraction_per_hour"]),
        ):
            rows.append(
                [
                    op,
                    f"{float(entry['ramp_fraction_per_hour']):g}",
                    _mean_ci(entry["eens_mwh"]),
                    _mean_ci(entry["generation_cost_usd"], 1e6, 2),
                    f"{entry['n_cascades']['mean']:.2f}",
                ]
            )
    return rows


def expected_des_decomposition() -> list[list[str]]:
    data = load_json("des_results.json")["ordinary_eens_decomposition"]["operator_results"]
    rows = [
        [
            "Operator",
            "Total EENS (MWh/yr)",
            "Generation shortage (MWh/yr)",
            "Network-related (MWh/yr)",
        ]
    ]
    for op in ("O1", "O2"):
        block = data[op]
        rows.append(
            [
                op,
                _mean_ci(block["total_eens_mwh_per_year"]),
                _mean_ci(block["generation_shortage_mwh_per_year"]),
                _mean_ci(block["network_related_mwh_per_year"]),
            ]
        )
    return rows


def expected_des_overload() -> list[list[str]]:
    data = load_json("des_results.json")["overload_reenergise_sensitivity"]
    rows = [
        [
            "Re-energise setting",
            "Seeds",
            "EENS (MWh/yr)",
            "Cascades (per yr)",
            "Overload trips",
            "Trips to crew",
        ]
    ]
    for entry in data:
        rows.append(
            [
                entry["label"],
                str(entry["n"]),
                _mean_ci(entry["eens_mwh"]),
                f"{entry['n_cascades']['mean']:.2f}",
                f"{entry['n_overload_trips']['mean']:.2f}",
                f"{entry['n_overload_to_crew']['mean']:.2f}",
            ]
        )
    return rows


def expected_des_n1() -> list[list[str]]:
    data = load_json("des_results.json")
    rows = [["Scenario", "O0 (h)", "O1 (h)", "O2 (h)"]]

    def entry(summary: dict) -> list[str]:
        return [
            f"{summary['by_operator'][op]['n1_unmet_hours']['mean']:.1f}"
            for op in ("O0", "O1", "O2")
        ]

    rows.append(["Ordinary year (per yr)", *entry(data["ordinary"])])
    for multiplier in ("20", "50", "100"):
        rows.append(
            [f"Storm {multiplier}x (per week)", *entry(data["storm"][multiplier])]
        )
    return rows


VOLTAGE_MEASURE_LABELS = {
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


def expected_voltage_measures() -> list[list[str]]:
    data = load_json("voltage_results.json")["measures"]
    rows = [["Measure", "First trip (s)", "MW lost", "Maximum voltage (kV)"]]
    for key, label in VOLTAGE_MEASURE_LABELS.items():
        row = data[key]
        first = "none" if row["first_trip_time_s"] is None else f"{row['first_trip_time_s']:.1f}"
        rows.append(
            [
                label,
                first,
                f"{row['mw_lost']:.1f}",
                f"{row['max_kv']:.2f}",
            ]
        )
    return rows


def expected_voltage_latest() -> list[list[str]]:
    data = load_json("voltage_results.json")["latest_manual_command"]
    rows = [
        [
            "Manual steps issued",
            "Latest command time (s)",
            "Voltage at command (kV)",
            "First trip (s)",
            "MW lost",
        ]
    ]
    for steps in ("1", "2", "4"):
        row = data[steps]
        rows.append(
            [
                steps,
                f"{row['latest_time_s']:.1f}",
                f"{row['voltage_at_command_kv']:.1f}",
                f"{row['first_trip_time_s']:.1f}",
                f"{row['mw_lost']:.1f}",
            ]
        )
    return rows


def expected_voltage_robustness() -> list[list[str]]:
    data = load_json("voltage_results.json")["robustness"]
    rows = [
        [
            "Measure",
            "Cascade share (%)",
            "Lose everything share (%)",
            "Cases worse than no action",
        ]
    ]
    for key, label in VOLTAGE_MEASURE_LABELS.items():
        row = data["measures"][key]
        rows.append(
            [
                label,
                f"{100.0 * row['cascade_share']:.1f}%",
                f"{100.0 * row['lose_everything_share']:.1f}%",
                str(row["worse_than_none_cases"]),
            ]
        )
    return rows


def expected_des_money() -> list[list[str]]:
    data = load_json("des_results.json")["money"]
    ordinary = data["ordinary"]
    cost = ordinary["n1_extra_cost_usd_per_year"]
    avoided = ordinary["avoided_eens_mwh_per_year"]
    implied = ordinary["implied_cost_per_avoided_mwh"]
    rows = [
        ["Metric", "Value", "95% interval"],
        [
            "N-1 extra cost (million USD/yr)",
            f"{cost['mean'] / 1e6:.3f}",
            f"[{cost['ci_low'] / 1e6:.3f}, {cost['ci_high'] / 1e6:.3f}]",
        ],
        [
            "Avoided EENS (MWh/yr)",
            f"{avoided['mean']:.1f}",
            f"[{avoided['ci_low']:.1f}, {avoided['ci_high']:.1f}]",
        ],
        [
            "Implied cost per avoided MWh (USD/MWh)",
            f"{implied['point_usd_per_avoided_mwh']:.0f}",
            f"[{implied['ci_low_usd_per_mwh']:.0f}, {implied['ci_high_usd_per_mwh']:.0f}]",
        ],
    ]
    for multiplier in ("20", "50", "100"):
        block = data["storm_break_even"][multiplier]["break_even_storm_weeks_per_year"]
        rows.append(
            [
                f"Break-even storm weeks/yr, {multiplier}x",
                f"{block['point']:.2f}",
                f"[{block['ci_low']:.2f}, {block['ci_high']:.2f}]",
            ]
        )
    return rows


def check_marked_tables() -> None:
    readme_text = README.read_text(encoding="utf-8")
    doc0 = (DOCS / "00_basics.md").read_text(encoding="utf-8")
    doc1 = (DOCS / "01_frequency.md").read_text(encoding="utf-8")
    doc2 = (DOCS / "02_adequacy.md").read_text(encoding="utf-8")
    doc3 = (DOCS / "03_network_and_cascades.md").read_text(encoding="utf-8")
    doc4 = (DOCS / "04_operating_the_grid.md").read_text(encoding="utf-8")
    doc_voltage = (DOCS / "06_voltage_and_28_april.md").read_text(encoding="utf-8")
    doc_data = (DOCS / "data.md").read_text(encoding="utf-8")
    doc_api = (DOCS / "api.md").read_text(encoding="utf-8")
    assert "## Exercises" in doc0
    assert "## Exercises" in doc1
    assert "## Exercises" in doc2
    assert "## Exercises" in doc3
    assert "## Exercises" in doc4
    assert "## Exercises" in doc_voltage
    assert "API" in doc_api or "api" in doc_api
    assert "NESO" in doc_data
    assert_table(doc1, "<!-- table:frequency_runs -->", expected_frequency_runs())
    assert_table(doc1, "<!-- table:inertia_sweep -->", expected_inertia_sweep())
    assert_table(doc1, "<!-- table:frequency_rocof -->", expected_frequency_rocof())
    assert_table(doc2, "<!-- table:hand_example -->", expected_hand_example())
    assert_table(doc2, "<!-- table:adequacy_results -->", expected_adequacy_results())
    assert_table(doc3, "<!-- table:network_validation -->", expected_network_validation())
    assert_table(doc3, "<!-- table:dispatch -->", expected_dispatch())
    assert_table(doc3, "<!-- table:cascade_summary -->", expected_cascade_summary())
    assert_table(doc3, "<!-- table:worst_pairs -->", expected_worst_pairs())
    assert_table(doc4, "<!-- table:event_queue_example -->", expected_event_queue_example())
    assert_table(doc4, "<!-- table:crew_hand_example -->", expected_crew_hand_example())
    assert_table(
        doc4,
        "<!-- table:redispatch_hand_example -->",
        expected_redispatch_hand_example(),
    )
    assert_table(doc4, "<!-- table:des_adequacy -->", expected_des_adequacy())
    assert_table(doc4, "<!-- table:des_ordinary -->", expected_des_ordinary())
    assert_table(doc4, "<!-- table:des_decomposition -->", expected_des_decomposition())
    assert_table(doc4, "<!-- table:des_paired -->", expected_des_paired())
    assert_table(doc4, "<!-- table:des_storm -->", expected_des_storm())
    assert_table(doc4, "<!-- table:des_n1 -->", expected_des_n1())
    assert_table(doc4, "<!-- table:des_overload -->", expected_des_overload())
    assert_table(doc4, "<!-- table:des_crew -->", expected_des_crew())
    assert_table(doc4, "<!-- table:des_ramp -->", expected_des_ramp())
    assert_table(doc4, "<!-- table:des_money -->", expected_des_money())
    assert_table(doc_voltage, "<!-- table:voltage_measures -->", expected_voltage_measures())
    assert_table(doc_voltage, "<!-- table:voltage_latest -->", expected_voltage_latest())
    assert_table(
        doc_voltage,
        "<!-- table:voltage_robustness -->",
        expected_voltage_robustness(),
    )
    # The README landing page intentionally has no long table.
    assert "<!-- table:" not in readme_text


def check_headline_numbers() -> None:
    readme = " ".join(README.read_text(encoding="utf-8").split())
    doc0 = " ".join((DOCS / "00_basics.md").read_text(encoding="utf-8").split())
    doc1 = " ".join((DOCS / "01_frequency.md").read_text(encoding="utf-8").split())
    doc2 = " ".join((DOCS / "02_adequacy.md").read_text(encoding="utf-8").split())
    doc3 = " ".join((DOCS / "03_network_and_cascades.md").read_text(encoding="utf-8").split())
    doc4 = " ".join((DOCS / "04_operating_the_grid.md").read_text(encoding="utf-8").split())
    doc_voltage = " ".join(
        (DOCS / "06_voltage_and_28_april.md").read_text(encoding="utf-8").split()
    )
    doc_data = " ".join((DOCS / "data.md").read_text(encoding="utf-8").split())
    doc_api = " ".join((DOCS / "api.md").read_text(encoding="utf-8").split())

    freq = load_json("frequency_results.json")
    adeq = load_json("adequacy_results.json")
    net = load_json("network_results.json")
    casc = load_json("cascade_results.json")
    desr = load_json("des_results.json")
    checks = [
        (readme, "49.17 Hz", "README frequency headline"),
        (readme, "1176.3", "README adequacy headline"),
        (readme, "1.46", "README network headline"),
        (readme, "0.923 million", "README operation headline"),
        (readme, "1 of 38", "README cascade N-1 headline"),
        (readme, "77 of 703", "README cascade N-2 headline"),
        (readme, "1,023 MW", "README cascade worst pair headline"),
        (readme, "1,651 of the 1,807", "README operation decomposition headline"),
        (readme, "380 MW", "README frequency missing losses"),
        (readme, "not a claim to be the first or the only", "README priority wording"),
        (doc1, "as delivered", "as-delivered label"),
        (doc1, "as held", "as-held label"),
        (doc1, "2.0", "dynamic lag"),
        (doc1, "0.5", "enhanced lag"),
        (doc1, f"{freq['calibration']['best']['rmse_hz']:.3f}", "calibration RMSE"),
        (doc1, "1, 2, 4, 6, 8, 10, 12, 15, 20", "dynamic lag grid"),
        (doc1, "0.5, 1, 2, 3, 4, 6", "enhanced lag grid"),
        (doc1, "1087/1022", "July service scaling assumption"),
        (doc1, "partly circular", "operator inputs circularity"),
        (doc1, "never reaches 48.8 Hz", "timeline never reaches threshold"),
        (doc1, "268 MW", "extra response 180 s"),
        (doc1, "32 MW", "extra response 85 s"),
        (doc1, "0.212 Hz", "timeline delivered MAE"),
        (doc1, "0.0495 Hz", "operator delivered MAE"),
        (doc1, "172.2 GVA.s", "RoCoF inertia threshold"),
        (doc1, "380 MW", "missing inferred losses"),
        (doc1, "Revision", "revision disclosure"),
        (doc1, "deceptively good", "revision disclosure wording"),
        (doc1, "not an untouched hold-out", "hold-out status after revision"),
        (doc1, "boundary", "calibration grid boundary note"),
        (doc1, "49.6 Hz", "fast static trigger"),
        (doc1, "49.7 Hz", "slow static trigger"),
        (doc0, "2E", "frequency equation"),
        (doc0, "0.119", "initial slope worked example"),
        (doc0, "0.364", "steady-state droop worked example"),
        (doc0, "0.28", "two-unit LOLP worked example"),
        (doc0, "11.6", "two-unit EENS worked example"),
        (doc0, "57.14", "three-bus DC flow worked example"),
        (doc2, "9.3942", "exact LOLE"),
        (doc2, "1176.3", "exact EENS"),
        (doc2, "3180", "capacity states"),
        (doc2, "2850", "peak load"),
        (doc2, "8736", "load hours"),
        (doc2, "2000", "Monte Carlo years"),
        (doc2, "seed 20190809", "Monte Carlo seed"),
        (doc2, "11.6", "hand EENS"),
        (doc2, "0.28", "hand LOLP"),
        (doc2, "independent", "Monte Carlo independence limitation"),
        (doc3, "57.14", "three-bus DC hand flow"),
        (doc3, "42.86", "three-bus DC hand flow"),
        (doc3, "7.14", "three-bus DC hand flow"),
        (doc3, "900 s", "overload rule long time"),
        (doc3, "60 s", "overload rule short time"),
        (doc3, "1 s", "overload rule above rate_c"),
        (doc3, "modelling choice", "cascade rule caveat"),
        (doc3, "not geographic", "schematic caveat"),
        (doc3, "HiGHS", "HiGHS mention"),
        (doc3, "1023", "peak worst load shed"),
        (doc3, "1255.9", "stressed worst load shed"),
        (doc3, "conservation", "conservation check"),
        (doc3, "VOLL", "value of lost load"),
        (doc4, "discrete-event", "DES description"),
        (doc4, "first come first served", "FCFS rule"),
        (doc4, "largest overload/shed relief first", "priority rule"),
        (doc4, "1.0 h", "crew travel assumption"),
        (doc4, "10,000 USD/MWh", "VOLL"),
        (doc4, "2.6", "LODF precision text"),
        (doc4, "300", "adequacy check years"),
        (doc4, "1,204.9", "DES adequacy mean"),
        (doc4, "1,000 USD/MWh", "soft N-1 slack penalty"),
        (doc4, "0.25 h", "overload re-energisation sensitivity"),
        (doc4, "re-energised after a fixed 1.0 h", "overload re-energisation assumption"),
        (doc4, "two-step", "two-step corrective rule"),
        (doc4, "5 min", "five-minute redispatch events"),
        (doc4, "0.48 million", "ordinary O0 EENS reference"),
        (doc4, "3.06 million", "O0 full-repair EENS sensitivity"),
        (doc4, "121.36", "ordinary O1 cost"),
        (doc4, "0.923", "ordinary O2-O1 cost difference"),
        (doc4, "524.4", "storm 100x O2-O1 EENS saving"),
        (doc4, "1322.3", "crew sensitivity one crew"),
        (readme, "5.01 GW", "README voltage lost generation"),
        (readme, "56.0%", "README voltage no action share"),
        (readme, "44.6%", "README voltage early command share"),
        (readme, "1.4%", "README voltage control share"),
        (doc_voltage, "472-page", "Final Report not read disclosure"),
        (doc_voltage, "assigns no blame", "no blame statement"),
        (doc_voltage, "The player of this simulation knows what is coming", "player knowledge"),
        (doc_voltage, "chosen", "chosen thresholds disclosure"),
        (doc_voltage, "not validation", "chosen thresholds not validation"),
        (doc_voltage, "419.3", "first chosen threshold"),
        (doc_voltage, "440 kV", "protection review threshold"),
        (doc_voltage, "1.30 kV", "first group Q split"),
        (doc_voltage, "1.20 kV", "first group line split"),
        (doc_voltage, "16.1 s", "latest manual command"),
        (doc_voltage, "413.4 kV", "voltage at latest command"),
        (doc_voltage, "56.0%", "no action robustness share"),
        (doc_voltage, "1.4%", "voltage control 50% robustness share"),
        (doc_voltage, "Malborne2/iberian-blackout-pscad", "related PSCAD project"),
        (doc_voltage, "brmurray/apagon_april28", "related April 28 project"),
        (doc_voltage, "allan1821/spain-blackout-explainer", "related explainer project"),
        (doc_voltage, "slides 12, 24", "no single root cause slides"),
        (doc_voltage, "slide 19", "reactor slide reference"),
        (doc_api, "two_bus_voltage_pu", "voltage two-bus API"),
        (doc_api, "solve_voltage_pu", "voltage bisection API"),
        (doc_api, "simulate_voltage", "voltage simulation API"),
        (doc_api, "VoltageConfig", "voltage configuration API"),
        (doc_api, "robustness_configs", "voltage robustness sampling API"),
        (doc_api, "simulate_frequency", "frequency API"),
        (doc_api, "StaticBlock", "static block API"),
        (doc_api, "calibrate_lags", "calibration API"),
        (doc_api, "rocof_conditional_experiment", "RoCoF API"),
        (doc_api, "exact_adequacy", "adequacy API"),
        (doc_api, "sequential_monte_carlo", "Monte Carlo API"),
        (doc_api, "parse_matpower", "parser API"),
        (doc_api, "dc_power_flow", "DC API"),
        (doc_api, "ac_power_flow", "AC API"),
        (doc_api, "dispatch_lp", "LP API"),
        (doc_api, "simulate_cascade", "cascade API"),
        (doc_api, "EventQueue", "event queue API"),
        (doc_api, "OperatorModel", "operator API"),
        (doc_api, "CrewPool", "crew API"),
        (doc_api, "load_gb_response_services", "response services loader"),
        (doc_data, "8,736", "hours in data page"),
        (doc_data, "3,405", "capacity in data page"),
        (doc_data, "2,850", "peak load in data page"),
        (doc_data, "38", "branch count"),
        (doc_data, "601", "frequency samples"),
        (doc_data, "response-services", "response services data note"),
        (doc_data, "Supported by National Energy SO Open Data", "NESO statement"),
    ]
    for text, token, label in checks:
        if token not in text:
            raise AssertionError(f"missing checked value ({label}): {token!r}")

    # Derived consistency checks.
    assert abs(freq["calibration"]["best"]["tau_dynamic_s"] - 2.0) < 1e-9
    assert abs(freq["calibration"]["best"]["tau_enhanced_s"] - 0.5) < 1e-9
    runs = frequency_run_by_name()
    assert float(runs["aug9_timeline_as_delivered"]["mae_hz"]) == 0.2122
    assert float(runs["aug9_timeline_as_delivered"]["minimum_hz"]) > 48.8
    assert float(runs["aug9_operator_inputs_as_delivered"]["mae_hz"]) < 0.06
    assert runs["aug9_operator_inputs_as_delivered"]["time_to_48_8_s"] != ""
    assert abs(adeq["exact"]["lole_hours_per_year"] - 9.39417548945476) < 1e-6
    assert abs(adeq["exact"]["eens_mwh_per_year"] - 1176.2984600448185) < 1e-6
    assert net["validation"]["ac"]["converged"] is True
    assert casc["levels"]["annual_peak"]["n2_count"] == 703
    assert casc["levels"]["stressed_110pct"]["n2_count"] == 703
    assert 0 < casc["levels"]["annual_peak"]["conservation_max_mw"] < 1e-6
    assert 0 < casc["levels"]["stressed_110pct"]["conservation_max_mw"] < 1e-6
    assert desr["lodf_validation"]["n_compared"] == 37
    assert desr["lodf_validation"]["max_abs_error_mw"] < 1e-8
    assert desr["adequacy_check"]["ci_contains_exact"] is True
    assert desr["adequacy_check"]["years"] == 300
    assert desr["ordinary"]["by_operator"]["O0"]["eens_mwh"]["mean"] > 1e5
    overload = {
        row["label"]: row["eens_mwh"]["mean"]
        for row in desr["overload_reenergise_sensitivity"]
    }
    assert overload["full repair"] > 1e6
    assert overload["0.25 h"] < overload["1 h"] < overload["4 h"] < overload["full repair"]
    assert (
        desr["ordinary"]["by_operator"]["O2"]["generation_cost_usd"]["mean"]
        > desr["ordinary"]["by_operator"]["O1"]["generation_cost_usd"]["mean"]
    )
    assert len(desr["crew_sensitivity"]["storm_50"]) == 6
    assert len(desr["ramp_sensitivity"]["storm_50"]) == 6
    assert desr["model"]["actual_seed_counts"]["ordinary_years"]["O1"] >= 40
    implied = desr["money"]["ordinary"]["implied_cost_per_avoided_mwh"]
    assert implied["point_usd_per_avoided_mwh"] > 10000.0
    assert len(desr["overload_reenergise_sensitivity"]) == 4
    assert "redispatch_hand_example" in desr
    vol = load_json("voltage_results.json")
    assert vol["measures"]["none"]["mw_lost"] == 5010.0
    assert round(vol["measures"]["none"]["max_kv"], 1) == 447.4
    assert vol["measures"]["manual_4_at_15s"]["mw_lost"] == 355.0
    assert vol["measures"]["manual_4_at_20s"]["mw_lost"] == 5010.0
    assert vol["latest_manual_command"]["1"]["latest_time_s"] == 16.1
    assert vol["robustness"]["seed"] == 2025
    assert vol["robustness"]["n_cases"] == 500
    assert vol["robustness"]["measures"]["protection_review"]["cascade_cases"] == 0
    assert all(
        row["cascade_share"] <= vol["robustness"]["measures"]["none"]["cascade_share"]
        for row in vol["robustness"]["measures"].values()
    )
    assert all(
        row["worse_than_none_cases"] == 0
        for row in vol["robustness"]["measures"].values()
    )


def check_game_docs_and_package() -> None:
    doc_game = " ".join((DOCS / "05_the_game.md").read_text(encoding="utf-8").split())
    readme = README.read_text(encoding="utf-8")
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for token in [
        "Keep the Lights On",
        "A teaching model, not an operational tool.",
        "## Exercises",
        "<summary>Short answers</summary>",
        "31/40",
        "77.5%",
        "80.3",
        "$5.78M",
        "9/40",
        "0/40",
        "14/200",
        "7.0%",
        "16/40",
        "30 exported O1/O2 failure cascades",
        "880 non-islanding single failures",
    ]:
        if token not in doc_game:
            raise AssertionError(f"missing game documentation value: {token!r}")
    for token in [
        "https://kursat6155.github.io/grid-operator-sim/",
        "docs/img/game.gif",
        "docs/05_the_game.md",
    ]:
        if token not in readme:
            raise AssertionError(f"README is missing browser-game entry: {token!r}")
    shot = DOCS / "img" / "game.png"
    if not shot.exists() or shot.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("docs/img/game.gif is missing or not a PNG")
    if "prune web" not in manifest:
        raise AssertionError("MANIFEST.in must prune web/ from the package")
    if 'where = ["src"]' not in pyproject:
        raise AssertionError("pyproject must package only src/")
    package_dir = ROOT / "src" / "gridops"
    for path in package_dir.rglob("*"):
        if path.name in {"web", "_data"}:
            raise AssertionError(f"game or built data path inside package source: {path}")
    for workflow in ["ci.yml", "pages.yml"]:
        if not (ROOT / ".github" / "workflows" / workflow).exists():
            raise AssertionError(f"missing workflow .github/workflows/{workflow}")


def main() -> None:
    check_marked_tables()
    check_headline_numbers()
    check_game_docs_and_package()
    print("Documented tables, headline numbers and game docs match results/ and the package.")


if __name__ == "__main__":
    main()
