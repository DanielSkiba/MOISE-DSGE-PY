"""Path timing, sampling and invariants of Gaussian linear models.

Tiny-model recurrences allow floating-point error only. The stationary variance
test uses a 4% tolerance (over four sampling standard errors at 25,000 paths).
"""
import numpy as np
import pytest

import moise


def model(rho=0.8):
    return moise.solve(moise.Model({
        "variables": [{"name": "k", "predetermined": True}, {"name": "x"}, {"name": "y"}],
        "shocks": [{"name": "e", "std": 2.0}, {"name": "u", "std": 0.5}],
        "equations": [
            {"id": "capital", "expr": f"k(+1) = {rho}*k + e"},
            {"id": "output", "expr": "x = 1 + k + u"},
            {"id": "other", "expr": "y = 2*x"},
        ],
    }).linear_system())


def test_one_path_matches_simulate_with_the_same_seed():
    sol = model()
    expected = moise.simulate(sol, 20, seed=11)
    paths = moise.simulate_paths(sol, 20, 1, seed=11)
    for v in expected:
        assert paths[v].shape == (1, 20)
        np.testing.assert_allclose(paths[v][0], expected[v], atol=1e-12, rtol=1e-12)


def test_predetermined_stock_and_intercept_at_stationarity():
    sol = model()
    paths = moise.simulate_paths(sol, 2, 25000, seed=32, initial="stationary", shocks=["e"])
    np.testing.assert_allclose(paths["x"], 1 + paths["k"], atol=1e-12, rtol=1e-12)
    assert paths["k"].var(axis=0) == pytest.approx([4 / (1 - 0.8**2)] * 2, rel=0.04)
    assert np.corrcoef(paths["k"].T)[0, 1] == pytest.approx(0.8, abs=0.015)
    subset = moise.simulate_paths(sol, 2, 25000, seed=32, initial="stationary", shocks=["e"], variables=["x"])
    np.testing.assert_allclose(paths["x"], subset["x"], atol=1e-12, rtol=1e-12)


def test_stationary_draws_reject_unit_root():
    with pytest.raises(moise.SolveError, match="stationary"):
        moise.simulate_paths(model(1), 4, 2, initial="stationary")


def test_empty_shock_list_gives_steady_state():
    sol = model()
    paths = moise.simulate_paths(sol, 4, 2, initial="stationary", shocks=[])
    np.testing.assert_allclose(paths["x"], 1, atol=1e-12, rtol=0)


@pytest.mark.parametrize("kwargs, message", [
    ({"periods": 0}, "periods"), ({"samples": -1}, "samples"), ({"initial": "cold"}, "cold"),
    ({"shocks": ["typo"]}, "typo"), ({"variables": ["typo"]}, "typo"), ({"shocks": ["e", "e"]}, "duplicate"),
])
def test_invalid_simulation_inputs(kwargs, message):
    with pytest.raises(moise.SolveError, match=message):
        moise.simulate_paths(model(), **{"periods": 4, "samples": 2, **kwargs})
