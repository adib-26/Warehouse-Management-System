"""Holdout metrics and benchmark analysis.

The forecast API and ``scripts/benchmark_m5.py`` both score models with these
functions, so the numbers in the saved runs and in the published benchmark
report come from the same code.

Conventions
-----------
* WAPE pools absolute error over pooled actual demand, so high-volume series
  carry more weight. It is undefined when the holdout has no demand.
* MASE divides a series' MAE by the in-sample one-step naive MAE over the
  whole training range. The aggregate is the mean of the defined values.
* RMSSE follows the M5 competition: squared errors are scaled by the mean
  squared one-step change of the training data from the first sale onward.
  The aggregate is the unweighted mean over series with a defined scale.
* Bias is mean prediction minus actual, so a positive value overforecasts.
"""

import math

import numpy as np


DEMAND_PATTERNS = ("smooth", "erratic", "intermittent", "lumpy", "no_demand")
# Syntetos, Boylan and Croston (2005) cut-offs for demand classification.
ADI_CUTOFF = 1.32
CV2_CUTOFF = 0.49
PATTERN_WINDOW_DAYS = 365
BOOTSTRAP_REPLICATES = 2000
BOOTSTRAP_SEED = 20160522
HIGHLIGHT_COUNT = 5


def naive_mae_scale(training_sales) -> float | None:
    """One-step naive in-sample MAE used to scale MASE."""
    if len(training_sales) < 2:
        return None
    scale = sum(
        abs(float(current) - float(previous))
        for previous, current in zip(training_sales, training_sales[1:])
    ) / (len(training_sales) - 1)
    return scale if scale > 0 else None


def rmsse_scale(training_sales) -> float | None:
    """M5 RMSSE denominator: mean squared one-step change from the first sale."""
    values = np.asarray(training_sales, dtype=np.float64)
    positive = np.flatnonzero(values > 0)
    if positive.size == 0:
        return None
    active = values[positive[0] :]
    if active.size < 2:
        return None
    scale = float(np.mean(np.diff(active) ** 2))
    return scale if scale > 0 else None


def evaluate_holdout(predictions, actual_sales, training_sales) -> dict:
    """Series-level metrics for the exact predictions saved for a holdout."""
    if len(predictions) != len(actual_sales) or not predictions:
        raise ValueError(
            "predictions and actual_sales must have the same nonzero length"
        )
    errors = [
        float(prediction) - float(actual)
        for prediction, actual in zip(predictions, actual_sales)
    ]
    absolute_error_total = sum(abs(error) for error in errors)
    squared_error_total = sum(error**2 for error in errors)
    actual_demand_total = sum(float(value) for value in actual_sales)
    observation_count = len(actual_sales)
    mae = absolute_error_total / observation_count
    mse = squared_error_total / observation_count
    naive_scale = naive_mae_scale(training_sales)
    squared_scale = rmsse_scale(training_sales)
    return {
        "observation_count": observation_count,
        "actual_demand_total": actual_demand_total,
        "absolute_error_total": absolute_error_total,
        "squared_error_total": squared_error_total,
        "signed_error_total": sum(errors),
        "mae": mae,
        "rmse": math.sqrt(mse),
        "wape_pct": (
            100 * absolute_error_total / actual_demand_total
            if actual_demand_total > 0
            else None
        ),
        "bias": sum(errors) / observation_count,
        "mase": mae / naive_scale if naive_scale is not None else None,
        "naive_mae_scale": naive_scale,
        "rmsse": (
            math.sqrt(mse / squared_scale) if squared_scale is not None else None
        ),
        "rmsse_scale": squared_scale,
        "zero_demand_holdout": actual_demand_total == 0,
    }


def new_evaluation_totals() -> dict:
    return {
        "absolute_error_total": 0.0,
        "squared_error_total": 0.0,
        "signed_error_total": 0.0,
        "actual_demand_total": 0.0,
        "observation_count": 0,
        "series_count": 0,
        "zero_demand_series": 0,
        "mase_total": 0.0,
        "mase_series_count": 0,
        "rmsse_total": 0.0,
        "rmsse_series_count": 0,
    }


def add_evaluation_metrics(totals: dict, metrics: dict) -> None:
    for field in (
        "absolute_error_total",
        "squared_error_total",
        "signed_error_total",
        "actual_demand_total",
        "observation_count",
    ):
        totals[field] += metrics[field]
    totals["series_count"] += 1
    if metrics["zero_demand_holdout"]:
        totals["zero_demand_series"] += 1
    if metrics["mase"] is not None:
        totals["mase_total"] += metrics["mase"]
        totals["mase_series_count"] += 1
    if metrics.get("rmsse") is not None:
        totals["rmsse_total"] += metrics["rmsse"]
        totals["rmsse_series_count"] += 1


def summarize_evaluation_totals(totals: dict) -> dict:
    observations = totals["observation_count"]
    if not observations:
        return {
            "mae": None,
            "rmse": None,
            "wape_pct": None,
            "bias": None,
            "mase": None,
            "rmsse": None,
            "evaluated_series": 0,
            "zero_demand_series": 0,
            "mase_undefined_series": 0,
            "rmsse_undefined_series": 0,
            "observations": 0,
            "actual_demand_total": 0,
        }
    return {
        "mae": round(totals["absolute_error_total"] / observations, 4),
        "rmse": round(math.sqrt(totals["squared_error_total"] / observations), 4),
        "wape_pct": (
            round(
                100 * totals["absolute_error_total"] / totals["actual_demand_total"],
                4,
            )
            if totals["actual_demand_total"] > 0
            else None
        ),
        "bias": round(totals["signed_error_total"] / observations, 4),
        "mase": (
            round(totals["mase_total"] / totals["mase_series_count"], 4)
            if totals["mase_series_count"]
            else None
        ),
        "rmsse": (
            round(totals["rmsse_total"] / totals["rmsse_series_count"], 4)
            if totals["rmsse_series_count"]
            else None
        ),
        "evaluated_series": totals["series_count"],
        "zero_demand_series": totals["zero_demand_series"],
        "mase_undefined_series": (totals["series_count"] - totals["mase_series_count"]),
        "rmsse_undefined_series": (
            totals["series_count"] - totals["rmsse_series_count"]
        ),
        "observations": observations,
        "actual_demand_total": round(totals["actual_demand_total"], 2),
    }


def demand_pattern(training_sales, window_days: int = PATTERN_WINDOW_DAYS) -> str:
    """Classify recent demand as smooth, erratic, intermittent, or lumpy.

    ADI is the average interval between nonzero days and CV² is the squared
    coefficient of variation of the nonzero quantities, both measured from the
    first sale inside the trailing window.
    """
    values = np.asarray(training_sales[-window_days:], dtype=np.float64)
    positive = np.flatnonzero(values > 0)
    if positive.size == 0:
        return "no_demand"
    active = values[positive[0] :]
    sizes = active[active > 0]
    adi = active.size / sizes.size
    cv2 = float(np.var(sizes) / np.mean(sizes) ** 2) if sizes.size > 1 else 0.0
    if adi < ADI_CUTOFF:
        return "smooth" if cv2 < CV2_CUTOFF else "erratic"
    return "intermittent" if cv2 < CV2_CUTOFF else "lumpy"


def _round(value, digits=4):
    if value is None:
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    return round(value, digits)


def _percentile_interval(samples: np.ndarray) -> list | None:
    finite = samples[np.isfinite(samples)]
    if finite.size == 0:
        return None
    low, high = np.percentile(finite, [2.5, 97.5])
    return [_round(low, 2), _round(high, 2)]


class BenchmarkAccumulator:
    """Collect per-series holdout errors and build the benchmark report.

    The report answers the questions a reviewer asks of a forecasting claim:
    how much better the challenger is than each baseline, whether that gap is
    larger than resampling noise, how often it wins series by series, how the
    error grows with the horizon, where it wins or loses by demand pattern,
    and whether the pooled forecast tracks pooled demand.
    """

    def __init__(self, model_keys, forecast_dates):
        self.model_keys = tuple(model_keys)
        self.forecast_dates = [value.isoformat() for value in forecast_dates]
        horizon = len(self.forecast_dates)
        if not self.model_keys or not horizon:
            raise ValueError("At least one model and one forecast date are required")
        self.horizon = horizon
        self.actual_by_day = np.zeros(horizon)
        self.predicted_by_day = {key: np.zeros(horizon) for key in self.model_keys}
        self.absolute_by_day = {key: np.zeros(horizon) for key in self.model_keys}
        self.squared_by_day = {key: np.zeros(horizon) for key in self.model_keys}
        self.identities = []
        self.patterns = []
        self.actual_totals = []
        self.absolute_totals = {key: [] for key in self.model_keys}
        self.series_mae = {key: [] for key in self.model_keys}
        self.series_rmsse = {key: [] for key in self.model_keys}

    def add_series(
        self, identity: dict, pattern: str, actual_sales, predictions, metrics
    ):
        """Record one series. ``predictions`` and ``metrics`` are keyed by model."""
        actual = np.asarray(actual_sales, dtype=np.float64)
        if actual.size != self.horizon:
            raise ValueError("actual_sales must cover every forecast date")
        self.identities.append(identity)
        self.patterns.append(pattern)
        self.actual_totals.append(float(actual.sum()))
        self.actual_by_day += actual
        for key in self.model_keys:
            predicted = np.asarray(predictions[key], dtype=np.float64)
            error = predicted - actual
            self.predicted_by_day[key] += predicted
            self.absolute_by_day[key] += np.abs(error)
            self.squared_by_day[key] += error**2
            self.absolute_totals[key].append(float(np.abs(error).sum()))
            self.series_mae[key].append(float(metrics[key]["mae"]))
            rmsse = metrics[key].get("rmsse")
            self.series_rmsse[key].append(np.nan if rmsse is None else float(rmsse))

    @property
    def series_count(self) -> int:
        return len(self.identities)

    def _wape(self, key, mask=None):
        absolute = np.asarray(self.absolute_totals[key])
        actual = np.asarray(self.actual_totals)
        if mask is not None:
            absolute = absolute[mask]
            actual = actual[mask]
        total = actual.sum()
        return 100 * absolute.sum() / total if total > 0 else None

    def _horizon_curves(self):
        count = self.series_count
        curves = {}
        for key in self.model_keys:
            absolute = self.absolute_by_day[key]
            curves[key] = {
                "mae": [_round(value / count) for value in absolute],
                "rmse": [
                    _round(math.sqrt(value / count))
                    for value in self.squared_by_day[key]
                ],
                "wape_pct": [
                    _round(100 * error / actual, 2) if actual > 0 else None
                    for error, actual in zip(absolute, self.actual_by_day)
                ],
            }
        return {"days_ahead": list(range(1, self.horizon + 1)), "models": curves}

    def _daily_totals(self):
        return {
            "dates": self.forecast_dates,
            "actual": [_round(value, 2) for value in self.actual_by_day],
            "models": {
                key: [_round(value, 2) for value in self.predicted_by_day[key]]
                for key in self.model_keys
            },
        }

    def _segments(self):
        patterns = np.asarray(self.patterns)
        actual = np.asarray(self.actual_totals)
        segments = []
        for pattern in DEMAND_PATTERNS:
            mask = patterns == pattern
            if not mask.any():
                continue
            segments.append(
                {
                    "pattern": pattern,
                    "series": int(mask.sum()),
                    "actual_demand_total": _round(actual[mask].sum(), 2),
                    "models": {
                        key: {
                            "wape_pct": _round(self._wape(key, mask), 2),
                            "mae": _round(
                                np.asarray(self.series_mae[key])[mask].mean()
                            ),
                        }
                        for key in self.model_keys
                    },
                }
            )
        return segments

    def _comparison(self, challenger, baseline, indices):
        challenger_error = np.asarray(self.absolute_totals[challenger])
        baseline_error = np.asarray(self.absolute_totals[baseline])
        challenger_rmsse = np.asarray(self.series_rmsse[challenger])
        baseline_rmsse = np.asarray(self.series_rmsse[baseline])
        challenger_wape = self._wape(challenger)
        baseline_wape = self._wape(baseline)

        def relative(challenger_total, baseline_total):
            with np.errstate(divide="ignore", invalid="ignore"):
                return 100 * (1 - challenger_total / baseline_total)

        wape_improvement = (
            relative(challenger_error.sum(), baseline_error.sum())
            if baseline_error.sum() > 0
            else None
        )
        # Resample whole series with replacement. Both models see the same
        # draw, so the interval reflects which series were sampled, not noise
        # between two unrelated samples.
        wape_samples = relative(
            challenger_error[indices].sum(axis=1), baseline_error[indices].sum(axis=1)
        )

        rmsse_defined = np.isfinite(challenger_rmsse) & np.isfinite(baseline_rmsse)
        rmsse_comparison = None
        if rmsse_defined.any():
            challenger_mean = challenger_rmsse[rmsse_defined].mean()
            baseline_mean = baseline_rmsse[rmsse_defined].mean()
            defined_indices = np.flatnonzero(rmsse_defined)
            draws = defined_indices[
                np.random.default_rng(BOOTSTRAP_SEED + 1).integers(
                    0,
                    defined_indices.size,
                    size=(BOOTSTRAP_REPLICATES, defined_indices.size),
                )
            ]
            rmsse_comparison = {
                "challenger": _round(challenger_mean),
                "baseline": _round(baseline_mean),
                "relative_improvement_pct": _round(
                    relative(challenger_mean, baseline_mean), 2
                ),
                "ci95": _percentile_interval(
                    relative(
                        challenger_rmsse[draws].mean(axis=1),
                        baseline_rmsse[draws].mean(axis=1),
                    )
                ),
                "series": int(rmsse_defined.sum()),
            }

        challenger_mae = np.asarray(self.series_mae[challenger])
        baseline_mae = np.asarray(self.series_mae[baseline])
        tied = np.isclose(challenger_mae, baseline_mae, rtol=1e-9, atol=1e-9)
        wins = int(((challenger_mae < baseline_mae) & ~tied).sum())
        losses = int(((challenger_mae > baseline_mae) & ~tied).sum())
        ties = int(tied.sum())
        decided = wins + losses
        return {
            "wape_pct": {
                "challenger": _round(challenger_wape, 2),
                "baseline": _round(baseline_wape, 2),
                "difference_points": (
                    _round(baseline_wape - challenger_wape, 2)
                    if challenger_wape is not None and baseline_wape is not None
                    else None
                ),
                "relative_improvement_pct": _round(wape_improvement, 2),
                "ci95": _percentile_interval(wape_samples),
            },
            "rmsse": rmsse_comparison,
            "series_wins": wins,
            "series_losses": losses,
            "series_ties": ties,
            "series_win_rate_pct": _round(100 * wins / decided, 1) if decided else None,
        }

    def _highlights(self, challenger, baseline):
        saved = np.asarray(self.absolute_totals[baseline]) - np.asarray(
            self.absolute_totals[challenger]
        )
        order = np.argsort(saved, kind="stable")

        def row(index):
            return {
                **self.identities[index],
                "pattern": self.patterns[index],
                "actual_demand_total": _round(self.actual_totals[index], 2),
                "challenger_mae": _round(self.series_mae[challenger][index]),
                "baseline_mae": _round(self.series_mae[baseline][index]),
                "absolute_error_saved": _round(saved[index], 2),
            }

        gains = [
            row(int(index))
            for index in order[::-1][:HIGHLIGHT_COUNT]
            if saved[index] > 0
        ]
        losses = [
            row(int(index)) for index in order[:HIGHLIGHT_COUNT] if saved[index] < 0
        ]
        return {"baseline": baseline, "gains": gains, "losses": losses}

    def report(self, challenger: str, baselines) -> dict:
        """Build the JSON-safe benchmark analysis for ``challenger``."""
        if self.series_count == 0:
            raise ValueError("No series were recorded")
        if challenger not in self.model_keys:
            raise ValueError("challenger must be one of the recorded models")
        baselines = [
            key for key in baselines if key in self.model_keys and key != challenger
        ]
        indices = np.random.default_rng(BOOTSTRAP_SEED).integers(
            0, self.series_count, size=(BOOTSTRAP_REPLICATES, self.series_count)
        )
        versus = {
            baseline: self._comparison(challenger, baseline, indices)
            for baseline in baselines
        }
        ranked = sorted(
            (
                (self._wape(baseline), baseline)
                for baseline in baselines
                if self._wape(baseline) is not None
            ),
        )
        best_baseline = ranked[0][1] if ranked else None
        return {
            "challenger": challenger,
            "baselines": baselines,
            "best_baseline": best_baseline,
            "best_baseline_basis": "lowest pooled WAPE among the baselines",
            "series": self.series_count,
            "bootstrap": {
                "replicates": BOOTSTRAP_REPLICATES,
                "seed": BOOTSTRAP_SEED,
                "unit": "series resampled with replacement",
            },
            "versus": versus,
            "horizon": self._horizon_curves(),
            "daily_totals": self._daily_totals(),
            "segments": self._segments(),
            "highlights": (
                self._highlights(challenger, best_baseline) if best_baseline else None
            ),
        }
