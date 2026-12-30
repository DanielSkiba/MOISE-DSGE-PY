"""Build an offline explorer of model-generated impulse responses.

From the repo root: python tools/replication/build_scenarios.py --out /tmp/moise.html
Open the resulting file in a browser. No server or third-party JavaScript is required.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import moise  # noqa: E402

TEMPLATE = ROOT / "web" / "scenarios.html"
MARKER = "__MOISE_RESPONSES__"


def build_data() -> dict:
    """Solve once at the posterior mean and scale one-SD paths into the model's reporting units."""
    model = moise.load(param_set="posterior_mean", blocks_excluded=("measurement",))
    solution = moise.solve(model.linear_system())
    reporting = model.spec["reporting"]
    # Table 7 identifies the structural innovations, including those with no published IRF.
    names = [row["shock"] for row in reporting["variance_decomposition"]["shocks"]]
    labels = {row["name"]: row["description"].split(" (")[0] for row in model.spec["shocks"]}
    sd = dict(zip(solution.system.shocks, solution.system.shock_std))
    irf = reporting["irf"]
    panels = irf["panels"]
    figures = {f["shock"]: f["figure"] for f in irf["figures"]}
    variables = [panel["variable"] for panel in panels]
    if irf["impact_quarter"] != 1 or len(set(variables)) != len(panels) or len(set(names)) != len(names):
        raise moise.ModelError("scenario reporting requires impact in Q1 and unique panel variables and shocks")
    shocks = {}
    for name in names:
        if name not in sd or not sd[name] > 0:
            raise moise.ModelError(f"{name}: missing or nonpositive structural shock standard deviation")
        paths = moise.impulse_response(solution, name, periods=irf["horizon"], variables=variables)
        shocks[name] = {
            "label": labels[name],
            "figure": figures.get(name),
            "sd": float(sd[name]),
            "paths": {p["variable"]: (paths[p["variable"]] * p["scale"]).tolist() for p in panels},
        }
    return {"horizon": irf["horizon"], "panels": panels, "shocks": shocks}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--out", type=Path, required=True, help="destination HTML file")
    out = parser.parse_args().out
    if out.resolve() == TEMPLATE.resolve() or out.suffix.lower() != ".html":
        raise ValueError("--out must be an HTML file other than the template")
    template = TEMPLATE.read_text(encoding="utf-8")
    if template.count(MARKER) != 1:
        raise ValueError(f"{TEMPLATE} must contain exactly one {MARKER} marker")
    data = json.dumps(build_data(), allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(template.replace(MARKER, data), encoding="utf-8")
    print(f"Wrote {out}")


if __name__ == "__main__":
    try:
        main()
    except (argparse.ArgumentError, KeyError, OSError, ValueError, moise.SolveError) as exc:
        sys.exit(f"Explorer build failed: {exc}")
