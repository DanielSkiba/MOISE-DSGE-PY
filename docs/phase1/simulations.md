# Reproducing the MOISE simulations

This independent reconstruction is not affiliated with the Bank of Israel. The experiments
illustrate the 2012 model and do not represent forecasts or positions of the Bank of Israel.
Equations and decisions still await human review.

The reference is [Argov et al. (2012), Discussion Paper 2012.06](https://boi.org.il/media/ybvpydng/dp12065e.pdf).
Pages below are printed pages. Add six for PDF pages. The scripts read the existing
[model](../../model/moise.yaml) and [machine-readable paper](../paper/README.md).
Run them from the repository root after `python -m pip install -e ".[dev]"`.

## Explore a shock

```bash
python tools/replication/build_scenarios.py --out build/moise.html
```

Open the file locally. For the monetary policy experiment in Figure 6, p. 74, select
**Interest rate** for A, choose **Run A alone** and inspect the interest rate and output.
The annualized rate rises about 0.62 percentage points on impact. The digitized paper curve
rises about 0.78. The paper averages responses over posterior draws (§6.2, p. 73). Here each
response uses a single vector of posterior means, including the printed shock standard
deviations. The original draws are unavailable. No curve is rescaled to match a target.

The builder solves the structural equations and embeds 25 × 12 × 20 model responses.
The browser scales and shifts them. B adds an independent surprise at the selected date.
The agents do not anticipate B. Two equal and opposite innovations to the same shock in
the same quarter cancel. This linear superposition is valid while model coefficients stay
fixed. Changing the policy rule would require solving the model again.

The 12 charts use the units in `reporting.irf`. The policy-rate chart uses the structural
rate in annualized percentage points. Table 6 instead uses the observable `r_OB` from
(305), p. 124. The real exchange rate uses (217), p. 112. Each CSV row identifies the
quarter, variable, units, both scenarios and both shock settings.

## Finite samples

```bash
python tools/replication/simulate_moments.py --out build/moments
python tools/replication/simulate_moments.py --initial steady --out build/steady
```

Following §5.1, p. 62, footnote 40 and Table 6, p. 65, the experiment uses the full
measurement and filtering block, posterior-mean parameters and 1,000 samples of 72 quarters.
It reports the 5th, 50th and 95th percentiles across samples. The seed (2012), sample SD
divisor (71), overlapping-pair Pearson correlations and initialization are replication
choices. Use `--seed` and `--samples` to study Monte Carlo error.

- `moments.csv` includes 22 comparisons, one mean and one SD per observable. Model minus
  paper gaps are in percentage points. The observed column comes from the existing CSV.
- `correlations.csv` contains 216 model intervals for Figure 4, p. 63. Each row pairs the
  first variable at t with the second at t−k, for k from 0 to 5. The data curve is not simulated.
- The paired runs remove the inventory shock or the domestic premium shock, including
  its pre-sample history. Three independent random streams separate these contributions
  from all other innovations. Each comparison reuses the same unaffected paths and
  includes the steady state once.

The default draws the pre-sample state from the invariant Gaussian distribution. Its
covariance solves the discrete Lyapunov equation. The alternative starts every path at
the deterministic steady state. With seed 2012 the stationary run gives a 90% interval
of about 0.13% to 9.74% for the sample mean policy rate. The steady start gives 1.75%
to 8.30%. Both miss the published interval. The exact stationary interval is 0.06% to
10.00%, which illustrates the sampling error even at 1,000 replications.

Removing inventory innovations reduces the median sample SD of output growth from 1.80%
to 1.63% and hours growth from 2.51% to 2.33%. Both observed SDs still lie below the new
intervals. Removing domestic premium innovations narrows the policy-rate mean interval to
2.91% through 7.20%. These directions agree with footnotes 43–44 on p. 66.

## Domestic premium persistence

```bash
python tools/replication/check_persistence.py
python tools/replication/check_persistence.py --rho 0.999 --moments
```

The domestic premium process uses 0.99 on pp. 8 and 72. At the published posterior means,
its share of policy-rate forecast-error variance reaches 53.14% in the long run, versus
75.5% in Table 7, p. 69 (D36). The diagnostic asks whether rounding innovation SDs could
explain the gap.

For any reference shock R, divide the domestic premium share D by R at each horizon, then
divide the later ratio by the earlier one. In a fixed linear model with independent shocks,
each share is its innovation variance times the sum of squared unit responses, divided by
total forecast-error variance. The total cancels within each horizon and the two innovation
variances cancel across horizons. Adjusting any set of shock SDs alone cannot change this
ratio. The argument need not apply to averages of shares across parameter draws.

Using the policy innovation as R, the four-quarter to infinite-horizon ratio is 25.72.
Table 7 implies a range of 214.67 to 235.04 after allowing each share to round by 0.05
percentage points. The printed calibration fits none of the 18 eligible comparisons.
The hypothetical persistence of 0.999 gives 229.78 and fits 17 of 18. These comparisons
share the same numerator and are correlated. References printed as zero are excluded.

**Persistence alone overshoots.** At 0.999 with the printed SD, the long-run share reaches
91.03%. A separate sensitivity calculation sets the innovation SD to reproduce only the
four-quarter share, holding all other SDs fixed. For target share x and model share y in
percent the SD multiplier is the square root of x(100−y) / [y(100−x)].

| Persistence | Implied SD | One quarter | Four quarters, fitted | Long run |
|---|---:|---:|---:|---:|
| Published 0.99 | 0.0005348 | 0.61% | 2.30% | 24.49% |
| Hypothetical 0.999 | 0.0005343 | 0.64% | 2.30% | 74.34% |

The optional `--moments` check also simulates the rate under these adjusted scales.
At 0.999 the median sample SD is 2.57%, close to Table 6. The exact stationary 90%
interval for the sample mean widens to −3.15% through 13.21%, but its center remains
5.03%. The exact calculation sums the autocovariances of the 72 observations, weighting
lag k by the number of pairs 72−k. It avoids selecting a seed for a closer result.

This is an exploratory sensitivity chosen after inspecting the discrepancy. It cannot
identify the original code or establish a typo. Both the model file and the browser
explorer retain 0.99 and the published posterior-mean shock SD of 0.001.
