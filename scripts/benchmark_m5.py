"""Reproduce the M5 forecasting benchmark from the committed 1,000-series sample.

This runs the fixed splits of ``POST /v1/forecasts/m5-evaluations`` without a
database, using the same model and scoring code as the API:

* 7-, 14-, and 30-day rolling averages
* seasonal naive (each day repeats the same weekday of the final week)
* ARIMA(1,1,1) with the API's 7-day fallback rules
* one global LightGBM model, direct multi-horizon

The development split ends at d_1885, one of the three cutoffs used to choose
LightGBM's settings. The final split was scored only after they were fixed.

    python scripts/benchmark_m5.py                      # both splits
    python scripts/benchmark_m5.py --experiment final   # one split
    python scripts/benchmark_m5.py --output docs/benchmarks

Run it with the backend environment, for example ``backend/.venv/bin/python``.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import date, datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import platform
import sys
import time
import zlib


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import numpy as np  # noqa: E402

from forecast_evaluation import (  # noqa: E402
    BenchmarkAccumulator,
    add_evaluation_metrics,
    demand_pattern,
    evaluate_holdout,
    new_evaluation_totals,
    summarize_evaluation_totals,
)
from forecasting_models import (  # noqa: E402
    ARIMA_MIN_NONZERO_DAYS,
    arima_forecast_with_fallback,
    rolling_average_forecast,
    seasonal_naive_forecast,
)
from lightgbm_forecasting import forecast_panel  # noqa: E402
from m5_protocol import (  # noqa: E402
    M5_DAY_ONE,
    M5_EVALUATION_EXPERIMENTS,
    m5_evaluation_protocol,
    m5_evaluation_window,
    m5_series_statics,
)


DEFAULT_SALES = (
    ROOT / "datasets" / "m5" / "sample" / "m5_sample_1000_daily_sales.csv.gz"
)
DEFAULT_OUTPUT = ROOT / "docs" / "benchmarks"
MODELS = (
    ("rolling_average_7d", "7-day rolling average"),
    ("rolling_average_14d", "14-day rolling average"),
    ("rolling_average_30d", "30-day rolling average"),
    ("seasonal_naive_7d", "Seasonal naive (weekly)"),
    ("arima_with_fallback", "ARIMA(1,1,1) + 7-day fallback"),
    ("lightgbm", "LightGBM (global, direct)"),
)
BASELINES = tuple(key for key, _ in MODELS if key != "lightgbm")
LABELS = dict(MODELS)


def load_sample(path: Path) -> tuple[dict, date]:
    """Read the long-format sample and verify every series is a gap-free daily run."""
    opener = gzip.open if path.suffix == ".gz" else open
    series = {}
    first_dates = {}
    with opener(path, "rt", encoding="utf-8", newline="") as source:
        reader = csv.reader(source, strict=True)
        header = next(reader)
        if header != ["item_id", "store_id", "date", "daily_sales"]:
            raise ValueError(f"Unexpected sample header: {header}")
        for item_id, store_id, day, quantity in reader:
            key = (item_id, store_id)
            values = series.get(key)
            if values is None:
                values = series[key] = []
                first_dates[key] = date.fromisoformat(day)
            elif date.fromisoformat(day) != first_dates[key] + timedelta(
                days=len(values)
            ):
                raise ValueError(f"{key} is not a consecutive daily series at {day}")
            values.append(float(quantity))
    starts = set(first_dates.values())
    if starts != {M5_DAY_ONE}:
        raise ValueError("Every sample series must start on M5 day 1 (2011-01-29)")
    return series, M5_DAY_ONE


def _arima_chunk(arguments):
    rows, horizon = arguments
    return [
        (
            key,
            arima_forecast_with_fallback(
                training, forecast_days=horizon, fallback_window_days=7
            ),
        )
        for key, training in rows
    ]


def _arima_outcomes(series_history, keys, horizon, max_arima_series, workers):
    """Fit ARIMA for eligible series, mirroring the API's candidate and cap rules."""
    candidates = sorted(
        (
            key
            for key in keys
            if sum(value > 0 for value in series_history[key][0])
            >= ARIMA_MIN_NONZERO_DAYS
        ),
        key=lambda key: (zlib.crc32(f"{key[0]}:{key[1]}".encode("ascii")), key),
    )
    attempted = candidates[:max_arima_series] if max_arima_series else candidates
    chunk_size = max(1, len(attempted) // (workers * 4) or 1)
    chunks = [
        (
            [
                (key, series_history[key][0])
                for key in attempted[offset : offset + chunk_size]
            ],
            horizon,
        )
        for offset in range(0, len(attempted), chunk_size)
    ]
    outcomes = {}
    if workers > 1 and len(chunks) > 1:
        with ProcessPoolExecutor(max_workers=workers) as executor:
            for result in executor.map(_arima_chunk, chunks):
                outcomes.update(result)
    else:
        for chunk in chunks:
            outcomes.update(_arima_chunk(chunk))
    return outcomes, len(candidates), len(attempted)


def run_experiment(series, experiment, *, series_limit, max_arima_series, workers):
    window = m5_evaluation_window(experiment)
    protocol = m5_evaluation_protocol(window)
    training_days = window["training_days"]
    test_days = window["test_days"]
    start_index = window["training_start_day"] - 1
    end_index = window["test_end_day"]
    keys = sorted(
        series, key=lambda key: (zlib.crc32(f"{key[0]}:{key[1]}".encode("ascii")), key)
    )
    if series_limit:
        keys = keys[:series_limit]
    keys.sort()
    series_history = {}
    for key in keys:
        values = series[key][start_index:end_index]
        if len(values) != training_days + test_days:
            raise ValueError(
                f"{key} does not cover {protocol['training_day_range']} and the holdout"
            )
        series_history[key] = (
            tuple(values[:training_days]),
            tuple(values[training_days:]),
        )

    timings = {}
    started = time.perf_counter()
    arima, arima_candidates, arima_attempted = _arima_outcomes(
        series_history, keys, test_days, max_arima_series, workers
    )
    timings["arima_seconds"] = round(time.perf_counter() - started, 1)

    started = time.perf_counter()
    lightgbm = forecast_panel(
        {key: series_history[key][0] for key in keys},
        end_date=window["training_end"],
        horizon_days=test_days,
        statics={key: m5_series_statics(*key) for key in keys},
    )
    timings["lightgbm_seconds"] = round(time.perf_counter() - started, 1)

    totals = {key: new_evaluation_totals() for key, _ in MODELS}
    forecast_dates = [
        window["test_start"] + timedelta(days=offset) for offset in range(test_days)
    ]
    accumulator = BenchmarkAccumulator([key for key, _ in MODELS], forecast_dates)
    fallback_reasons = {}
    arima_fitted = 0
    for key in keys:
        training, actual = series_history[key]
        predictions = {
            f"rolling_average_{days}d": tuple(
                round(float(value), 2)
                for value in rolling_average_forecast(training, test_days, days)
            )
            for days in (7, 14, 30)
        }
        predictions["seasonal_naive_7d"] = seasonal_naive_forecast(training, test_days)
        outcome = arima.get(key)
        if outcome is None:
            nonzero = sum(value > 0 for value in training)
            reason = (
                "insufficient_nonzero_history"
                if nonzero < ARIMA_MIN_NONZERO_DAYS
                else "fit_limit"
            )
            arima_predictions = rolling_average_forecast(training, test_days, 7)
        else:
            reason = outcome.fallback_reason if outcome.used_fallback else None
            arima_predictions = outcome.predictions
        if reason:
            fallback_reasons[reason] = fallback_reasons.get(reason, 0) + 1
        else:
            arima_fitted += 1
        predictions["arima_with_fallback"] = tuple(
            round(float(value), 2) for value in arima_predictions
        )
        predictions["lightgbm"] = lightgbm.predictions[key]

        metrics = {
            model: evaluate_holdout(predictions[model], actual, training)
            for model, _ in MODELS
        }
        for model, _ in MODELS:
            add_evaluation_metrics(totals[model], metrics[model])
        accumulator.add_series(
            {"item_id": key[0], "store_id": key[1]},
            demand_pattern(training),
            actual,
            predictions,
            metrics,
        )

    summary = {model: summarize_evaluation_totals(totals[model]) for model, _ in MODELS}
    return {
        "protocol": protocol,
        "series": len(keys),
        "observations": len(keys) * test_days,
        "models": [{"key": key, "label": label} for key, label in MODELS],
        "metrics": summary,
        "analysis": accumulator.report("lightgbm", BASELINES),
        "arima": {
            "candidates": arima_candidates,
            "attempted": arima_attempted,
            "fitted": arima_fitted,
            "fallback_reasons": fallback_reasons,
        },
        "lightgbm": {
            "used_fallback": lightgbm.used_fallback,
            "fallback_reason": lightgbm.fallback_reason,
            **lightgbm.details,
        },
        "timings": timings,
    }


def _metric(value, suffix=""):
    if value is None:
        return "—"
    if suffix == "%":
        return f"{value:,.2f}%"
    return f"{value:,.3f}"


def _ci(interval):
    return "—" if not interval else f"{interval[0]:.1f}% to {interval[1]:.1f}%"


def _pct(value):
    return "—" if value is None else f"{value:.1f}%"


def markdown_report(results: dict) -> str:
    lines = [
        "# M5 forecasting benchmark",
        "",
        f"Generated {results['generated_at']} by `python scripts/benchmark_m5.py` "
        f"(LightGBM {results['environment']['lightgbm']}, Python {results['environment']['python']}).",
        "",
        "Data: the committed 1,000-series sample (100 items in all 10 stores, daily unit sales). "
        "Every model is scored on the same 28-day holdout it never saw. LightGBM's settings were "
        "chosen on three backtests with cutoffs d_1829, d_1857, and d_1885; the last of these is "
        "the development split below, so its numbers are optimistic. The final split was scored "
        "once, after the settings were fixed.",
        "",
    ]
    for experiment in results["experiments"]:
        protocol = experiment["protocol"]
        analysis = experiment["analysis"]
        best = analysis["best_baseline"]
        versus = analysis["versus"]
        lines += [
            f"## {protocol['label']}",
            "",
            f"Train {protocol['training_day_range']} ({protocol['training_start']} to "
            f"{protocol['training_end']}), score {protocol['test_day_range']} "
            f"({protocol['test_start']} to {protocol['test_end']}). "
            f"{experiment['series']:,} series, {experiment['observations']:,} daily observations.",
            "",
            "| Model | WAPE ↓ | RMSSE ↓ | MASE ↓ | MAE ↓ | RMSE ↓ | Bias |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        ranked = sorted(
            experiment["models"],
            key=lambda model: experiment["metrics"][model["key"]]["wape_pct"]
            or float("inf"),
        )
        for model in ranked:
            metrics = experiment["metrics"][model["key"]]
            name = (
                f"**{model['label']}**"
                if model["key"] == "lightgbm"
                else model["label"]
            )
            lines.append(
                f"| {name} | {_metric(metrics['wape_pct'], '%')} | {_metric(metrics['rmsse'])} | "
                f"{_metric(metrics['mase'])} | {_metric(metrics['mae'])} | "
                f"{_metric(metrics['rmse'])} | {metrics['bias']:+.3f} |"
            )
        lines += [
            "",
            "LightGBM against each baseline. Improvement is the relative reduction in pooled "
            "absolute error (WAPE) or mean RMSSE; the interval is a 95% paired bootstrap over "
            f"series ({analysis['bootstrap']['replicates']:,} resamples). A win is a series "
            "with lower MAE.",
            "",
            "| Baseline | WAPE improvement | 95% CI | RMSSE improvement | 95% CI | Series won |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for baseline in analysis["baselines"]:
            comparison = versus[baseline]
            rmsse = comparison["rmsse"] or {}
            marker = " (best baseline)" if baseline == best else ""
            lines.append(
                f"| {LABELS[baseline]}{marker} | "
                f"{_pct(comparison['wape_pct']['relative_improvement_pct'])} | "
                f"{_ci(comparison['wape_pct']['ci95'])} | "
                f"{_pct(rmsse.get('relative_improvement_pct'))} | {_ci(rmsse.get('ci95'))} | "
                f"{_pct(comparison['series_win_rate_pct'])} |"
            )
        lines += [
            "",
            "WAPE by demand pattern (Syntetos–Boylan classes on the last 365 training days):",
            "",
            f"| Pattern | Series | {LABELS[best]} | LightGBM |",
            "| --- | ---: | ---: | ---: |",
        ]
        for segment in analysis["segments"]:
            baseline_wape = segment["models"][best]["wape_pct"]
            challenger_wape = segment["models"]["lightgbm"]["wape_pct"]
            lines.append(
                f"| {segment['pattern'].replace('_', ' ')} | {segment['series']:,} | "
                f"{_metric(baseline_wape, '%')} | {_metric(challenger_wape, '%')} |"
            )
        details = experiment["lightgbm"]
        top = ", ".join(
            f"{item['label'].lower()} {item['gain_pct']:.1f}%"
            for item in details.get("feature_importance", [])[:5]
        )
        lines += [
            "",
            f"LightGBM trained {details.get('boosting_rounds', 0):,} trees on "
            f"{details.get('training_rows', 0):,} rows from {details.get('origins', 0)} forecast "
            f"origins {details.get('origin_stride_days', 0)} days apart, in "
            f"{details.get('training_seconds', 0):.0f} s. Top features by gain: {top}.",
            "",
        ]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--sales", type=Path, default=DEFAULT_SALES)
    parser.add_argument(
        "--experiment",
        choices=(*M5_EVALUATION_EXPERIMENTS, "both"),
        default="both",
    )
    parser.add_argument(
        "--series-limit", type=int, default=0, help="0 uses every series"
    )
    parser.add_argument(
        "--max-arima-series",
        type=int,
        default=0,
        help="0 fits ARIMA to every eligible series; the API caps fits at 250",
    )
    parser.add_argument(
        "--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1)
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="directory for the JSON and Markdown report",
    )
    arguments = parser.parse_args(argv)

    series, _ = load_sample(arguments.sales)
    experiments = (
        list(M5_EVALUATION_EXPERIMENTS)
        if arguments.experiment == "both"
        else [arguments.experiment]
    )
    results = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "sales_file": str(arguments.sales.resolve().relative_to(ROOT))
        if arguments.sales.resolve().is_relative_to(ROOT)
        else str(arguments.sales),
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "lightgbm": __import__("lightgbm").__version__,
            "cpu_count": os.cpu_count(),
        },
        "experiments": [],
    }
    for experiment in experiments:
        result = run_experiment(
            series,
            experiment,
            series_limit=arguments.series_limit,
            max_arima_series=arguments.max_arima_series,
            workers=arguments.workers,
        )
        results["experiments"].append(result)
        metrics = result["metrics"]
        versus = result["analysis"]["versus"][result["analysis"]["best_baseline"]]
        print(f"\n{result['protocol']['label']} ({result['series']} series)")
        for key, label in MODELS:
            row = metrics[key]
            print(
                f"  {label:32s} WAPE {row['wape_pct']:7.2f}%  RMSSE {row['rmsse']:.4f}  "
                f"MASE {row['mase']:.4f}  MAE {row['mae']:.4f}  bias {row['bias']:+.4f}"
            )
        print(
            f"  LightGBM vs {LABELS[result['analysis']['best_baseline']]}: WAPE "
            f"{versus['wape_pct']['relative_improvement_pct']:.2f}% lower "
            f"(95% CI {_ci(versus['wape_pct']['ci95'])}), wins {versus['series_win_rate_pct']}% of series"
        )
        print(f"  timings {result['timings']}")

    if arguments.output:
        arguments.output.mkdir(parents=True, exist_ok=True)
        (arguments.output / "m5_benchmark.json").write_text(
            json.dumps(results, indent=2, sort_keys=False) + "\n", encoding="utf-8"
        )
        (arguments.output / "m5_benchmark.md").write_text(
            markdown_report(results), encoding="utf-8"
        )
        print(f"\nWrote {arguments.output / 'm5_benchmark.md'} and m5_benchmark.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
