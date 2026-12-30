"""Diagnose the domestic premium's share of interest-rate variance (D36).

From the repo root:
    python tools/replication/check_persistence.py
    python tools/replication/check_persistence.py --rho 0.999 --moments

Argov et al. (2012), pp. 8 and 72, specify 0.99. The optional run is hypothetical.
For Table 7 (p. 69), compare (D_late/R_late)/(D_early/R_early), where D and R
are shares for the domestic premium and a reference shock. In a fixed linear model
with independent innovations the total variance cancels within each horizon and
the shock variances cancel across horizons. This need not hold for averaged shares.
"""
from __future__ import annotations

import argparse
import csv
from itertools import combinations
from math import sqrt
from pathlib import Path
from statistics import NormalDist
import sys

import numpy as np
import scipy.linalg as la

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
import moise  # noqa: E402
from tools.replication.simulate_moments import PERIODS, experiment, moments  # noqa: E402

TABLE = ROOT / "docs/paper/data/table7_variance_decomposition.csv"
HORIZONS = (1, 4, None)
DRP = "eta_DRP"
Shares = dict[str, tuple[float, ...]]


def read_table(model: moise.Model, path: Path = TABLE) -> Shares:
    """Read the 25 structural shock shares for r_OB in horizon order."""
    spec = model.spec["reporting"]["variance_decomposition"]
    labels = [v["table"] for v in spec["variables"] if v["variable"] == "r_OB"]
    names = {s["table"]: s["shock"] for s in spec["shocks"]}
    if len(labels) != 1 or len(spec["shocks"]) != 25 or len(names) != 25 or len(set(names.values())) != 25:
        raise moise.ModelError("Table 7 requires one r_OB mapping and 25 distinct shocks")
    paper = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if row["variable"] != labels[0]:
                continue
            shock = names.get(row["shock"])
            if shock is None or shock in paper:
                raise moise.ModelError(f"Table 7 r_OB: unknown or duplicate shock {row['shock']}")
            try:
                shares = tuple(float(row[k]) for k in ("h1", "h4", "h_inf"))
            except (TypeError, ValueError) as exc:
                raise moise.ModelError(f"Table 7 r_OB: invalid percentage for {shock}") from exc
            if not all(0 <= x <= 100 and round(x, 1) == x for x in shares):
                raise moise.ModelError(f"Table 7 r_OB: invalid percentage for {shock}")
            paper[shock] = shares
    missing = set(names.values()) - paper.keys()
    if missing:
        raise moise.ModelError(f"Table 7 r_OB: missing shocks {sorted(missing)}")
    for shock in (DRP, "eta_R"):
        if shock not in paper or not all(0 < x < 100 for x in paper[shock]):
            raise moise.ModelError(f"Table 7 r_OB: need shares strictly between 0 and 100 for {shock}")
    return paper


def ratio(shares: Shares, ref: str, i: int, j: int, offset: float = 0.0) -> float:
    """Use opposite rounding endpoints for the numerator and denominator."""
    d, r = shares[DRP], shares[ref]
    return (d[j] + offset) * (r[i] + offset) / ((d[i] - offset) * (r[j] - offset))


def rate_interval(sol: moise.Solution) -> tuple[float, float]:
    """Exact stationary central 90% interval of the 72-quarter mean of r_OB (percent)."""
    i = sol.index("r_OB")
    B = sol.Q * sol.system.shock_std
    # Lag k contributes twice for every pair (t, t+k) in the sample.
    cov = la.solve_discrete_lyapunov(sol.P, B @ B.T)[:, i]
    variance = PERIODS * cov[i]
    for k in range(1, PERIODS):
        cov = sol.P @ cov
        variance += 2 * (PERIODS - k) * cov[i]
    radius = NormalDist().inv_cdf(0.95) * sqrt(variance) / PERIODS
    return 100 * (sol.ybar[i] - radius), 100 * (sol.ybar[i] + radius)


def report(model: moise.Model, paper: Shares, label: str, with_moments: bool) -> None:
    """Compare unadjusted shares, then isolate a scale sensitivity using the four-quarter share."""
    sol = moise.solve(model.linear_system())
    vd = moise.variance_decomposition(sol, horizons=HORIZONS, variables=["r_OB"])
    totals = {h: sum(vd[h]["r_OB"][s] for s in paper) for h in HORIZONS}
    if not all(t > 0 for t in totals.values()):
        raise moise.ModelError("r_OB: no structural variance to decompose")
    shares = {}
    for shock in paper:
        row = tuple(100 * vd[h]["r_OB"][shock] / totals[h] for h in HORIZONS)
        if any(x > 0 and not 0 < y < 100 for x, y in zip(paper[shock], row)):
            raise moise.ModelError(f"r_OB: invalid model share for {shock}")
        shares[shock] = row
    sd = sol.system.shock_std[sol.system.shocks.index(DRP)]
    print(f"\n{label} rho_DRP={model.values['rho_DRP']}, eta_DRP SD={sd:g}")
    print("Horizon    Paper %    Model %    Implied SD (each horizon fitted separately)")
    for h, x, y in zip(HORIZONS, paper[DRP], shares[DRP]):
        implied = sd * sqrt(x * (100 - y) / (y * (100 - x)))
        print(f"{h or 'inf'!s:>7} {x:10.1f} {y:10.3f} {implied:13.7f}")

    # Hold the four-quarter share fixed, then predict the two remaining horizons.
    x, y = paper[DRP][1], shares[DRP][1]
    multiplier = x * (100 - y) / (y * (100 - x))
    projected = [100 * z * multiplier / (100 - z + z * multiplier) for z in shares[DRP]]
    print(f"If scaled to h=4 alone (SD={sd * sqrt(multiplier):.7f}), shares at 1, 4, inf would be "
          + ", ".join(f"{z:.3f}%" for z in projected))

    if with_moments:
        # Linear propagation is independent of innovation scales. Draw new paths
        # with only this SD changed. No Table 6 value enters the calculation.
        overrides = {**model.overrides, DRP: sd * sqrt(multiplier)}
        adjusted = moise.Model(model.spec, param_set="posterior_mean", overrides=overrides)
        alternative = moise.solve(adjusted.linear_system())
        runs = experiment(alternative, 1000, 2012, "stationary")
        stats = moments(runs["baseline"])
        print("Sensitivity at that implied SD | Table 6, p. 65 | 1000 x 72, stationary, seed 2012 | p5, p50, p95")
        for stat in ("Mean", "Standard Deviation"):
            print(f"r_OB {stat} (%) " + ", ".join(f"{x:.3f}" for x in stats["r_OB", stat]))

        for tag, solution in (("unadjusted", sol), ("h=4 scale", alternative)):
            lo, hi = rate_interval(solution)
            print(f"Exact stationary 90% interval for mean r_OB ({tag}) [{lo:.3f}, {hi:.3f}]%")

    print("Pair     eta_R ratio    Paper [rounding bounds]       All references in bounds")
    for i, j in combinations(range(3), 2):
        bounds = {}
        for ref, row in paper.items():
            if ref != DRP and row[i] > 0 and row[j] > 0:
                bounds[ref] = (ratio(paper, ref, i, j, -0.05), ratio(paper, ref, i, j, 0.05))
        count = sum(lo <= ratio(shares, ref, i, j) <= hi for ref, (lo, hi) in bounds.items())
        lo, hi = bounds["eta_R"]
        pair = f"{HORIZONS[i]}->{HORIZONS[j] or 'inf'}"
        print(f"{pair:<7} {ratio(shares, 'eta_R', i, j):12.3f} {ratio(paper, 'eta_R', i, j):10.3f}"
              f" [{lo:.3f}, {hi:.3f}]     {count}/{len(bounds)}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--rho", type=float, help="also test a hypothetical stationary rho_DRP")
    parser.add_argument("--moments", action="store_true", help="simulate r_OB at the SD implied by h=4")
    args = parser.parse_args(argv)
    rho = args.rho
    if rho is not None and not -1 < rho < 1:
        raise moise.ModelError("rho_DRP must be finite and strictly between -1 and 1")
    model = moise.load(param_set="posterior_mean")
    paper = read_table(model)
    print("Table 7, p. 69 | r_OB | Posterior-mean parameters | Unadjusted shares use published SDs")
    print("Compare DRP/reference share ratios across horizons. Exclude printed zeros. Bounds allow +/-0.05 pp.")
    report(model, paper, "Published", args.moments)
    if rho is not None:
        other = moise.Model(model.spec, param_set="posterior_mean", overrides={"rho_DRP": rho})
        report(other, paper, "Hypothetical", args.moments)


if __name__ == "__main__":
    try:
        main()
    except (argparse.ArgumentError, KeyError, OSError, ValueError, moise.SolveError) as exc:
        sys.exit(f"Persistence check failed: {exc}")
