"""Independent numerical checks of the posterior-mean model.

The direct solve uses the parsed equations with their original leads and lags,
before auxiliary variables, linear_system or QZ. It shares the model choices
and parser, so agreement does not validate the transcription. A remote zero
terminal deviation approximates the infinite horizon. Compare the first 20
quarters at 1e-8 in unscaled model units to allow for that boundary and round-off.
The same tolerance covers accumulated error in the 40-quarter stochastic paths.
Hand-computed identities allow 1e-10 in model units. Comparisons with digitized
posterior averages allow 0.01 in the indicated reporting units for the specific
normalized Figure 6 responses and the two Figure 13 output readings.
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest
from scipy import sparse
from scipy.sparse.linalg import splu

import moise
from moise import expr


@pytest.fixture(scope="module")
def model():
    return moise.load(param_set="posterior_mean")


@pytest.fixture(scope="module")
def solution(model):
    return moise.solve(model.linear_system())


def direct_paths(model, shocks, horizon):
    """Solve all calendar dates together for separate one-time surprises at date 0."""
    names = model.endogenous
    n = len(names)
    assert len(model.equations) == n
    columns = {name: i for i, name in enumerate(names)}
    stocks = {v for v in names if model.var_spec[v].get("predetermined")}
    rhs = np.zeros((horizon * n, len(shocks)))
    rows, cols, data = [], [], []
    for i, eq in enumerate(model.equations):
        for name, lag in sorted(expr.names(eq.node)):
            if name in model.values:
                assert lag == 0, (eq.id, name)
                continue

            # Symmetric differences remove the constant (steady-state) term.
            def residual(sign):
                return expr.evaluate(eq.node, lambda v, k: model.values.get(v, sign if (v, k) == (name, lag) else 0))

            coefficient = (residual(1) - residual(-1)) / 2
            if name in model.shock_spec:
                assert lag == 0, (eq.id, name)
                if name in shocks:
                    rhs[i, shocks.index(name)] = -coefficient * model.shock_std(name)
                continue
            # Known pre-sample and terminal deviations are zero. For a stock the
            # first unknown is its opening balance at date 1, not at date 0.
            assert name in columns, (eq.id, name)
            offset = lag - int(name in stocks)
            t = np.arange(max(0, -offset), min(horizon, horizon - offset))
            rows.append(t * n + i)
            cols.append((t + offset) * n + columns[name])
            data.append(np.full(len(t), coefficient))

    matrix = sparse.csc_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                               shape=(n * horizon, n * horizon))
    paths = splu(matrix).solve(rhs).reshape(horizon, n, len(shocks))
    for v in stocks:
        j = columns[v]
        paths[1:, j] = paths[:-1, j].copy()
        paths[0, j] = 0
    return paths


@pytest.fixture(scope="module")
def direct(model):
    shocks = [s["shock"] for s in model.spec["reporting"]["variance_decomposition"]["shocks"]]
    return shocks, direct_paths(model, shocks, horizon=500)[:40].copy()


def test_all_structural_shocks_against_direct_calendar_solve(model, solution, direct):
    shocks, expected = direct
    names = model.endogenous
    assert (len(shocks), len(names)) == (25, 143)
    for k, shock in enumerate(shocks):
        response = moise.impulse_response(solution, shock, periods=20, variables=names)
        actual = np.column_stack([response[v] for v in names])
        np.testing.assert_allclose(actual, expected[:20, :, k], rtol=0, atol=1e-8, err_msg=shock)


def test_repeated_surprises_match_direct_paths_without_anticipation(model, solution, direct):
    shocks, responses = direct
    periods, samples, seed = 40, 16, 271828
    # Draw once per quarter in the same order as simulate_paths. At date t, only
    # surprises through t are observable. Add up their independently solved effects.
    draws = np.random.default_rng(seed).standard_normal((periods, samples, len(shocks)))
    paths = moise.simulate_paths(solution, periods, samples, seed=seed, shocks=shocks, initial="steady")
    names = model.endogenous
    center = solution.ybar[[solution.index(v) for v in names]]
    for t in range(periods):
        expected = np.einsum("tsk,tvk->sv", draws[t::-1], responses[:t + 1])
        actual = np.column_stack([paths[v][:, t] for v in names]) - center
        np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-8, err_msg=f"quarter {t + 1}")


def figure(model, number):
    """Use the existing digitization. Quarter 1 is the impact date."""
    spec = model.spec["reporting"]["irf"]
    path, = [f["file"] for f in spec["figures"] if f["figure"] == number]
    root = Path(__file__).resolve().parents[1] / "docs/paper/data/irf"
    with (root / path).open(encoding="utf-8") as f:
        return {(r["panel_title"], int(r["quarter"])): float(r["value"])
                for r in csv.DictReader(f) if r["series"] == "mean"}


def test_policy_rule_feedback_on_a_100_bp_innovation(model, solution):
    """(259)–(265), pp. 118–119. The innovation is additive in quarterly rate units."""
    innovation = 0.01 / 4
    x = moise.impulse_response(solution, "eta_R", size=innovation, periods=41)
    p = model.values
    # At impact all lags and the independent inflation-target and technology shocks are zero.
    forward = np.mean(x["r"][20:40] - x["pi_C"][21:41])
    inflation = (x["pi_C"][0] + x["pi_C"][1]) / 4
    depreciation = x["s"][0] + x["pi_Y"][0] - x["pi_Y_star"][0]
    feedback = (1 - p["phi_R"]) * (forward + p["phi_Pi"] * inflation + p["phi_y"] * x["y"][0]
                                    + p["phi_DeltaS"] * depreciation)
    assert x["r"][0] == pytest.approx(innovation + feedback, abs=1e-10)
    assert 0 < x["r"][0] < innovation
    assert x["y"][1] < x["y"][0] < 0
    assert x["pi_C"][0] < 0 and depreciation < 0


def test_equal_impact_policy_transmission_against_figure_6(model, solution):
    """Scale each curve independently to a one-pp annualized rate increase (p. 74)."""
    data = figure(model, 6)
    baseline = moise.impulse_response(solution, "eta_R")
    size = model.shock_std("eta_R") / (400 * baseline["r"][0])
    x = moise.impulse_response(solution, "eta_R", size=size)
    assert 400 * x["r"][0] == pytest.approx(1, abs=1e-10)
    assert x["y"].argmin() == 1
    rate = data["Interest rate", 1]
    for name, panel, q in [("y", "Output", 2), ("c", "Consumption", 2), ("s", "Real exchange rate", 1)]:
        assert 100 * x[name][q - 1] == pytest.approx(data[panel, q] / rate, abs=0.01)
    year = sum(data["CPI inflation", q] for q in range(1, 5)) / rate
    assert 100 * x["pi_C"][:4].sum() == pytest.approx(year, abs=0.01)


def test_oil_reversal_against_figure_13(model, solution):
    """The oil process (290), p. 122, and the output sign reversal in Figure 13, p. 129."""
    data = figure(model, 13)
    x = moise.impulse_response(solution, "eta_OIL")
    innovation = model.shock_std("eta_OIL")
    assert x["p_OIL"][0] == pytest.approx(innovation, abs=1e-10)
    growth = model.values["c_OIL_m"] - model.values["c_OIL_Delta"]
    assert x["p_OIL"][1] == pytest.approx(growth * innovation, abs=1e-10)
    assert x["y"][1] > 0 > x["y"][4]
    for q in (2, 5):
        assert 100 * x["y"][q - 1] == pytest.approx(data["Output", q], abs=0.01)


def test_inflation_target_moves_the_reported_rate_differently(model, solution):
    """(260), p. 118 and (305), p. 124. A target innovation enters the observation adjustment."""
    x = moise.impulse_response(solution, "eta_Pibar", size=0.01 / 4)
    target = 0.01 * model.values["rho_barpi"] ** np.arange(20)
    np.testing.assert_allclose(4 * x["r"] - x["r_OB"], target, atol=1e-10, rtol=0)
    assert x["r"][0] > 0 > x["r_OB"][0]


def test_external_premium_transmission(solution):
    """Section 6.2, p. 77. Allow half a last printed decimal for depreciation and pass-through."""
    x = moise.impulse_response(solution, "eta_RPstar")
    assert 100 * x["dS"][0] == pytest.approx(2.3, abs=0.05)
    assert x["pi_C"][0] / x["dS"][0] == pytest.approx(0.18, abs=0.005)
    assert x["s"][0] > 0 and x["r"][0] > 0


def test_government_consumption_surprise_is_domestic(model, solution):
    """(251), p. 117, and the foreign block (286)–(290), p. 122."""
    x = moise.impulse_response(solution, "eta_G", size=0.01)
    np.testing.assert_allclose(x["g"], 0.01 * model.values["rho_G"] ** np.arange(20), atol=1e-10, rtol=0)
    assert x["y"][0] > 0 and x["n"][0] > 0
    for name in ("y_star", "r_star", "pi_Y_star", "im_star", "p_OIL"):
        np.testing.assert_allclose(x[name], 0, atol=1e-10, rtol=0, err_msg=name)


def test_domestic_premium_share_by_summing_squared_responses(model, solution, direct):
    """Table 7, p. 69. At 0.99 persistence, 4,096 quarters make tail error negligible.

    Compare contributions among structural innovations only. The tolerance of
    1e-7 pp allows for rounding in two ways of summing a long series of squares.
    """
    shocks, paths = direct
    i = solution.index("r_OB")
    reported = model.endogenous.index("r_OB")
    k = shocks.index("eta_DRP")
    cols = [solution.system.shocks.index(s) for s in shocks]
    h_to_share = moise.variance_decomposition(solution, variables=["r_OB"])
    # Finite horizons use the direct calendar solution. For the infinite horizon
    # iterate the transition, independently of the solver's covariance doubling.
    impacts = solution.Q[:, cols] * solution.system.shock_std[cols]
    keep = np.flatnonzero(np.any(solution.P != 0, axis=0))
    transition = solution.P[:, keep]
    total = np.zeros(len(shocks))
    for _ in range(4096):
        total += impacts[i] ** 2
        impacts = transition @ impacts[keep]
    for h in (1, 4, None):
        variance = total if h is None else (paths[:h, reported, :] ** 2).sum(axis=0)
        shares = h_to_share[h]["r_OB"]
        share = 100 * shares["eta_DRP"] / sum(shares[s] for s in shocks)
        assert share == pytest.approx(100 * variance[k] / variance.sum(), abs=1e-7)
