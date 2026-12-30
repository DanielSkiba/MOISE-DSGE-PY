"""Reproduce the finite-sample experiment in §5.1, pp. 62–66, at fixed posterior means.

From the repository root:
    python tools/replication/simulate_moments.py --out build/moments
    python tools/replication/simulate_moments.py --initial steady --seed 2012

Optional CSV output includes Table 6 comparisons, the paired runs of footnotes
43–44 and the model bands of Figure 4. No historical observations are generated.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import moise  # noqa: E402

PERIODS = 72
TABLE6 = {
    r"$\Delta C$": "Delta_C", r"$\Delta X$": "Delta_X", r"$\Delta I$": "Delta_I_NI",
    r"$\Delta IM$": "Delta_IM", r"$\Delta Y$": "Delta_Y", r"$\Delta P_{c}$": "Delta_P_C",
    r"$\Delta S$": "Delta_S", r"$r^{OB}$": "r_OB", r"$\Delta W$": "Delta_W",
    r"$\Delta N$": "Delta_N", r"$s_{CA}$": "S_CA",
}
FIGURE4 = ("r_OB", "Delta_P_C", "Delta_S", "Delta_W", "Delta_Y", "Delta_X")


def table6() -> dict[str, dict[str, str]]:
    with (ROOT / "docs/paper/data/table6_moments.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if sorted(r["Variable"] for r in rows) != sorted(TABLE6):
        raise moise.ModelError("Table 6 must contain each of the 11 observable symbols exactly once")
    return {TABLE6[r["Variable"]]: r for r in rows}


def experiment(sol: moise.Solution, samples: int, seed: int, initial: str) -> dict[str, dict[str, np.ndarray]]:
    """Simulate in percent. Share all unaffected shocks, including pre-sample history."""
    names = list(TABLE6.values())
    common = [s for s in sol.system.shocks if s not in ("eta_DINV", "eta_DRP")]
    # Independent contributions add in a linear model. Include the intercept only once.
    streams = np.random.SeedSequence(seed).spawn(3)
    base, inv, drp = [
        moise.simulate_paths(sol, PERIODS, samples, seed=stream, initial=initial, variables=names, shocks=group)
        for group, stream in zip((common, ["eta_DINV"], ["eta_DRP"]), streams)
    ]
    runs = {"baseline": {}, "no_inventory": {}, "no_drp": {}}
    for v in names:
        center = sol.ybar[sol.index(v)]
        no_drp = base[v] + (inv[v] - center)
        runs["no_drp"][v] = 100 * no_drp
        runs["no_inventory"][v] = 100 * (base[v] + (drp[v] - center))
        runs["baseline"][v] = 100 * (no_drp + (drp[v] - center))
    return runs


def moments(paths: dict[str, np.ndarray]) -> dict[tuple[str, str], np.ndarray]:
    """Quantiles across samples of each within-sample statistic, Table 6, p. 65."""
    out = {}
    for name, x in paths.items():
        out[name, "Mean"] = np.percentile(x.mean(axis=1), [5, 50, 95])
        out[name, "Standard Deviation"] = np.percentile(x.std(axis=1, ddof=1), [5, 50, 95])
    return out


def correlations(paths: dict[str, np.ndarray]) -> dict[tuple[str, str, int], np.ndarray]:
    """Figure 4, p. 63. Correlate row(t) with column(t-k) on their overlap in each sample."""
    data = np.stack([paths[name] for name in FIGURE4], axis=1)

    def normalize(x):
        centered = x - x.mean(axis=2, keepdims=True)
        length = np.linalg.norm(centered, axis=2, keepdims=True)
        if np.any(length == 0):
            i, j, _ = np.argwhere(length == 0)[0]
            raise moise.SolveError(f"undefined correlation for constant {FIGURE4[j]} in sample {i}")
        return centered / length

    out = {}
    for k in range(6):
        now, lagged = normalize(data[:, :, k:]), normalize(data[:, :, :data.shape[2] - k])
        corr = now @ lagged.transpose(0, 2, 1)
        quantiles = np.percentile(corr, [5, 50, 95], axis=0)
        for i, row in enumerate(FIGURE4):
            for j, col in enumerate(FIGURE4):
                out[row, col, k] = quantiles[:, i, j]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--samples", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=2012)
    parser.add_argument("--initial", choices=("stationary", "steady"), default="stationary")
    parser.add_argument("--out", type=Path, help="directory for moments.csv and correlations.csv")
    args = parser.parse_args()
    if args.samples < 1 or args.seed < 0:
        raise ValueError("samples must be positive and seed nonnegative")
    model = moise.load(param_set="posterior_mean")
    runs = experiment(moise.solve(model.linear_system()), args.samples, args.seed, args.initial)
    stats = {key: moments(paths) for key, paths in runs.items()}
    paper = table6()
    print(f"Posterior means | {args.samples} samples x {PERIODS} quarters | {args.initial} | seed {args.seed}")
    print("Observable         Mean (5%, median, 95%)    SD (5%, median, 95%)     Median gaps (pp)")
    records = []
    for v, row in paper.items():
        values, gaps = [], []
        for stat in ("Mean", "Standard Deviation"):
            target = np.array([float(row[f"{stat} {col}"]) for col in ("5%", "Median", "95%")])
            actual = stats["baseline"][v, stat]
            values.extend(actual)
            gaps.append(actual[1] - target[1])
            records.append([v, stat, *actual, *target, *(actual - target), float(row[f"{stat} data"]),
                            *stats["no_inventory"][v, stat], *stats["no_drp"][v, stat]])
        print(f"{v:15}" + "".join(f"{x:8.3f}" for x in values) + "  " + "".join(f"{x:+10.3f}" for x in gaps))
    print("Matched simulations excluding one shock (5%, median, 95%)")
    for case, name, stat in (("no_inventory", "Delta_Y", "Standard Deviation"),
                             ("no_inventory", "Delta_N", "Standard Deviation"), ("no_drp", "r_OB", "Mean")):
        print(case, name, stat, np.round(stats[case][name, stat], 3))
    if args.out:
        bands = correlations(runs["baseline"])
        args.out.mkdir(parents=True, exist_ok=True)
        settings = [args.samples, PERIODS, args.seed, args.initial]
        fields = ["samples", "periods", "seed", "initial"]
        with (args.out / "moments.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            cols = [f"{name}_p{q}" for name in ("model", "paper", "gap_pp") for q in (5, 50, 95)]
            paired = [f"{name}_p{q}" for name in ("no_inventory", "no_drp") for q in (5, 50, 95)]
            writer.writerow(["variable", "statistic", *cols, "observed", *paired, *fields])
            writer.writerows([*record, *settings] for record in records)
        with (args.out / "correlations.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["variable_t", "variable_t_minus_k", "k", "p5", "p50", "p95", *fields])
            writer.writerows([*key, *band, *settings] for key, band in bands.items())


if __name__ == "__main__":
    try:
        main()
    except (argparse.ArgumentError, KeyError, OSError, ValueError, moise.SolveError) as exc:
        sys.exit(f"Moment simulation failed: {exc}")
