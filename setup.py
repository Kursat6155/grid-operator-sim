"""Setuptools build hook that packages runtime data.

The static browser game and its exported JSON under web/ are intentionally not
part of the Python package or source distribution.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py

ROOT = Path(__file__).resolve().parent


class build_py(_build_py):
    """Copy raw data into the built package."""

    def run(self) -> None:
        super().run()
        raw_target = Path(self.build_lib) / "gridops" / "_data" / "raw"
        raw_target.mkdir(parents=True, exist_ok=True)
        for source in sorted((ROOT / "data" / "raw").iterdir()):
            if source.is_file():
                shutil.copy2(source, raw_target / source.name)


setup(cmdclass={"build_py": build_py})
