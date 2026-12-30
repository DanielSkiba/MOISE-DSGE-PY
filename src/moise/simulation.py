"""Simulate independent Gaussian paths around a solved linear model's steady state."""
from __future__ import annotations

import numpy as np
import scipy.linalg as la

from .irf import _report_index
from .solve import Solution, SolveError


def _stationary_root(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Symmetric square root of the stationary covariance, including singular cases."""
    # QZ round-off can put an exact unit root just inside the unit circle.
    if np.max(np.abs(la.eigvals(A))) >= 1 - 1e-10:
        raise SolveError("stationary initialization requires transition roots below 1 - 1e-10 in modulus")
    cov = la.solve_discrete_lyapunov(A, B @ B.T)
    values, vectors = la.eigh((cov + cov.T) / 2)
    if values[0] < -1e-10 * np.max(np.abs(values)):
        raise SolveError("stationary covariance is not positive semidefinite")
    # A symmetric root avoids arbitrary eigenvector signs in seeded draws.
    return (vectors * np.sqrt(np.maximum(values, 0))) @ vectors.T


def simulate_paths(sol: Solution, periods: int, samples: int, *, seed: int | np.random.SeedSequence | None = None,
                   variables: list[str] | None = None, shocks: list[str] | None = None,
                   initial: str = "steady") -> dict[str, np.ndarray]:
    """Return levels including ybar, one (samples, periods) array per requested variable.

    Choose 'steady' to start at ybar or 'stationary' to draw the pre-sample state
    from its invariant Gaussian distribution. Only the listed shocks are active
    (default all), including during initialization. Stocks use beginning-of-period timing.
    """
    if sol.ybar is None:
        raise SolveError(f"no deterministic steady state to simulate around: {sol.steady_state_error}")
    for label, count in (("periods", periods), ("samples", samples)):
        if isinstance(count, bool) or not isinstance(count, (int, np.integer)) or count < 1:
            raise SolveError(f"{label} must be a positive integer")
    if initial not in ("steady", "stationary"):
        raise SolveError(f"unknown initial state {initial!r}, expected 'steady' or 'stationary'")
    sys = sol.system
    names = list(sys.reported) if variables is None else list(variables)
    active = sys.shocks if shocks is None else list(shocks)
    if not names or len(set(names)) != len(names):
        raise SolveError(f"expected unique, nonempty variable names, got {names}")
    if len(set(active)) != len(active):
        raise SolveError(f"duplicate shock in {active}")
    for shock in active:
        if shock not in sys.shocks:
            raise SolveError(f"unknown shock {shock!r}")
    indices = []
    shifts = []
    for name in names:
        try:
            index, shift = _report_index(sol, name)
        except ValueError as e:
            raise SolveError(f"unknown variable {name!r}") from e
        if shift not in (0, 1):
            raise SolveError(f"unsupported reporting shift {shift} for {name}")
        indices.append(index)
        shifts.append(shift)

    # Keep only columns feeding future periods and the requested output rows.
    # Use the same initial draws regardless of which variables the caller reports.
    stocks = [sol.index(name) for name, shift in sys.reported.values() if shift]
    states = np.union1d(np.flatnonzero(np.any(sol.P != 0, axis=0)), np.asarray(stocks, dtype=int))
    needed = np.union1d(states, indices)
    output = np.searchsorted(needed, indices)
    cols = [sys.shocks.index(s) for s in active]
    std = sys.shock_std[cols]
    for name, scale in zip(active, std):
        if not np.isfinite(scale) or scale < 0:
            raise SolveError(f"invalid shock standard deviation for {name}: {scale}")
    A = sol.P[np.ix_(needed, needed)]
    B = sol.Q[np.ix_(needed, cols)] * std
    rng = np.random.default_rng(seed)
    state = np.zeros((samples, len(needed)))
    if initial == "stationary" and len(states):
        pos = np.searchsorted(needed, states)
        root = _stationary_root(A[np.ix_(pos, pos)], B[pos])
        state[:, pos] = rng.standard_normal((samples, len(states))) @ root

    # The two time slices let a predetermined variable report the previous state.
    reported = np.empty((samples, periods + 1, len(names)))
    reported[:, 0] = state[:, output]
    for t in range(periods):
        state = state @ A.T + rng.standard_normal((samples, len(cols))) @ B.T
        reported[:, t + 1] = state[:, output]
    return {v: reported[:, 1 - shift:periods + 1 - shift, j] + sol.ybar[indices[j]]
            for j, (v, shift) in enumerate(zip(names, shifts))}
