"""Generating adequacy: capacity outage convolution, exact indices, sequential Monte Carlo.

All functions operate on plain unit dictionaries with keys ``capacity_mw``,
``count`` and ``forced_outage_rate`` (plus ``mttf_h`` and ``mttr_h`` for the
sequential simulation). No file access or plotting is done here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class OutageTable:
    """Capacity outage probability table (COPT)."""

    available_mw: np.ndarray
    probability: np.ndarray

    @property
    def total_capacity_mw(self) -> float:
        return float(self.available_mw[-1])

    def rows(self) -> list[dict]:
        return [
            {"available_mw": float(cap), "probability": float(prob)}
            for cap, prob in zip(self.available_mw, self.probability)
        ]


def capacity_outage_table(units: list[dict]) -> OutageTable:
    """Exact convolution of the unit capacity outage distributions.

    Each group of ``count`` identical units with forced outage rate ``p`` is
    convolved as a binomial distribution. Keys are rounded to 1e-6 MW to
    combine identical capacity states.
    """
    table: dict[float, float] = {0.0: 1.0}
    for unit in units:
        capacity = float(unit["capacity_mw"])
        count = int(unit["count"])
        p = float(unit["forced_outage_rate"])
        if count < 0 or not (0.0 <= p <= 1.0):
            raise ValueError("invalid unit count or forced outage rate")
        group: dict[float, float] = {}
        for k in range(count + 1):
            prob = math.comb(count, k) * (p**k) * ((1.0 - p) ** (count - k))
            if prob == 0.0:
                continue
            outage = round(k * capacity, 6)
            group[outage] = group.get(outage, 0.0) + prob
        new_table: dict[float, float] = {}
        for old_outage, old_prob in table.items():
            for add_outage, add_prob in group.items():
                key = round(old_outage + add_outage, 6)
                new_table[key] = new_table.get(key, 0.0) + old_prob * add_prob
        table = new_table
    total = sum(float(unit["capacity_mw"]) * int(unit["count"]) for unit in units)
    outage_values = np.array(sorted(table), dtype=float)
    probs = np.array([table[key] for key in sorted(table)], dtype=float)
    # Convert outage capacity to available capacity, sorted ascending.
    available = np.round(total - outage_values, 6)
    order = np.argsort(available)
    return OutageTable(available_mw=available[order], probability=probs[order])


def exact_adequacy(units: list[dict], load_curve_mw: np.ndarray) -> dict:
    """Exact LOLE (hours per year) and expected energy not supplied (MWh/yr).

    ``load_curve_mw`` is treated as hourly loads for one year. A deficit occurs
    when the available capacity is strictly below the hourly load.
    """
    load = np.asarray(load_curve_mw, dtype=float)
    if load.ndim != 1:
        raise ValueError("load_curve_mw must be one-dimensional")
    table = capacity_outage_table(units)
    caps = table.available_mw
    probs = table.probability
    cum_prob = np.concatenate(([0.0], np.cumsum(probs)))
    cum_energy = np.concatenate(([0.0], np.cumsum(probs * caps)))
    idx = np.searchsorted(caps, load, side="left")
    lolp = cum_prob[idx]
    expected_deficit = np.where(
        idx > 0,
        load * cum_prob[idx] - cum_energy[idx],
        0.0,
    )
    expected_deficit = np.maximum(expected_deficit, 0.0)
    # The IEEE RTS year is 52 weeks = 8736 hours, so the sums over the load
    # curve are already annual indices (no 8760/8736 rescaling).
    return {
        "n_hours": int(len(load)),
        "lole_hours": float(np.sum(lolp)),
        "lole_hours_per_year": float(np.sum(lolp)),
        "eens_mwh": float(np.sum(expected_deficit)),
        "eens_mwh_per_year": float(np.sum(expected_deficit)),
        "peak_load_mw": float(np.max(load)),
        "mean_load_mw": float(np.mean(load)),
        "total_capacity_mw": table.total_capacity_mw,
        "n_capacity_states": int(len(caps)),
    }


def _simulate_unit_outages(
    rng: np.random.Generator,
    unit: dict,
    horizon_h: float,
) -> list[tuple[float, float]]:
    """Draw stationary alternating up/down intervals inside [0, horizon_h)."""
    mttf = float(unit["mttf_h"])
    mttr = float(unit["mttr_h"])
    p_down = mttr / (mttf + mttr)
    state_down = bool(rng.random() < p_down)
    t = 0.0
    intervals: list[tuple[float, float]] = []
    while t < horizon_h:
        mean = mttr if state_down else mttf
        duration = float(rng.exponential(mean))
        if duration < 0.0:  # pragma: no cover - defensive
            duration = 0.0
        t_end = min(t + duration, horizon_h)
        if state_down and t_end > t:
            intervals.append((t, t_end))
        t = t_end
        state_down = not state_down
    return intervals


def simulate_year(
    rng: np.random.Generator,
    units: list[dict],
    load_curve_mw: np.ndarray,
) -> tuple[int, float]:
    """Simulate one chronological year, returning (loss-of-load hours, ENS MWh)."""
    load = np.asarray(load_curve_mw, dtype=float)
    n_hours = len(load)
    total_capacity = sum(u["capacity_mw"] * int(u["count"]) for u in units)
    available = np.full(n_hours, total_capacity, dtype=float)
    for unit in units:
        capacity = float(unit["capacity_mw"])
        for _ in range(int(unit["count"])):
            for start, end in _simulate_unit_outages(rng, unit, float(n_hours)):
                first = int(math.ceil(start - 1e-12))
                last = int(math.ceil(end - 1e-12))
                first = max(0, min(first, n_hours))
                last = max(0, min(last, n_hours))
                if last > first:
                    available[first:last] -= capacity
    deficit = load - available
    hours = int(np.sum(deficit > 0.0))
    ens = float(np.sum(np.maximum(deficit, 0.0)))
    return hours, ens


def sequential_monte_carlo(
    units: list[dict],
    load_curve_mw: np.ndarray,
    *,
    years: int = 2000,
    seed: int = 20190809,
    track_every: int = 10,
) -> dict:
    """Sequential Monte Carlo over independent years with a fixed seed.

    Returns annual samples, mean, standard deviation, 95 % confidence interval
    and a running convergence history. The confidence interval uses the normal
    approximation with the sample standard deviation of annual indices.
    """
    if years < 2:
        raise ValueError("years must be at least 2")
    rng = np.random.default_rng(seed)
    lole_samples = np.empty(years, dtype=float)
    eens_samples = np.empty(years, dtype=float)
    history: list[dict] = []
    for year in range(1, years + 1):
        hours, ens = simulate_year(rng, units, load_curve_mw)
        lole_samples[year - 1] = hours
        eens_samples[year - 1] = ens
        if year % track_every == 0 or year == 1:
            n = year
            lol_mean = float(np.mean(lole_samples[:n]))
            eens_mean = float(np.mean(eens_samples[:n]))
            lol_se = float(np.std(lole_samples[:n], ddof=1) / math.sqrt(n)) if n > 1 else 0.0
            eens_se = float(np.std(eens_samples[:n], ddof=1) / math.sqrt(n)) if n > 1 else 0.0
            history.append(
                {
                    "years": n,
                    "lole_mean_h": lol_mean,
                    "lole_ci_low_h": lol_mean - 1.96 * lol_se,
                    "lole_ci_high_h": lol_mean + 1.96 * lol_se,
                    "eens_mean_mwh": eens_mean,
                    "eens_ci_low_mwh": eens_mean - 1.96 * eens_se,
                    "eens_ci_high_mwh": eens_mean + 1.96 * eens_se,
                }
            )
    lole_mean = float(np.mean(lole_samples))
    eens_mean = float(np.mean(eens_samples))
    lole_se = float(np.std(lole_samples, ddof=1) / math.sqrt(years))
    eens_se = float(np.std(eens_samples, ddof=1) / math.sqrt(years))
    return {
        "years": years,
        "seed": seed,
        "lole_mean_h": lole_mean,
        "lole_std_h": float(np.std(lole_samples, ddof=1)),
        "lole_ci_low_h": lole_mean - 1.96 * lole_se,
        "lole_ci_high_h": lole_mean + 1.96 * lole_se,
        "eens_mean_mwh": eens_mean,
        "eens_std_mwh": float(np.std(eens_samples, ddof=1)),
        "eens_ci_low_mwh": eens_mean - 1.96 * eens_se,
        "eens_ci_high_mwh": eens_mean + 1.96 * eens_se,
        "lole_samples": lole_samples,
        "eens_samples": eens_samples,
        "history": history,
    }


def two_unit_hand_example() -> dict:
    """Worked two-unit example: 100 MW at FOR 0.1 and 50 MW at FOR 0.2.

    Constant load 120 MW for one hour. States: both up (150 MW, p=0.72), only
    100 MW unit up (p=0.18, deficit 20 MW), only 50 MW unit up (p=0.08,
    deficit 70 MW), both down (p=0.02, deficit 120 MW). Hence LOLP = 0.28 and
    EENS = 11.6 MWh for the hour.
    """
    units = [
        {
            "capacity_mw": 100.0,
            "count": 1,
            "forced_outage_rate": 0.1,
            "mttf_h": 900.0,
            "mttr_h": 100.0,
        },
        {
            "capacity_mw": 50.0,
            "count": 1,
            "forced_outage_rate": 0.2,
            "mttf_h": 400.0,
            "mttr_h": 100.0,
        },
    ]
    exact = exact_adequacy(units, np.array([120.0]))
    table = capacity_outage_table(units)
    return {
        "units": units,
        "load_mw": 120.0,
        "exact": exact,
        "outage_table": table.rows(),
    }
