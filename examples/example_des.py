"""Discrete-event operating year: checks, operator comparison, storms and crews."""

from __future__ import annotations

import csv
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from gridops import adequacy, crews, data, des, network, operators

ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"
RESULTS_DIR = ROOT / "results"

DATA_CACHE: dict = {}
MODEL_CACHE: dict = {}

ORDINARY_SEEDS_POLICY = list(range(1, 41))
ORDINARY_SEEDS_O0 = list(range(1, 9))
STORM_SEEDS_POLICY = list(range(1, 101))
STORM_SEEDS_O0 = list(range(1, 31))
SENSITIVITY_SEEDS = list(range(1, 41))
ADEQUACY_SEEDS = list(range(1, 301))
BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 20241224
VOLL_USD_PER_MWH = operators.VOLL_USD_PER_MWH


def _load_data() -> dict:
    if DATA_CACHE:
        return DATA_CACHE
    case = network.parse_matpower(data.load_matpower_text())
    fleet = operators.build_unit_fleet(case, data.load_rts_units())
    branch_rows = data.load_branch_outage_data()
    load_curve = data.load_rts_load_curve()
    DATA_CACHE.update(
        {
            "case": case,
            "fleet": fleet,
            "branch_rows": branch_rows,
            "load_curve": load_curve,
        }
    )
    return DATA_CACHE


def _get_model(policy: str) -> operators.OperatorModel:
    if policy not in MODEL_CACHE:
        payload = _load_data()
        MODEL_CACHE[policy] = operators.OperatorModel(payload["case"], payload["fleet"])
    return MODEL_CACHE[policy]


def _row_from_result(scenario: str, result: dict) -> dict:
    cfg = result["config"]
    return {
        "scenario": scenario,
        "operator": cfg["operator"],
        "seed": cfg["seed"],
        "multiplier": cfg["branch_rate_multiplier"],
        "horizon_h": cfg["horizon_h"],
        "load_offset_hour": cfg["load_offset_hour"],
        "ramp_fraction_per_hour": cfg["ramp_fraction_per_hour"],
        "overload_reenergise_h": cfg.get("overload_reenergise_h"),
        "redispatch_interval_h": cfg.get("redispatch_interval_h"),
        "n_crews": cfg["n_crews"],
        "crew_queue_rule": cfg["crew_queue_rule"],
        "eens_mwh": result["eens_mwh"],
        "generation_cost_usd": result["generation_cost_usd"],
        "objective_cost_usd": result["objective_cost_usd"],
        "loss_of_load_hours": result["loss_of_load_hours"],
        "n1_unmet_hours": result.get("n1_unmet_hours", 0.0),
        "max_n1_violation_mw": result.get("max_n1_violation_mw", 0.0),
        "n_cascades": result["n_cascades"],
        "n_overload_trips": result["n_overload_trips"],
        "n_overload_reenergised": result.get("n_overload_reenergised", 0),
        "n_overload_to_crew": result.get("n_overload_to_crew", 0),
        "n_redispatch_events": result.get("n_redispatch_events", 0),
        "n_redispatch_reached": result.get("n_redispatch_reached", 0),
        "largest_event_shed_mw": result["largest_event_shed_mw"],
        "max_shed_mw": result["max_shed_mw"],
        "max_branches_out": result["max_branches_out"],
        "max_units_out": result["max_units_out"],
        "branch_failures": result["n_branch_failures"],
        "branch_repairs": result["n_branch_repairs"],
        "unit_failures": result["n_unit_failures"],
        "crew_max_queue": result["crew_stats"]["max_queue"],
        "crew_total_wait_h": result["crew_stats"]["total_wait_h"],
    }


def _run_group(task: dict) -> list[dict]:
    payload = _load_data()
    scenario = task["scenario"]
    operator = task["operator"]
    config_kwargs = dict(task["config"])
    rows: list[dict] = []
    if scenario == "adequacy_check":
        for seed in task["seeds"]:
            cfg = des.DesConfig(
                operator="O0",
                seed=int(seed),
                horizon_h=des.RTS_YEAR_HOURS,
                branch_failures=False,
                line_limits=False,
                n_crews=1,
                crew_travel_h=0.0,
            )
            result = des.simulate_grid(
                payload["case"],
                payload["fleet"],
                payload["branch_rows"],
                payload["load_curve"],
                cfg,
                model=_get_model("O0"),
            )
            rows.append(
                {
                    "seed": int(seed),
                    "eens_mwh": result["eens_mwh"],
                    "loss_of_load_hours": result["loss_of_load_hours"],
                }
            )
        return rows
    model = _get_model(operator)
    for seed in task["seeds"]:
        cfg = des.DesConfig(operator=operator, seed=int(seed), **config_kwargs)
        result = des.simulate_grid(
            payload["case"],
            payload["fleet"],
            payload["branch_rows"],
            payload["load_curve"],
            cfg,
            model=model,
        )
        rows.append(_row_from_result(scenario, result))
    return rows


def _split(seeds: list[int], chunk: int) -> list[list[int]]:
    return [seeds[i : i + chunk] for i in range(0, len(seeds), chunk)]


def _stats(values: list[float] | np.ndarray) -> dict:
    """Mean, standard deviation and 95% bootstrap percentile interval."""
    arr = np.asarray(values, dtype=float)
    n = len(arr)
    mean = float(arr.mean()) if n else 0.0
    std = float(arr.std(ddof=1)) if n > 1 else 0.0
    if n == 0:
        low = high = 0.0
    elif n == 1:
        low = high = mean
    else:
        rng = np.random.default_rng(BOOTSTRAP_SEED)
        indices = rng.integers(0, n, size=(BOOTSTRAP_RESAMPLES, n))
        boot_means = arr[indices].mean(axis=1)
        low, high = np.percentile(boot_means, [2.5, 97.5])
        low = float(low)
        high = float(high)
    return {
        "n": int(n),
        "mean": mean,
        "std": std,
        "ci_low": float(low),
        "ci_high": float(high),
        "ci_level": 0.95,
        "ci_method": "bootstrap percentile",
        "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
    }


def _metric_block(rows: list[dict], metrics: list[str]) -> dict:
    return {
        metric: _stats([float(r[metric]) for r in rows])
        for metric in metrics
    }


def _paired_block(
    rows_by_operator: dict[str, list[dict]],
    pairs: list[tuple[str, str]],
    metrics: list[str],
) -> dict:
    out: dict[str, dict] = {}
    for a, b in pairs:
        key = f"{b}-{a}"
        by_seed_a = {int(r["seed"]): r for r in rows_by_operator[a]}
        by_seed_b = {int(r["seed"]): r for r in rows_by_operator[b]}
        common = sorted(set(by_seed_a) & set(by_seed_b))
        out[key] = {}
        for metric in metrics:
            diffs = [
                float(by_seed_b[seed][metric]) - float(by_seed_a[seed][metric])
                for seed in common
            ]
            out[key][metric] = _stats(diffs)
    return out


SUMMARY_METRICS = [
    "eens_mwh",
    "generation_cost_usd",
    "n_cascades",
    "largest_event_shed_mw",
    "n1_unmet_hours",
    "n_overload_trips",
]


def _summarize_scenario(rows: list[dict], operators_list: list[str]) -> dict:
    by_operator = {
        operator: [r for r in rows if r["operator"] == operator]
        for operator in operators_list
    }
    available = [op for op in operators_list if by_operator[op]]
    pairs = [
        (available[i], available[j])
        for i in range(len(available))
        for j in range(i + 1, len(available))
    ]
    return {
        "metrics": SUMMARY_METRICS,
        "seed_counts": {op: len(by_operator[op]) for op in operators_list},
        "by_operator": {
            operator: _metric_block(by_operator[operator], SUMMARY_METRICS)
            for operator in operators_list
            if by_operator[operator]
        },
        "paired_differences": _paired_block(by_operator, pairs, SUMMARY_METRICS),
    }


def _write_csv(path, rows: list[dict]) -> None:
    if not rows:
        return
    fields = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _paired_diff_array(
    rows_b: list[dict], rows_a: list[dict], metric: str
) -> np.ndarray:
    by_a = {int(r["seed"]): r for r in rows_a}
    by_b = {int(r["seed"]): r for r in rows_b}
    common = sorted(set(by_a) & set(by_b))
    return np.array(
        [float(by_b[s][metric]) - float(by_a[s][metric]) for s in common],
        dtype=float,
    )


def _money_summary(
    ordinary_by_operator: dict[str, list[dict]],
    storm_rows: dict[str, dict[str, list[dict]]],
) -> dict:
    """Translate the O2-O1 difference into money and a storm-week break-even."""
    cost_diff = _paired_diff_array(
        ordinary_by_operator["O2"],
        ordinary_by_operator["O1"],
        "generation_cost_usd",
    )
    avoided_eens = -_paired_diff_array(
        ordinary_by_operator["O2"],
        ordinary_by_operator["O1"],
        "eens_mwh",
    )
    cost_stats = _stats(cost_diff)
    avoided_stats = _stats(avoided_eens)
    point_implied = (
        float(cost_stats["mean"] / avoided_stats["mean"])
        if abs(float(avoided_stats["mean"])) > 1e-12
        else None
    )
    rng = np.random.default_rng(BOOTSTRAP_SEED + 1)
    n = len(cost_diff)
    indices = rng.integers(0, n, size=(BOOTSTRAP_RESAMPLES, n))
    boot_cost = cost_diff[indices].mean(axis=1)
    boot_avoided = avoided_eens[indices].mean(axis=1)
    valid = boot_avoided > 1e-9
    implied_ci = None
    if np.any(valid):
        ratios = boot_cost[valid] / boot_avoided[valid]
        implied_ci = [
            float(np.percentile(ratios, 2.5)),
            float(np.percentile(ratios, 97.5)),
        ]
    implied = {
        "point_usd_per_avoided_mwh": point_implied,
        "ci_low_usd_per_mwh": None if implied_ci is None else implied_ci[0],
        "ci_high_usd_per_mwh": None if implied_ci is None else implied_ci[1],
        "value_of_lost_load_usd_per_mwh": VOLL_USD_PER_MWH,
        "share_bootstrap_avoided_positive": float(valid.mean()),
        "determinable": bool(
            np.percentile(boot_avoided, 2.5) > 1e-9 and point_implied is not None
        ),
        "note": (
            "annual O2-O1 generation cost divided by annual avoided EENS; "
            "bootstrap over paired seeds"
        ),
    }
    storm_breakeven: dict[str, dict] = {}
    for multiplier in ("20", "50", "100"):
        rows = storm_rows[multiplier]
        weekly_avoided = -_paired_diff_array(
            rows["O2"], rows["O1"], "eens_mwh"
        )
        weekly_extra_cost = _paired_diff_array(
            rows["O2"], rows["O1"], "generation_cost_usd"
        )
        weekly_net = (
            VOLL_USD_PER_MWH * weekly_avoided - weekly_extra_cost
        )
        point_net = float(weekly_net.mean())
        point_weeks = (
            float(cost_stats["mean"] / point_net) if point_net > 0 else None
        )
        rng = np.random.default_rng(BOOTSTRAP_SEED + 10 + int(multiplier))
        n_ord = len(cost_diff)
        n_storm = len(weekly_net)
        ord_idx = rng.integers(0, n_ord, size=(BOOTSTRAP_RESAMPLES, n_ord))
        st_idx = rng.integers(0, n_storm, size=(BOOTSTRAP_RESAMPLES, n_storm))
        boot_net = (
            VOLL_USD_PER_MWH
            * weekly_avoided[st_idx].mean(axis=1)
            - weekly_extra_cost[st_idx].mean(axis=1)
        )
        boot_annual = cost_diff[ord_idx].mean(axis=1)
        positive = boot_net > 1e-9
        weeks_ci = None
        if np.any(positive):
            ratios = boot_annual[positive] / boot_net[positive]
            weeks_ci = [
                float(np.percentile(ratios, 2.5)),
                float(np.percentile(ratios, 97.5)),
            ]
        storm_breakeven[multiplier] = {
            "eens_avoided_mwh_per_week": _stats(weekly_avoided),
            "extra_generation_cost_usd_per_week": _stats(weekly_extra_cost),
            "net_saving_usd_per_week_at_voll": _stats(weekly_net),
            "break_even_storm_weeks_per_year": {
                "point": point_weeks,
                "ci_low": None if weeks_ci is None else weeks_ci[0],
                "ci_high": None if weeks_ci is None else weeks_ci[1],
                "share_bootstrap_positive_saving": float(positive.mean()),
                "determinable": bool(
                    np.percentile(boot_net, 2.5) > 1e-9
                    and point_weeks is not None
                ),
            },
        }
    return {
        "value_of_lost_load_usd_per_mwh": VOLL_USD_PER_MWH,
        "ordinary": {
            "n1_extra_cost_usd_per_year": cost_stats,
            "avoided_eens_mwh_per_year": avoided_stats,
            "implied_cost_per_avoided_mwh": implied,
        },
        "storm_break_even": storm_breakeven,
    }


def _plot_operator_tradeoff(summary: dict, out_path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.size": 8.5,
            "axes.titlesize": 9.4,
            "axes.labelsize": 8.5,
            "legend.fontsize": 7.5,
            "figure.dpi": 150,
            "savefig.dpi": 150,
        }
    )
    categories = ["Ordinary year", "Storm 20x", "Storm 50x", "Storm 100x"]
    blocks = [summary["ordinary"]["paired_differences"]["O2-O1"]]
    for multiplier in ("20", "50", "100"):
        blocks.append(summary["storm"][multiplier]["paired_differences"]["O2-O1"])
    x = np.arange(len(categories))
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 3.8))
    ax = axes[0]
    means = [block["eens_mwh"]["mean"] for block in blocks]
    lows = [block["eens_mwh"]["mean"] - block["eens_mwh"]["ci_low"] for block in blocks]
    highs = [block["eens_mwh"]["ci_high"] - block["eens_mwh"]["mean"] for block in blocks]
    ax.bar(x, means, color="#009E73", alpha=0.85)
    ax.errorbar(x, means, yerr=[lows, highs], fmt="none", ecolor="black", capsize=3, lw=0.9)
    ax.axhline(0.0, color="black", lw=0.8)
    ax.set_xticks(x, categories, rotation=12, ha="right")
    ax.set_ylabel("O2 minus O1 EENS (MWh)")
    ax.set_title("(a) Unserved energy difference")
    ax.grid(alpha=0.25, lw=0.5, axis="y")
    ax = axes[1]
    means = [block["generation_cost_usd"]["mean"] / 1e6 for block in blocks]
    lows = [
        (block["generation_cost_usd"]["mean"] - block["generation_cost_usd"]["ci_low"]) / 1e6
        for block in blocks
    ]
    highs = [
        (block["generation_cost_usd"]["ci_high"] - block["generation_cost_usd"]["mean"]) / 1e6
        for block in blocks
    ]
    ax.bar(x, means, color="#009E73", alpha=0.85)
    ax.errorbar(x, means, yerr=[lows, highs], fmt="none", ecolor="black", capsize=3, lw=0.9)
    ax.axhline(0.0, color="black", lw=0.8)
    ax.set_xticks(x, categories, rotation=12, ha="right")
    ax.set_ylabel("O2 minus O1 generation cost (million USD)")
    ax.set_title("(b) Generation cost difference")
    ax.grid(alpha=0.25, lw=0.5, axis="y")
    fig.suptitle(
        "O2 preventive minus O1 corrective operation on IEEE RTS-24 (95% bootstrap intervals)",
        fontsize=9.8,
    )
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def _plot_crews_ramp(summary: dict, out_path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.size": 8.5,
            "axes.titlesize": 9.4,
            "axes.labelsize": 8.5,
            "legend.fontsize": 7.5,
            "figure.dpi": 150,
            "savefig.dpi": 150,
        }
    )
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 3.6))
    colors = {"fcfs": "#0072B2", "largest_relief": "#D55E00"}
    ax = axes[0]
    crew_summary = summary["crew_sensitivity"]["storm_50"]
    for rule in ("fcfs", "largest_relief"):
        entries = sorted(
            [item for item in crew_summary if item["queue_rule"] == rule],
            key=lambda item: int(item["n_crews"]),
        )
        xs = [int(item["n_crews"]) for item in entries]
        means = [item["eens_mwh"]["mean"] for item in entries]
        low = [item["eens_mwh"]["ci_low"] for item in entries]
        high = [item["eens_mwh"]["ci_high"] for item in entries]
        ax.plot(xs, means, marker="o", color=colors[rule], lw=1.4, label=rule.replace("_", " "))
        ax.fill_between(xs, low, high, color=colors[rule], alpha=0.15)
    ax.set_xticks([1, 2, 4])
    ax.set_xlabel("Line repair crews")
    ax.set_ylabel("EENS in storm week (MWh/week)")
    ax.set_title("Crew count and queue rule (O1, 50x storm)")
    ax.grid(alpha=0.25, lw=0.5)
    ax.legend(frameon=False)
    ax = axes[1]
    ramp_summary = summary["ramp_sensitivity"]["storm_50"]
    op_colors = {"O1": "#0072B2", "O2": "#009E73"}
    for op in ("O1", "O2"):
        entries = sorted(
            [item for item in ramp_summary if item["operator"] == op],
            key=lambda item: float(item["ramp_fraction_per_hour"]),
        )
        xs = [float(item["ramp_fraction_per_hour"]) for item in entries]
        means = [item["eens_mwh"]["mean"] for item in entries]
        low = [item["eens_mwh"]["ci_low"] for item in entries]
        high = [item["eens_mwh"]["ci_high"] for item in entries]
        ax.plot(xs, means, marker="o", color=op_colors[op], lw=1.4, label=op)
        ax.fill_between(xs, low, high, color=op_colors[op], alpha=0.15)
    ax.set_xlabel("Ramp rate fraction of capacity per hour")
    ax.set_ylabel("EENS in storm week (MWh/week)")
    ax.set_title("Corrective ramp rate (50x storm)")
    ax.grid(alpha=0.25, lw=0.5)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    start = time.time()
    payload = _load_data()
    case = payload["case"]
    fleet = payload["fleet"]
    branch_rows = payload["branch_rows"]
    load_curve = payload["load_curve"]

    # Basic checks and hand examples.
    queue_example = des.event_queue_hand_example()
    crew_example = crews.crew_hand_example()
    redispatch_example = operators.redispatch_hand_example()
    model = operators.OperatorModel(case, fleet)
    lodf_validation = model.validate_lodf()
    for row in lodf_validation["rows"]:
        pos = int(row["outage_position"])
        row["branch_label"] = branch_rows[pos]["branch_id"]
    lodf_rows = [
        {
            "outage_position": row["outage_position"],
            "branch_label": row["branch_label"],
            "islands": row["islands"],
            "max_abs_error_mw": "" if row["max_abs_error_mw"] is None else row["max_abs_error_mw"],
            "note": row["note"],
        }
        for row in lodf_validation["rows"]
    ]
    _write_csv(RESULTS_DIR / "des_lodf_validation.csv", lodf_rows)

    tasks: list[dict] = []
    ordinary_cfg = {"horizon_h": des.RTS_YEAR_HOURS, "load_offset_hour": 0}
    for op in ("O2", "O1", "O0"):
        seeds = ORDINARY_SEEDS_O0 if op == "O0" else ORDINARY_SEEDS_POLICY
        chunk = 4 if op == "O2" else (8 if op == "O1" else 4)
        for group in _split(seeds, chunk):
            tasks.append(
                {
                    "scenario": "ordinary",
                    "operator": op,
                    "seeds": group,
                    "config": ordinary_cfg,
                }
            )
    for group in _split(ADEQUACY_SEEDS, 75):
        tasks.append(
            {
                "scenario": "adequacy_check",
                "operator": "O0",
                "seeds": group,
                "config": {},
            }
        )
    storm_cfg_base = {
        "horizon_h": 168.0,
        "load_offset_hour": des.STORM_WEEK_OFFSET_H,
    }
    for multiplier in (20.0, 50.0, 100.0):
        for op in ("O2", "O1", "O0"):
            seeds = STORM_SEEDS_O0 if op == "O0" else STORM_SEEDS_POLICY
            chunk = 10 if op == "O2" else (25 if op == "O1" else 15)
            for group in _split(seeds, chunk):
                tasks.append(
                    {
                        "scenario": "storm",
                        "operator": op,
                        "seeds": group,
                        "config": {**storm_cfg_base, "branch_rate_multiplier": multiplier},
                    }
                )
    for op in ("O2", "O1"):
        for ramp in (0.25, 1.0):
            chunk = 10 if op == "O2" else 25
            for group in _split(SENSITIVITY_SEEDS, chunk):
                tasks.append(
                    {
                        "scenario": "ramp",
                        "operator": op,
                        "seeds": group,
                        "config": {
                            **storm_cfg_base,
                            "branch_rate_multiplier": 50.0,
                            "ramp_fraction_per_hour": ramp,
                        },
                    }
                )
    for rule in ("fcfs", "largest_relief"):
        for crew_count in (1, 2, 4):
            if rule == "fcfs" and crew_count == 2:
                continue  # identical to the main 50x O1 storm rows
            for group in _split(SENSITIVITY_SEEDS, 20):
                tasks.append(
                    {
                        "scenario": "crew",
                        "operator": "O1",
                        "seeds": group,
                        "config": {
                            **storm_cfg_base,
                            "branch_rate_multiplier": 50.0,
                            "n_crews": crew_count,
                            "crew_queue_rule": rule,
                        },
                    }
                )
    for label, reenergise_h in (
        ("0.25 h", 0.25),
        ("4 h", 4.0),
        ("full repair", None),
    ):
        config = {
            **ordinary_cfg,
            "overload_reenergise_h": reenergise_h,
        }
        for group in _split(ORDINARY_SEEDS_O0[:4], 4):
            tasks.append(
                {
                    "scenario": "overload_sens",
                    "operator": "O0",
                    "label": label,
                    "seeds": group,
                    "config": config,
                }
            )

    ordinary_rows: dict[str, list[dict]] = {}
    storm_rows: dict[str, dict[str, list[dict]]] = {}
    ramp_rows: list[dict] = []
    crew_rows: list[dict] = []
    adequacy_samples: list[dict] = []
    overload_rows: dict[str, list[dict]] = {}
    with ProcessPoolExecutor(4) as pool:
        futures = {pool.submit(_run_group, task): task for task in tasks}
        for future in as_completed(futures):
            task = futures[future]
            result_rows = future.result()
            scenario = task["scenario"]
            if scenario == "adequacy_check":
                adequacy_samples.extend(result_rows)
            elif scenario == "ordinary":
                ordinary_rows.setdefault(task["operator"], []).extend(result_rows)
            elif scenario == "storm":
                key = str(int(task["config"]["branch_rate_multiplier"]))
                storm_rows.setdefault(key, {}).setdefault(task["operator"], []).extend(
                    result_rows
                )
            elif scenario == "ramp":
                ramp_rows.extend(result_rows)
            elif scenario == "crew":
                crew_rows.extend(result_rows)
            elif scenario == "overload_sens":
                overload_rows.setdefault(task["label"], []).extend(result_rows)
            print(
                f"finished {scenario:14s} {task['operator']} "
                f"seeds {task['seeds'][0]}-{task['seeds'][-1]} "
                f"({time.time() - start:.1f} s)",
                flush=True,
            )

    # Assemble ordinary/storm CSVs and summaries.
    ordinary_flat = [
        row
        for op in ("O0", "O1", "O2")
        for row in sorted(ordinary_rows[op], key=lambda r: int(r["seed"]))
    ]
    _write_csv(RESULTS_DIR / "des_ordinary.csv", ordinary_flat)
    storm_flat = []
    for multiplier in ("20", "50", "100"):
        for op in ("O0", "O1", "O2"):
            if op not in storm_rows[multiplier]:
                continue
            storm_flat.extend(
                sorted(storm_rows[multiplier][op], key=lambda r: int(r["seed"]))
            )
    _write_csv(RESULTS_DIR / "des_storm.csv", storm_flat)

    # Ramp summary: add the default 0.5 storm rows from the main storm run.
    default_ramp_rows = []
    for op in ("O1", "O2"):
        for row in storm_rows["50"][op]:
            if int(row["seed"]) not in SENSITIVITY_SEEDS:
                continue
            copy = dict(row)
            copy["scenario"] = "ramp"
            default_ramp_rows.append(copy)
    ramp_all = ramp_rows + default_ramp_rows
    _write_csv(
        RESULTS_DIR / "des_ramp.csv",
        sorted(
            ramp_all,
            key=lambda r: (r["operator"], float(r["ramp_fraction_per_hour"]), int(r["seed"])),
        ),
    )
    # Crew summary: add the default 2-crew FCFS rows from the main storm run.
    default_crew_rows = []
    for row in storm_rows["50"]["O1"]:
        if int(row["seed"]) not in SENSITIVITY_SEEDS:
            continue
        copy = dict(row)
        copy["scenario"] = "crew"
        default_crew_rows.append(copy)
    crew_all = crew_rows + default_crew_rows
    _write_csv(
        RESULTS_DIR / "des_crew.csv",
        sorted(
            crew_all,
            key=lambda r: (r["crew_queue_rule"], int(r["n_crews"]), int(r["seed"])),
        ),
    )

    adequacy_samples_sorted = sorted(adequacy_samples, key=lambda r: int(r["seed"]))
    _write_csv(RESULTS_DIR / "des_adequacy_samples.csv", adequacy_samples_sorted)
    units = data.load_rts_units()
    exact = adequacy.exact_adequacy(units, load_curve)
    eens_values = [float(r["eens_mwh"]) for r in adequacy_samples_sorted]
    loss_hours_values = [float(r["loss_of_load_hours"]) for r in adequacy_samples_sorted]
    eens_stats = _stats(eens_values)
    loss_hours_stats = _stats(loss_hours_values)
    adequacy_check = {
        "description": (
            "Discrete-event O0 year with branches perfect and line limits off"
        ),
        "years": len(eens_values),
        "seeds": "1..300",
        "exact": {
            "lole_hours_per_year": exact["lole_hours_per_year"],
            "eens_mwh_per_year": exact["eens_mwh_per_year"],
        },
        "des": {
            "eens_mwh_per_year": eens_stats,
            "loss_of_load_hours_per_year": loss_hours_stats,
        },
        "ci_contains_exact": bool(
            eens_stats["ci_low"] <= exact["eens_mwh_per_year"] <= eens_stats["ci_high"]
        ),
        "difference_from_exact_mwh": eens_stats["mean"] - exact["eens_mwh_per_year"],
    }

    ordinary_summary = _summarize_scenario(ordinary_flat, ["O0", "O1", "O2"])
    storm_summary: dict[str, dict] = {}
    for multiplier in ("20", "50", "100"):
        rows = []
        for op in ("O0", "O1", "O2"):
            if op in storm_rows[multiplier]:
                rows.extend(storm_rows[multiplier][op])
        storm_summary[multiplier] = _summarize_scenario(rows, ["O0", "O1", "O2"])

    # EENS decomposition: same seed, network perfect (generation shortage only).
    gen_shortage_by_seed = {
        int(row["seed"]): float(row["eens_mwh"]) for row in adequacy_samples_sorted
    }
    decomposition: dict[str, dict] = {
        "description": (
            "Ordinary-year EENS split into generation shortage (same seed with "
            "branches perfect and line limits off) and network-related residual"
        ),
        "operator_results": {},
    }
    for op in ("O1", "O2"):
        rows = sorted(ordinary_rows[op], key=lambda r: int(r["seed"]))
        total = [float(r["eens_mwh"]) for r in rows]
        shortage = [gen_shortage_by_seed[int(r["seed"])] for r in rows]
        network = [t - s for t, s in zip(total, shortage)]
        decomposition["operator_results"][op] = {
            "n": len(rows),
            "total_eens_mwh_per_year": _stats(total),
            "generation_shortage_mwh_per_year": _stats(shortage),
            "network_related_mwh_per_year": _stats(network),
        }
    o0_rows = sorted(ordinary_rows["O0"], key=lambda r: int(r["seed"]))
    o0_total = [float(r["eens_mwh"]) for r in o0_rows]
    o0_shortage = [gen_shortage_by_seed[int(r["seed"])] for r in o0_rows]
    decomposition["o0_reference"] = {
        "n": len(o0_rows),
        "total_eens_mwh_per_year": _stats(o0_total),
        "generation_shortage_mwh_per_year": _stats(o0_shortage),
        "network_related_mwh_per_year": _stats(
            [t - s for t, s in zip(o0_total, o0_shortage)]
        ),
    }

    # Overload re-energisation sensitivity (O0 ordinary years).
    overload_sensitivity = []
    overload_sets = [
        ("0.25 h", 0.25, overload_rows.get("0.25 h", [])),
        (
            "1 h",
            1.0,
            [
                r
                for r in sorted(ordinary_rows["O0"], key=lambda r: int(r["seed"]))
                if int(r["seed"]) <= 4
            ],
        ),
        ("4 h", 4.0, overload_rows.get("4 h", [])),
        ("full repair", None, overload_rows.get("full repair", [])),
    ]
    for label, value, subset in overload_sets:
        ordered = sorted(subset, key=lambda r: int(r["seed"]))
        entry = {
            "label": label,
            "overload_reenergise_h": value,
            "n": len(ordered),
        }
        entry.update(
            _metric_block(
                ordered,
                [
                    "eens_mwh",
                    "generation_cost_usd",
                    "n_cascades",
                    "n_overload_trips",
                    "n_overload_reenergised",
                    "n_overload_to_crew",
                ],
            )
        )
        overload_sensitivity.append(entry)

    metric_list = [
        "eens_mwh",
        "generation_cost_usd",
        "n_cascades",
        "largest_event_shed_mw",
    ]
    ramp_summary = []
    for op in ("O1", "O2"):
        for ramp in (0.25, 0.5, 1.0):
            subset = [
                row
                for row in ramp_all
                if row["operator"] == op
                and abs(float(row["ramp_fraction_per_hour"]) - ramp) < 1e-9
            ]
            entry = {
                "operator": op,
                "ramp_fraction_per_hour": ramp,
                "n": len(subset),
            }
            entry.update(_metric_block(subset, metric_list))
            ramp_summary.append(entry)
    crew_summary = []
    for rule in ("fcfs", "largest_relief"):
        for crew_count in (1, 2, 4):
            subset = [
                row
                for row in crew_all
                if row["crew_queue_rule"] == rule and int(row["n_crews"]) == crew_count
            ]
            entry = {
                "queue_rule": rule,
                "n_crews": crew_count,
                "n": len(subset),
            }
            entry.update(_metric_block(subset, metric_list))
            entry["crew_max_queue"] = _stats(
                [float(r["crew_max_queue"]) for r in subset]
            )
            entry["crew_total_wait_h"] = _stats(
                [float(r["crew_total_wait_h"]) for r in subset]
            )
            crew_summary.append(entry)

    money = _money_summary(ordinary_rows, storm_rows)

    seed_counts = {
        "ordinary_years": {op: len(ordinary_rows[op]) for op in ("O0", "O1", "O2")},
        "storm_weeks": {
            multiplier: {
                op: len(storm_rows[multiplier][op])
                for op in ("O0", "O1", "O2")
                if op in storm_rows[multiplier]
            }
            for multiplier in ("20", "50", "100")
        },
        "ramp_sensitivity": {
            op: {
                f"{ramp:g}": len(
                    [
                        row
                        for row in ramp_all
                        if row["operator"] == op
                        and abs(float(row["ramp_fraction_per_hour"]) - ramp) < 1e-9
                    ]
                )
                for ramp in (0.25, 0.5, 1.0)
            }
            for op in ("O1", "O2")
        },
        "crew_sensitivity": {
            rule: {
                str(count): len(
                    [
                        row
                        for row in crew_all
                        if row["crew_queue_rule"] == rule
                        and int(row["n_crews"]) == count
                    ]
                )
                for count in (1, 2, 4)
            }
            for rule in ("fcfs", "largest_relief")
        },
        "overload_reenergise_sensitivity_O0": {
            entry["label"]: entry["n"] for entry in overload_sensitivity
        },
        "adequacy_check_years": len(eens_values),
    }

    results = {
        "model": {
            "description": "RTS-24 discrete-event operating simulation",
            "year_hours": des.RTS_YEAR_HOURS,
            "storm_week_offset_hour": des.STORM_WEEK_OFFSET_H,
            "storm_week_hours": 168,
            "storm_multipliers": [20, 50, 100],
            "seed_plan": {
                "ordinary_years_O1_O2": f"1..{ORDINARY_SEEDS_POLICY[-1]}",
                "ordinary_years_O0": f"1..{ORDINARY_SEEDS_O0[-1]}",
                "storm_weeks_O1_O2": f"1..{STORM_SEEDS_POLICY[-1]}",
                "storm_weeks_O0": f"1..{STORM_SEEDS_O0[-1]}",
                "sensitivity_storm_weeks": f"1..{SENSITIVITY_SEEDS[-1]}",
                "overload_reenergise_sensitivity_O0": "seeds 1..4",
                "adequacy_check_years": f"1..{ADEQUACY_SEEDS[-1]}",
                "max_processes": 4,
            },
            "actual_seed_counts": seed_counts,
            "operators": {
                "O0": (
                    "merit-order economic dispatch ignoring line limits; no reaction "
                    "after trips; what-if-nobody-acts reference"
                ),
                "O1": (
                    "linear dispatch within continuous ratings; ramp-limited "
                    "corrective LP after trips"
                ),
                "O2": (
                    "N-1 preventive dispatch with LODF post-contingency limit "
                    "at long-time emergency rating, soft with a 1,000 USD/MWh slack "
                    "penalty, plus O1 corrective step and five-minute redispatch"
                ),
            },
            "ramp_assumption": (
                "0.5 of unit capacity per hour; varied by x0.5 (0.25) and x2 (1.0) "
                "on the 50x storm week for O1 and O2"
            ),
            "crew_assumption": (
                "2 line crews, fixed 1.0 h travel per job, FCFS queue in the main "
                "runs; 1, 2 and 4 crews and both queue rules varied on the 50x storm week"
            ),
            "repair_duration": (
                "exponential with mean permanent_duration_h from rts_branch_outages.csv; "
                "crew repair total outage = queue wait + travel + repair"
            ),
            "overload_reenergise_assumption": (
                "a line tripped by its overload relay is re-energised after a fixed "
                "1.0 h without a crew; sensitivity 0.25 h, 1 h, 4 h and the earlier "
                "full crew-repair case on ordinary-year O0 reference runs"
            ),
            "redispatch_assumption": (
                "after a corrective action, a redispatch event every 5 minutes ramps "
                "from current output toward the policy's normal target until reached; "
                "a flow above rate B is first reduced below rate B within the 60 s "
                "timer, then below rate A within the 900 s timer"
            ),
            "value_of_lost_load_usd_per_mwh": VOLL_USD_PER_MWH,
            "n1_slack_penalty_usd_per_mwh": operators.N1_SLACK_PENALTY_USD_PER_MWH,
            "bootstrap": {
                "resamples": BOOTSTRAP_RESAMPLES,
                "seed": BOOTSTRAP_SEED,
                "interval": "percentile 2.5 to 97.5 percent, no clipping at zero",
            },
            "generator_lower_bounds": (
                "zero in the operating model because commitment is not represented"
            ),
            "cascade_definition": (
                "one cascade episode is a timestamp at which one or more overloaded "
                "branches trip; largest event is the maximum instantaneous load shed "
                "observed after any dispatch"
            ),
        },
        "event_queue_hand_example": queue_example,
        "crew_hand_example": crew_example,
        "redispatch_hand_example": redispatch_example,
        "lodf_validation": {
            "n_outages": lodf_validation["n_outages"],
            "n_compared": lodf_validation["n_compared"],
            "n_islanding": lodf_validation["n_islanding"],
            "max_abs_error_mw": lodf_validation["max_abs_error_mw"],
            "note": (
                "Branch 11 (7-8, position 10) is radial and islands bus 7; "
                "its LODF denominator is zero and it is reported separately."
            ),
        },
        "adequacy_check": adequacy_check,
        "ordinary": ordinary_summary,
        "ordinary_eens_decomposition": decomposition,
        "overload_reenergise_sensitivity": overload_sensitivity,
        "storm": storm_summary,
        "ramp_sensitivity": {"storm_50": ramp_summary},
        "crew_sensitivity": {"storm_50": crew_summary},
        "money": money,
        "run_seconds": round(time.time() - start, 1),
    }
    (RESULTS_DIR / "des_results.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
    _plot_operator_tradeoff(results, DOCS_DIR / "img" / "des_operator_tradeoff.png")
    _plot_crews_ramp(results, DOCS_DIR / "img" / "des_crews_ramp.png")

    print("LODF max error:", lodf_validation["max_abs_error_mw"], "MW")
    print(
        "Adequacy check: exact",
        round(exact["eens_mwh_per_year"], 2),
        "DES mean",
        round(eens_stats["mean"], 2),
        "CI",
        (round(eens_stats["ci_low"], 2), round(eens_stats["ci_high"], 2)),
        "contains exact",
        adequacy_check["ci_contains_exact"],
    )
    for op in ("O0", "O1", "O2"):
        block = ordinary_summary["by_operator"][op]
        print(
            f"Ordinary {op}: EENS {block['eens_mwh']['mean']:.1f} "
            f"[{block['eens_mwh']['ci_low']:.1f}, {block['eens_mwh']['ci_high']:.1f}] MWh/yr; "
            f"cost {block['generation_cost_usd']['mean']/1e6:.2f} M USD/yr; "
            f"cascades {block['n_cascades']['mean']:.1f}; "
            f"N-1 unmet {block['n1_unmet_hours']['mean']:.1f} h/yr"
        )
    for multiplier in ("20", "50", "100"):
        for op in ("O0", "O1", "O2"):
            block = storm_summary[multiplier]["by_operator"][op]
            print(
                f"Storm {multiplier}x {op}: EENS {block['eens_mwh']['mean']:.1f} "
                f"[{block['eens_mwh']['ci_low']:.1f}, {block['eens_mwh']['ci_high']:.1f}] "
                f"MWh/week; cost {block['generation_cost_usd']['mean']/1e6:.2f} M USD/week; "
                f"cascades {block['n_cascades']['mean']:.2f}; "
                f"N-1 unmet {block['n1_unmet_hours']['mean']:.1f} h/week"
            )
    print("Finished in", round(time.time() - start, 1), "s")


if __name__ == "__main__":
    main()
