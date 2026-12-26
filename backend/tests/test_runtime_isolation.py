"""The application must never read the acceptance expectations or hardcode the acceptance outcome."""
import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "skyward"


def test_expectations_stay_outside_the_runtime():
    for f in PKG.rglob("*"):
        if f.is_file() and f.suffix in (".py", ".csv", ".json"):
            t = f.read_text()
            assert "ACCEPTANCE_CASE" not in t and "spec/" not in t, f


def test_no_hardcoded_acceptance_outcome_in_code():
    for f in PKG.rglob("*.py"):
        t = f.read_text()
        assert not re.search(r"99\.85|99\.95|Over by 5|savings_pct\s*[=:]\s*[\"']?20\b", t), f


def test_demo_fixture_contains_inputs_only():
    cols = (PKG / "demo_data" / "telemetry.csv").read_text().splitlines()[0]
    assert cols == "service,timestamp,requests,failures,cpu_pct,peak_rpm"
    assert not list((PKG / "demo_data").glob("*expected*"))
