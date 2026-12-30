"""End-to-end smoke tests for the paper experiments and the offline explorer.

The Table 6 bounds allow Monte Carlo noise and rounding of model inputs.
The explorer uses the same 20-quarter dynamics as the full system, so 1e-8
in reporting units allows only numerical noise from solving two different QZ systems.
"""
import csv
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

import moise

ROOT = Path(__file__).resolve().parents[1]


def run_tool(name, out):
    subprocess.run([sys.executable, f"tools/replication/{name}.py", "--out", str(out)], cwd=ROOT, check=True)


def test_finite_samples_and_paired_shock_exclusions(tmp_path):
    run_tool("simulate_moments", tmp_path)
    with (tmp_path / "moments.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    moments = {(row["variable"], row["statistic"]): row for row in rows}
    assert len(rows) == len(moments) == 22
    for (var, stat), row in moments.items():
        assert (row["samples"], row["periods"], row["initial"], row["seed"]) == ("1000", "72", "stationary", "2012")
        for q in ("p5", "p50", "p95"):
            gap = float(row[f"model_{q}"]) - float(row[f"paper_{q}"])
            assert float(row[f"gap_pp_{q}"]) == pytest.approx(gap, abs=1e-12)
        if var != "r_OB":
            tol = 0.10 if stat == "Mean" else 0.20
            assert abs(float(row["gap_pp_p50"])) < tol, (var, stat)
    # Inventory volatility moves the entire SD interval for both variables (p. 66, fn. 43).
    for var in ("Delta_Y", "Delta_N"):
        row = moments[var, "Standard Deviation"]
        for q in ("p5", "p50", "p95"):
            assert float(row["observed"]) < float(row[f"no_inventory_{q}"]) < float(row[f"model_{q}"])
    # The rate interval shrinks without the domestic premium (p. 66, fn. 44).
    rate = moments["r_OB", "Mean"]
    assert float(rate["model_p5"]) < float(rate["no_drp_p5"]) < 4
    assert float(rate["model_p95"]) > float(rate["no_drp_p95"]) > 6
    assert float(rate["model_p50"]) == pytest.approx(5.03, abs=0.5)

    with (tmp_path / "correlations.csv").open(encoding="utf-8") as f:
        bands = {(r["variable_t"], r["variable_t_minus_k"], int(r["k"])):
                 [float(r[q]) for q in ("p5", "p50", "p95")] for r in csv.DictReader(f)}
    assert len(bands) == 6 * 6 * 6
    for (a, b, k), values in bands.items():
        assert -1 - 1e-12 <= values[0] <= values[1] <= values[2] <= 1 + 1e-12
        if k == 0:
            assert values == pytest.approx(bands[b, a, k], abs=1e-12)
            if a == b:
                assert values == pytest.approx([1, 1, 1], abs=1e-12)
    # Figure 4, p. 63. Reversing the lag changes the sign.
    assert bands["r_OB", "Delta_P_C", 1][0] > 0
    assert bands["Delta_P_C", "r_OB", 1][1] < 0


def test_explorer_embeds_full_model_responses_in_reporting_units(tmp_path):
    page = tmp_path / "scenarios.html"
    run_tool("build_scenarios", page)
    html = page.read_text(encoding="utf-8")
    assert "__MOISE_RESPONSES__" not in html
    data = json.loads(html.split('<script id="responses" type="application/json">')[1].split('</script>')[0])
    model = moise.load(param_set="posterior_mean")
    sol = moise.solve(model.linear_system())
    reporting = model.spec["reporting"]
    assert data["horizon"] == 20
    assert data["panels"] == reporting["irf"]["panels"]
    assert len(data["panels"]) == 12
    assert len(data["shocks"]) == 25
    assert set(data["shocks"]) == {r["shock"] for r in reporting["variance_decomposition"]["shocks"]}
    figures = {s["figure"]: k for k, s in data["shocks"].items() if s["figure"] is not None}
    assert figures == {f["figure"]: f["shock"] for f in reporting["irf"]["figures"]}
    # Independent recursion from a one-SD surprise and no other innovations.
    for name, shock in data["shocks"].items():
        k = sol.system.shocks.index(name)
        assert shock["sd"] == pytest.approx(sol.system.shock_std[k], abs=1e-12)
        path = [sol.Q[:, k] * shock["sd"]]
        for _ in range(1, data["horizon"]):
            path.append(sol.P @ path[-1])
        for panel in data["panels"]:
            v = panel["variable"]
            expected = np.array(path)[:, sol.index(v)] * panel["scale"]
            np.testing.assert_allclose(shock["paths"][v], expected, atol=1e-8, rtol=0, err_msg=f"{name}: {v}")
