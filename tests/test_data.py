"""Tests for raw data loading and repository packaging paths."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from gridops import constants, data


def test_frequency_files_and_timestamps():
    july = data.load_gb_frequency("2019-07-01")
    august = data.load_gb_frequency("2019-08-09")
    assert len(july.frequency_hz) == 601
    assert len(august.frequency_hz) == 601
    assert july.timestamps[0] == datetime.fromisoformat("2019-07-01T08:25:00+01:00")
    assert august.timestamps[0] == datetime.fromisoformat("2019-08-09T16:50:00+01:00")
    assert august.frequency_hz.min() == pytest.approx(48.787)
    assert july.frequency_hz.min() == pytest.approx(49.62)
    seconds = august.seconds_relative_to(
        datetime.fromisoformat("2019-08-09T16:52:33+01:00")
    )
    assert seconds[0] == pytest.approx(-153.0)
    assert seconds[-1] == pytest.approx(447.0)
    assert np.allclose(np.diff(seconds), 1.0)


def test_system_conditions_and_events():
    conditions = data.load_system_conditions()
    assert conditions["demand"]["value_2019-08-09"] == pytest.approx(29.0)
    assert conditions["inertia"]["value_2019-07-01"] == pytest.approx(201.0)
    assert conditions["frequency_response_holding_primary"]["value_2019-07-01"] == pytest.approx(
        1087.0
    )
    assert conditions["demand_frequency_effect"]["value_2019-08-09"] == pytest.approx(350.0)
    assert conditions["lfdd_first_stage_trigger"]["value_2019-08-09"] == pytest.approx(48.8)
    events = data.load_gb_events()
    assert len(events) == 10
    lfdd = next(row for row in events if "Low frequency demand disconnection" in row["event"])
    assert lfdd["timeline_change_mw"] == pytest.approx(931.0)
    assert lfdd["model_change_mw"] == pytest.approx(350.0)
    assert lfdd["timeline_time_s"] == pytest.approx(16 * 3600 + 53 * 60 + 49.398, abs=1e-3)
    assert data.parse_time_of_day_seconds("16:53:49.398") == pytest.approx(
        16 * 3600 + 53 * 60 + 49.398, abs=1e-6
    )


def test_rts_units_and_outage_table_inputs():
    units = data.load_rts_units()
    assert len(units) == 9
    assert sum(unit["count"] for unit in units) == 32
    assert sum(unit["capacity_mw"] * unit["count"] for unit in units) == pytest.approx(3405.0)
    by_capacity = {unit["capacity_mw"]: unit for unit in units}
    assert by_capacity[12.0]["forced_outage_rate"] == pytest.approx(60.0 / 3000.0)
    assert by_capacity[400.0]["forced_outage_rate"] == pytest.approx(150.0 / 1250.0)
    assert by_capacity[400.0]["count"] == 2


def test_branch_outage_table_matches_case_order():
    rows = data.load_branch_outage_data()
    assert len(rows) == 38
    assert rows[0]["branch_id"] == "1"
    assert rows[0]["from_bus"] == 1 and rows[0]["to_bus"] == 2
    assert rows[9]["branch_id"] == "10" and rows[9]["from_bus"] == 6
    assert rows[10]["branch_id"] == "11" and rows[10]["from_bus"] == 7
    assert rows[-1]["branch_id"] == "34" and rows[-1]["to_bus"] == 22


def test_data_dir_exists_for_checkout_and_installed_package():
    assert constants.DATA_DIR.is_dir()
    assert (constants.DATA_DIR / "pglib_opf_case24_ieee_rts.m").is_file()
    assert (Path(__file__).resolve().parents[1] / "README.md").exists()
