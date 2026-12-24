"""Loading of the raw CSV and MATPOWER files.

All file access in the package is confined to this module. Numerical modules
take plain arrays or dataclasses so that they can be ported or tested without
the repository layout.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from .constants import DATA_DIR, RTS_PEAK_LOAD_MW

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True)
class FrequencyRecord:
    """One-second frequency measurements from a GB data file."""

    date: str
    timestamps: tuple[datetime, ...]
    frequency_hz: np.ndarray

    def seconds_relative_to(self, origin: datetime) -> np.ndarray:
        """Return sample times in seconds relative to ``origin``."""
        return np.array(
            [(stamp - origin).total_seconds() for stamp in self.timestamps],
            dtype=float,
        )


def parse_timestamp(text: str) -> datetime:
    """Parse the NESO timestamp format ``YYYY-MM-DD HH:MM:SS +HHMM``."""
    return datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S %z")


def parse_time_of_day_seconds(text: str) -> float:
    """Convert ``HH:MM:SS`` or ``HH:MM:SS.fff`` to seconds after midnight."""
    parts = text.strip().split(":")
    if len(parts) != 3:
        raise ValueError(f"not a time of day: {text!r}")
    return int(parts[0]) * 3600.0 + int(parts[1]) * 60.0 + float(parts[2])


def load_gb_frequency(date: str, raw_dir: Path | None = None) -> FrequencyRecord:
    """Load a one-second GB frequency trace by date (``2019-07-01`` or ``2019-08-09``)."""
    directory = raw_dir if raw_dir is not None else DATA_DIR
    path = directory / f"gb_frequency_{date}.csv"
    stamps: list[datetime] = []
    values: list[float] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            stamps.append(parse_timestamp(row["dtm"]))
            values.append(float(row["f"]))
    return FrequencyRecord(date=date, timestamps=tuple(stamps), frequency_hz=np.array(values))


def load_gb_events(raw_dir: Path | None = None) -> list[dict]:
    """Load the 9 August 2019 event timeline and operator model inputs."""
    directory = raw_dir if raw_dir is not None else DATA_DIR
    path = directory / "gb_2019-08-09_events.csv"
    events: list[dict] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            timeline = row["time_bst"].strip()
            model_time = row["eso_model_time_bst"].strip()
            events.append(
                {
                    "event": row["event"].strip(),
                    "timeline_time_s": parse_time_of_day_seconds(timeline) if timeline else None,
                    "timeline_change_mw": (
                        float(row["infeed_change_mw"]) if row["infeed_change_mw"].strip() else None
                    ),
                    "timeline_basis": row["timeline_basis"].strip(),
                    "model_time_s": parse_time_of_day_seconds(model_time) if model_time else None,
                    "model_change_mw": (
                        float(row["eso_model_change_mw"])
                        if row["eso_model_change_mw"].strip()
                        else None
                    ),
                }
            )
    return events


def _value(text: str) -> float | None:
    text = text.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def load_gb_response_services(raw_dir: Path | None = None) -> list[dict]:
    """Load per-service GB 2019 response holding and 30 s delivery values."""
    directory = raw_dir if raw_dir is not None else DATA_DIR
    path = directory / "gb_2019_response_services.csv"
    services: list[dict] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            services.append(
                {
                    "service": row["service"].strip(),
                    "trigger_hz": _value(row["trigger_hz"]),
                    "delivery_time_s": _value(row["delivery_time_s"]),
                    "held_primary_mw": float(row["held_primary_mw_2019-08-09"]),
                    "held_secondary_mw": float(row["held_secondary_mw_2019-08-09"]),
                    "delivered_within_30s_mw": float(
                        row["delivered_within_30s_mw_2019-08-09"]
                    ),
                    "source": row["source"].strip(),
                }
            )
    return services


def load_system_conditions(raw_dir: Path | None = None) -> dict[str, dict]:
    """Load the system conditions table into a dictionary by quantity."""
    directory = raw_dir if raw_dir is not None else DATA_DIR
    path = directory / "gb_2019_system_conditions.csv"
    conditions: dict[str, dict] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            conditions[row["quantity"].strip()] = {
                "unit": row["unit"].strip(),
                "value_2019-08-09": _value(row["value_2019-08-09"]),
                "value_2019-07-01": _value(row["value_2019-07-01"]),
                "text_2019-08-09": row["value_2019-08-09"].strip(),
                "text_2019-07-01": row["value_2019-07-01"].strip(),
                "source": row["source"].strip(),
            }
    return conditions


def load_rts_units(raw_dir: Path | None = None) -> list[dict]:
    """Load IEEE RTS-79 generating unit groups with derived outage rates."""
    directory = raw_dir if raw_dir is not None else DATA_DIR
    path = directory / "rts_units.csv"
    units: list[dict] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            mttf = float(row["mttf_h"])
            mttr = float(row["mttr_h"])
            units.append(
                {
                    "capacity_mw": float(row["capacity_mw"]),
                    "count": int(row["count"]),
                    "mttf_h": mttf,
                    "mttr_h": mttr,
                    "forced_outage_rate": mttr / (mttf + mttr),
                }
            )
    return units


def load_rts_hourly_shapes(raw_dir: Path | None = None) -> dict[str, np.ndarray]:
    """Load the six RTS-79 hourly load shapes (percent of weekly peak)."""
    directory = raw_dir if raw_dir is not None else DATA_DIR
    path = directory / "rts_hourly.csv"
    columns: dict[str, list[float]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for name in reader.fieldnames or []:
            if name != "hour":
                columns[name] = []
        rows = list(reader)
    for row in sorted(rows, key=lambda r: int(r["hour"])):
        for name in columns:
            columns[name].append(float(row[name]))
    return {name: np.array(values) for name, values in columns.items()}


def load_rts_load_curve(
    peak_mw: float = RTS_PEAK_LOAD_MW,
    raw_dir: Path | None = None,
) -> np.ndarray:
    """Build the 8,736-hour IEEE RTS-79 load curve in MW.

    Weeks 1-8 and 44-52 are winter, weeks 18-30 are summer and the remaining
    weeks are spring/fall. Each week starts on Monday. Weekday loads use
    Monday to Friday, weekend loads Saturday and Sunday.
    """
    directory = raw_dir if raw_dir is not None else DATA_DIR
    weekly: dict[int, float] = {}
    with (directory / "rts_weekly.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            weekly[int(row["week"])] = float(row["percent_of_annual_peak"])
    daily: dict[str, float] = {}
    with (directory / "rts_daily.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            daily[row["day"].strip()] = float(row["percent_of_weekly_peak"])
    hourly = load_rts_hourly_shapes(directory)
    if len(weekly) != 52 or set(weekly) != set(range(1, 53)):
        raise ValueError("weekly load table must contain weeks 1..52")
    if len(hourly["winter_weekday"]) != 24:
        raise ValueError("hourly load table must contain 24 hours")
    loads: list[float] = []
    for week in range(1, 53):
        if week <= 8 or week >= 44:
            season = "winter"
        elif 18 <= week <= 30:
            season = "summer"
        else:
            season = "spring_fall"
        for day_index, day_name in enumerate(DAY_NAMES):
            weekend = day_index >= 5
            shape = hourly[f"{season}_{'weekend' if weekend else 'weekday'}"]
            week_factor = weekly[week] / 100.0
            day_factor = daily[day_name] / 100.0
            for hour_index in range(24):
                loads.append(
                    peak_mw * week_factor * day_factor * shape[hour_index] / 100.0
                )
    curve = np.array(loads, dtype=float)
    if len(curve) != 8736:
        raise ValueError(f"expected 8736 hourly loads, got {len(curve)}")
    return curve


def load_matpower_text(
    name: str = "pglib_opf_case24_ieee_rts.m", raw_dir: Path | None = None
) -> str:
    """Read a MATPOWER case file as text."""
    directory = raw_dir if raw_dir is not None else DATA_DIR
    return (directory / name).read_text(encoding="utf-8")


def load_branch_outage_data(raw_dir: Path | None = None) -> list[dict]:
    """Load the branch outage rate table for area A of IEEE RTS-96."""
    directory = raw_dir if raw_dir is not None else DATA_DIR
    path = directory / "rts_branch_outages.csv"
    rows: list[dict] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            rows.append(
                {
                    "branch_id": row["branch_id"].strip(),
                    "from_bus": int(row["from_bus"]),
                    "to_bus": int(row["to_bus"]),
                    "length_miles": float(row["length_miles"]),
                    "permanent_outages_per_year": float(row["permanent_outages_per_year"]),
                    "permanent_duration_h": float(row["permanent_duration_h"]),
                    "transient_outages_per_year": float(row["transient_outages_per_year"]),
                }
            )
    return rows
