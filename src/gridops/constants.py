"""Repository paths and physical constants."""

from __future__ import annotations

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parents[1]
_SOURCE_DATA = REPO_ROOT / "data" / "raw"
if _SOURCE_DATA.is_dir():
    DATA_DIR = _SOURCE_DATA
else:
    # Wheel or git installs carry the raw data inside the package.
    _PACKAGED = PACKAGE_DIR / "_data"
    DATA_DIR = _PACKAGED / "raw"

NOMINAL_FREQUENCY_HZ = 50.0
DEMAND_EFFECT_MW_AT_49_5_HZ = 350.0
REFERENCE_DEMAND_MW = 29000.0
LFDD_TRIGGER_HZ = 48.8
STATIC_TRIGGER_HZ = 49.7
STATIC_DELIVERY_S = 30.0
RESPONSE_FULL_AT_DEVIATION_HZ = 0.5

# IEEE RTS-79 reference values used by the adequacy benchmark.
RTS_PEAK_LOAD_MW = 2850.0
RTS_LOLE_PUBLISHED_H = 9.394
RTS_EENS_PUBLISHED_MWH = 1176.0
