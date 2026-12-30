"""D36 diagnostic at the published and a hypothetical persistence.

Shares and ratios allow half a unit in the last displayed place. Reconstructing
a paper share from two rounded outputs allows 0.01 percentage point. Reference
shocks share a numerator and do not represent independent trials.
"""
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMMAND = [sys.executable, "tools/replication/check_persistence.py"]


def test_persistence_changes_relative_propagation_without_rescaling_innovations():
    result = subprocess.run([*COMMAND, "--rho", "0.999", "--moments"], cwd=ROOT,
                            capture_output=True, text=True, check=True)
    base, other = result.stdout.split("Hypothetical ")
    assert "Published rho_DRP=0.99, eta_DRP SD=0.001" in base
    assert other.startswith("rho_DRP=0.999, eta_DRP SD=0.001")
    assert "0.610%, 2.300%, 24.485%" in base
    assert "0.644%, 2.300%, 74.340%" in other
    assert "r_OB Mean (%)" in base and "r_OB Mean (%)" in other
    assert "(unadjusted) [0.062, 9.998]%" in base
    assert "(h=4 scale) [-3.148, 13.209]%" in other
    for report, expected, ratio, coverage in [
        (base, [2.100, 7.606, 53.137], 25.71577, "0/18"),
        (other, [2.220, 7.618, 91.030], 229.77646, "17/18"),
    ]:
        rows = {fields[0]: fields[1:] for line in report.splitlines() if (fields := line.split())}
        for h, target in zip(("1", "4", "inf"), expected):
            paper, model, implied = map(float, rows[h])
            assert model == pytest.approx(target, abs=0.0005)
            # Changing only the innovation SD scales its variance contribution quadratically.
            weight = model * (implied / 0.001) ** 2
            assert 100 * weight / (100 - model + weight) == pytest.approx(paper, abs=0.01)
        assert float(rows["4->inf"][0]) == pytest.approx(ratio, abs=0.0005)
        assert rows["4->inf"][1:4] == ["224.530", "[214.672,", "235.044]"]
        assert rows["1->4"][-1] == "18/18"
        assert rows["1->inf"][-1] == rows["4->inf"][-1] == coverage


@pytest.mark.parametrize("rho", ["-1", "1", "nan", "inf"])
def test_persistence_rejects_invalid_or_nonstationary_values(rho):
    result = subprocess.run([*COMMAND, "--rho", rho], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 1
    assert "rho_DRP" in result.stderr
    assert not result.stdout
