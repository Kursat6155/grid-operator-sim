import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_required_repository_files_exist():
    required = [
        "pyproject.toml",
        "LICENSE",
        "CITATION.cff",
        "CONTRIBUTING.md",
        "CHANGELOG.md",
        ".gitignore",
        ".github/workflows/ci.yml",
        ".github/ISSUE_TEMPLATE/bug_report.md",
        ".github/ISSUE_TEMPLATE/feature_request.md",
        "README.md",
        "data/README.md",
        "docs/00_basics.md",
        "docs/01_frequency.md",
        "docs/02_adequacy.md",
        "docs/03_network_and_cascades.md",
        "docs/04_operating_the_grid.md",
        "docs/06_voltage_and_28_april.md",
        "docs/data.md",
        "docs/api.md",
        "docs/img/frequency_validation.png",
        "docs/img/adequacy_convergence.png",
        "docs/img/network_map_worst_n2.png",
        "docs/img/cascade_example.png",
        "docs/img/des_operator_tradeoff.png",
        "docs/img/des_crews_ramp.png",
        "docs/img/voltage_cascade.png",
        "docs/img/voltage_robustness.png",
        "setup.py",
        "MANIFEST.in",
        "tools/check_readme.py",
        "examples/example_frequency.py",
        "examples/example_adequacy.py",
        "examples/example_network.py",
        "examples/example_cascade.py",
        "examples/example_des.py",
        "examples/run_voltage_study.py",
        "src/gridops/__init__.py",
        "src/gridops/constants.py",
        "src/gridops/data.py",
        "src/gridops/frequency.py",
        "src/gridops/gb2019.py",
        "src/gridops/adequacy.py",
        "src/gridops/network.py",
        "src/gridops/cascade.py",
        "src/gridops/des.py",
        "src/gridops/operators.py",
        "src/gridops/crews.py",
        "src/gridops/voltage.py",
    ]
    for rel in required:
        assert (ROOT / rel).exists(), rel


def test_license_and_citation_metadata():
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Copyright (c) 2026 Kürşat Deniz" in license_text
    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    for token in [
        "cff-version: 1.2.0",
        "family-names: Deniz",
        "given-names: Kürşat",
        "version: 0.2.0",
        "date-released: 2026-12-29",
        "repository-code: https://github.com/Kursat6155/grid-operator-sim",
    ]:
        assert token in citation


def test_no_email_addresses_or_local_user_paths_in_public_files():
    skip_dirs = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"}
    public_root_md = {"CHANGELOG.md", "CONTRIBUTING.md", "README.md"}
    extensions = {".md", ".py", ".toml", ".yml", ".yaml", ".cff", ".txt"}
    email_pattern = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    local_path_pattern = re.compile(r"/Users/[A-Za-z0-9_.-]+")
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix not in extensions:
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.parent == ROOT and path.suffix == ".md" and path.name not in public_root_md:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert not email_pattern.search(text), f"email address in {path}"
        assert not local_path_pattern.search(text), f"local user path in {path}"


def test_results_files_exist_and_parse():
    results = ROOT / "results"
    names = [
        "frequency_results.json",
        "frequency_runs.csv",
        "frequency_calibration.csv",
        "frequency_inertia_sweep.csv",
        "adequacy_results.json",
        "adequacy_convergence.csv",
        "network_results.json",
        "network_validation.csv",
        "cascade_results.json",
        "cascade_n1.csv",
        "cascade_n2.csv",
        "cascade_worst_pairs.csv",
        "cascade_example.json",
        "des_results.json",
        "des_ordinary.csv",
        "des_storm.csv",
        "des_adequacy_samples.csv",
        "des_lodf_validation.csv",
        "des_ramp.csv",
        "des_crew.csv",
        "voltage_results.json",
    ]
    for name in names:
        assert (results / name).exists(), name
    freq = json.loads((results / "frequency_results.json").read_text(encoding="utf-8"))
    assert freq["calibration"]["best"]["tau_dynamic_s"] > 0
    adequacy = json.loads((results / "adequacy_results.json").read_text(encoding="utf-8"))
    assert abs(adequacy["exact"]["lole_hours_per_year"] - 9.394) < 0.001
    assert abs(adequacy["exact"]["eens_mwh_per_year"] - 1176.0) < 0.5
    network_results = json.loads((results / "network_results.json").read_text(encoding="utf-8"))
    assert network_results["validation"]["ac"]["converged"] is True
    cascade_results = json.loads((results / "cascade_results.json").read_text(encoding="utf-8"))
    assert cascade_results["levels"]["annual_peak"]["n2_count"] == 703
    assert cascade_results["levels"]["stressed_110pct"]["n2_count"] == 703
    des_results = json.loads((results / "des_results.json").read_text(encoding="utf-8"))
    assert des_results["adequacy_check"]["ci_contains_exact"] is True
    assert des_results["lodf_validation"]["n_compared"] == 37
    voltage_results = json.loads((results / "voltage_results.json").read_text(encoding="utf-8"))
    assert voltage_results["measures"]["none"]["mw_lost"] == 5010.0
    assert voltage_results["robustness"]["seed"] == 2025


def test_check_readme_script_passes():
    subprocess.run(
        [sys.executable, str(ROOT / "tools" / "check_readme.py")],
        cwd=ROOT,
        check=True,
    )


def test_public_wording_is_release_ready():
    forbidden = (
        ["Stage " + letter for letter in "ABC"]
        + ["stage " + letter for letter in "abc"]
        + ["wor" + "ker", "super" + "visor", "br" + "ief", "\\o" + "peratorname"]
    )
    skip_dirs = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"}
    for rel_root in ("README.md", "docs", "src", "examples", "tools", "tests"):
        target = ROOT / rel_root
        paths = [target] if target.is_file() else sorted(target.rglob("*"))
        for path in paths:
            if not path.is_file() or path.suffix not in {".md", ".py"}:
                continue
            if any(part in skip_dirs for part in path.parts):
                continue
            if path.resolve() == Path(__file__).resolve():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for term in forbidden:
                assert term not in text, (term, path)


def test_pyproject_has_release_metadata_and_dev_extra():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for token in [
        'name = "gridops"',
        'version = "0.2.0"',
        'readme = "README.md"',
        'dev = ["pytest", "ruff"]',
        "line-length = 100",
        'requires-python = ">=3.10"',
    ]:
        assert token in text, token
    assert (ROOT / "setup.py").exists()
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "data/raw/*" in manifest
