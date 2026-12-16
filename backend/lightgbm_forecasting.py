"""Global LightGBM demand forecaster shared by the API and the M5 benchmark.

Design
------
* One model learns from every series in the request, so a sparse item can
  borrow weekday, holiday, and level patterns from similar items and stores.
* Direct multi-horizon forecasting: each training row pairs the features known
  at a forecast origin with demand ``h`` days later, and ``h`` is a feature.
  Predictions never feed back into features, so error does not compound
  across the horizon.
* No row sees the future. Demand features for a row use only days on or
  before that row's origin. Calendar features describe the target date, which
  is known in advance.
* Aggregate features summarize the series' store, item, and department-store
  totals. Those totals are far less noisy than one item in one store, so the
  model can read weekday shape, trend, and last year's seasonality from them.
* Training origins step back from the cutoff in whole weeks, so each horizon
  step maps to the same weekday in training as in the forecast being made.
* Days before a series' first sale are treated as "not yet listed" rather
  than as zero demand, both for features and for training targets.
* Tweedie loss models zero-heavy unit demand and predicts the conditional
  mean, which is what squared-error metrics such as RMSSE reward.

Settings
--------
The origin stride, row budget, Tweedie power, and number of boosting rounds
were chosen on three rolling backtests that end before the M5 final split
(training cutoffs d_1829, d_1857, and d_1885). The final split was scored
only after they were fixed. An earlier version that early-stopped on pooled
RMSE kept only 50 to 212 trees and scored 0.5 to 3.2 WAPE points worse on
those folds, so the model trains a fixed number of rounds instead. Smaller
training sets get proportionally fewer rounds.
"""

from dataclasses import dataclass
from datetime import date, timedelta
import logging
import math
import os
import threading
import time

import numpy as np

from demand_calendar import calendar_table, snap_flags
from forecasting_models import rolling_average_forecast


logger = logging.getLogger(__name__)

LIGHTGBM_MODEL_NAME = "LightGBM"
LIGHTGBM_MODEL_VERSION_PREFIX = "lightgbm-direct-v1"
MAX_HORIZON_DAYS = 90
# Features look back at most a year and a month before an origin, so older
# history only adds training origins.
MAX_HISTORY_DAYS = 1_500
# About 400 MB of float32 features for the 1,000-series M5 sample. They are
# released once LightGBM has binned them.
DEFAULT_MAX_TRAINING_ROWS = 2_000_000
MIN_TRAINING_ROWS = 1_000
MIN_HISTORY_DAYS = 56
ORIGIN_STRIDE_DAYS = 28
BOOST_ROUNDS = 1_500
MIN_BOOST_ROUNDS = 100
TRAINING_ROWS_PER_ROUND = 500
RANDOM_SEED = 20160522

DEFAULT_PARAMS = {
    "objective": "tweedie",
    "tweedie_variance_power": 1.4,
    "learning_rate": 0.05,
    "num_leaves": 63,
    "min_data_in_leaf": 100,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "max_bin": 255,
    "cat_smooth": 10.0,
    "verbosity": -1,
    "deterministic": True,
    "force_row_wise": True,
}

STATIC_FIELDS = ("item", "location", "category", "subcategory", "region")
# Aggregates are formed from the static labels. "all" is the whole request.
GROUPINGS = (
    ("all", ()),
    ("location", ("location",)),
    ("item", ("item",)),
    ("department_location", ("subcategory", "location")),
)
GROUP_FEATURES = ("trend_7_28", "trend_28_112", "weekday_index", "year_ago_shape")
SERIES_FEATURES = (
    "last_day",
    "mean_7",
    "mean_14",
    "mean_28",
    "mean_56",
    "mean_112",
    "mean_364",
    "std_28",
    "zero_share_28",
    "days_since_sale",
    "days_since_first_sale",
    "trend_28_112",
    "year_over_year_28",
    "same_weekday_last",
    "same_weekday_mean_4",
    "same_weekday_mean_8",
    "weekday_index",
    "year_ago",
    "year_ago_mean_7",
    "year_ago_shape",
)
CALENDAR_FEATURES = (
    "days_ahead",
    "weekday",
    "day_of_month",
    "month",
    "day_of_year",
    "holiday",
    "days_to_holiday",
    "days_after_holiday",
    "snap",
)
FEATURE_LABELS = {
    "last_day": "Demand on the cutoff day",
    "mean_7": "7-day mean demand",
    "mean_14": "14-day mean demand",
    "mean_28": "28-day mean demand",
    "mean_56": "56-day mean demand",
    "mean_112": "112-day mean demand",
    "mean_364": "364-day mean demand",
    "std_28": "28-day demand volatility",
    "zero_share_28": "Share of zero days, last 28",
    "days_since_sale": "Days since the last sale",
    "days_since_first_sale": "Days since the first sale",
    "trend_28_112": "28-day vs 112-day level",
    "year_over_year_28": "28-day level vs a year earlier",
    "same_weekday_last": "Last same-weekday demand",
    "same_weekday_mean_4": "Same-weekday mean, 4 weeks",
    "same_weekday_mean_8": "Same-weekday mean, 8 weeks",
    "weekday_index": "Weekday index, this series",
    "year_ago": "Demand a year earlier",
    "year_ago_mean_7": "Week around the date a year earlier",
    "year_ago_shape": "Seasonal shape a year earlier",
    "days_ahead": "Days ahead",
    "weekday": "Target weekday",
    "day_of_month": "Day of month",
    "month": "Month",
    "day_of_year": "Day of year",
    "holiday": "Holiday",
    "days_to_holiday": "Days to the next holiday",
    "days_after_holiday": "Days since the last holiday",
    "snap": "SNAP benefit day",
    "item": "Item",
    "location": "Store or warehouse",
    "category": "Category",
    "subcategory": "Department",
    "region": "State",
}
_GROUP_LABELS = {
    "all": "All series",
    "location": "Store",
    "item": "Item, all stores",
    "department_location": "Department in store",
}
_GROUP_FEATURE_LABELS = {
    "trend_7_28": "7-day vs 28-day level",
    "trend_28_112": "28-day vs 112-day level",
    "weekday_index": "weekday index",
    "year_ago_shape": "seasonal shape a year earlier",
}
for _group, _group_label in _GROUP_LABELS.items():
    for _feature, _feature_label in _GROUP_FEATURE_LABELS.items():
        FEATURE_LABELS[f"{_group}_{_feature}"] = f"{_group_label}: {_feature_label}"

# Training holds process-wide memory and every CPU LightGBM is given. Running
# two fits at once would only make both slower and could exhaust the
# container's memory limit.
_FIT_LOCK = threading.Lock()


@dataclass(frozen=True)
class LightGBMOutcome:
    predictions: dict
    used_fallback: bool
    fallback_reason: str | None
    details: dict


def lightgbm_num_threads() -> int:
    configured = os.getenv("LIGHTGBM_NUM_THREADS", "").strip()
    if configured:
        try:
            value = int(configured)
        except ValueError as exc:
            raise RuntimeError(
                "LIGHTGBM_NUM_THREADS must be a positive integer"
            ) from exc
        if value < 1:
            raise RuntimeError("LIGHTGBM_NUM_THREADS must be a positive integer")
        return value
    return max(1, min(4, os.cpu_count() or 1))


def boosting_rounds(training_rows: int) -> int:
    """Tuned rounds for the M5 sample, fewer for smaller training sets."""
    return int(
        min(
            BOOST_ROUNDS,
            max(MIN_BOOST_ROUNDS, training_rows // TRAINING_ROWS_PER_ROUND),
        )
    )


def _ratio(numerator, denominator):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(denominator > 0, numerator / denominator, np.nan)


def _prefix(values):
    prefix = np.zeros((values.shape[0], values.shape[1] + 1), dtype=np.float64)
    np.cumsum(values, axis=1, out=prefix[:, 1:])
    return prefix


class _Stats:
    """Prefix sums over a [rows, days] matrix for O(1) window statistics.

    NaN marks a day the row did not exist. Window means divide by the days the
    row existed, so a recently listed item is not diluted by earlier days.
    """

    def __init__(self, matrix):
        self.values = matrix
        self.rows, self.days = matrix.shape
        filled = np.nan_to_num(matrix, nan=0.0)
        self.sum = _prefix(filled)
        self.sum_squares = _prefix(filled * filled)
        self.count = _prefix((~np.isnan(matrix)).astype(np.float64))
        self.positive_count = _prefix((filled > 0).astype(np.float64))

    def value_at(self, index: int):
        if 0 <= index < self.days:
            return self.values[:, index]
        return np.full(self.rows, np.nan)

    def window(self, first: int, last: int):
        """Sum, sum of squares, existing days, and selling days over [first, last]."""
        low = max(0, first)
        high = min(self.days, last + 1)
        if high <= low:
            zeros = np.zeros(self.rows)
            return zeros, zeros, zeros, zeros
        return (
            self.sum[:, high] - self.sum[:, low],
            self.sum_squares[:, high] - self.sum_squares[:, low],
            self.count[:, high] - self.count[:, low],
            self.positive_count[:, high] - self.positive_count[:, low],
        )

    def mean(self, first: int, last: int):
        total, _, count, _ = self.window(first, last)
        return _ratio(total, count)

    def same_weekday_means(self, anchor: int):
        """Means of the 4 and 8 most recent same-weekday values ending at ``anchor``."""
        weekly = np.stack([self.value_at(anchor - 7 * week) for week in range(8)])
        observed = (~np.isnan(weekly)).astype(np.float64)
        filled = np.nan_to_num(weekly, nan=0.0)
        return (
            weekly[0],
            _ratio(filled[:4].sum(axis=0), observed[:4].sum(axis=0)),
            _ratio(filled.sum(axis=0), observed.sum(axis=0)),
        )


class _Panel:
    """Right-aligned series matrix, its aggregates, and the forecast calendar."""

    def __init__(self, histories, keys, end_date: date, horizon_days: int, statics):
        lengths = [len(histories[key]) for key in keys]
        self.days = min(max(lengths), MAX_HISTORY_DAYS)
        self.horizon = horizon_days
        self.series = len(keys)
        matrix = np.full((self.series, self.days), np.nan, dtype=np.float64)
        invalid_values = 0
        for row, key in enumerate(keys):
            values = np.asarray(histories[key][-self.days :], dtype=np.float64)
            bad = ~np.isfinite(values) | (values < 0)
            if bad.any():
                invalid_values += int(bad.sum())
                values = np.where(bad, np.nan, values)
            matrix[row, self.days - values.size :] = values
        self.invalid_values = invalid_values

        positive = np.nan_to_num(matrix, nan=0.0) > 0
        self.has_sale = positive.any(axis=1)
        self.first_sale = np.where(self.has_sale, positive.argmax(axis=1), self.days)
        columns = np.arange(self.days)
        matrix[columns[None, :] < self.first_sale[:, None]] = np.nan
        self.stats = _Stats(matrix)
        self.last_sale = np.maximum.accumulate(
            np.where(positive & ~np.isnan(matrix), columns[None, :], -1), axis=1
        )

        self.groups = []
        filled = np.nan_to_num(matrix, nan=0.0)
        for name, fields in GROUPINGS:
            labels = [
                tuple((statics.get(key) or {}).get(field) for field in fields)
                for key in keys
            ]
            if any(value in (None, "") for label in labels for value in label):
                continue
            unique = sorted(set(labels), key=str)
            if fields and not 1 < len(unique) < self.series:
                continue
            index = {label: position for position, label in enumerate(unique)}
            members = np.array([index[label] for label in labels])
            totals = np.zeros((len(unique), self.days))
            np.add.at(totals, members, filled)
            self.groups.append((name, members, _Stats(totals)))

        self.start_date = end_date - timedelta(days=self.days - 1)
        self.calendar = calendar_table(self.start_date, self.days + horizon_days)
        self.snap = np.full(
            (self.series, self.days + horizon_days), np.nan, dtype=np.float32
        )
        regions = [(statics.get(key) or {}).get("region") for key in keys]
        for region in sorted({value for value in regions if value}):
            flags = snap_flags(region, self.start_date, self.days + horizon_days)
            if flags is None:
                continue
            rows = [index for index, value in enumerate(regions) if value == region]
            self.snap[rows] = flags

    @property
    def group_feature_names(self):
        return [
            f"{name}_{feature}"
            for name, _, _ in self.groups
            for feature in GROUP_FEATURES
        ]

    def origin_features(self, origin: int) -> dict:
        stats = self.stats
        features = {"last_day": stats.value_at(origin)}
        for width in (7, 14, 28, 56, 112, 364):
            features[f"mean_{width}"] = stats.mean(origin - width + 1, origin)
        total, squares, count, positives = stats.window(origin - 27, origin)
        with np.errstate(divide="ignore", invalid="ignore"):
            variance = squares / count - (total / count) ** 2
        features["std_28"] = np.where(
            count >= 2, np.sqrt(np.clip(variance, 0, None)), np.nan
        )
        features["zero_share_28"] = _ratio(count - positives, count)
        last_sale = self.last_sale[:, origin]
        features["days_since_sale"] = np.where(
            last_sale >= 0, origin - last_sale, np.nan
        )
        features["days_since_first_sale"] = np.where(
            self.first_sale <= origin, origin - self.first_sale, np.nan
        )
        features["trend_28_112"] = _ratio(features["mean_28"], features["mean_112"])
        level_year_ago = stats.mean(origin - 391, origin - 364)
        features["year_over_year_28"] = _ratio(features["mean_28"], level_year_ago)
        features["_level_year_ago"] = level_year_ago

        group_origin = []
        for name, members, group in self.groups:
            mean_7 = group.mean(origin - 6, origin)
            mean_28 = group.mean(origin - 27, origin)
            mean_56 = group.mean(origin - 55, origin)
            mean_112 = group.mean(origin - 111, origin)
            features[f"{name}_trend_7_28"] = _ratio(mean_7, mean_28)[members]
            features[f"{name}_trend_28_112"] = _ratio(mean_28, mean_112)[members]
            group_origin.append((mean_56, group.mean(origin - 391, origin - 364)))
        features["_group_origin"] = group_origin
        return features

    def target_features(
        self, origin: int, days_ahead: int, origin_features: dict
    ) -> dict:
        target = origin + days_ahead
        # The latest date on or before the origin that shares the target's weekday.
        anchor = target - 7 * math.ceil(days_ahead / 7)
        last, four, eight = self.stats.same_weekday_means(anchor)
        year_ago_mean = self.stats.mean(target - 367, target - 361)
        calendar = self.calendar
        features = {
            name: np.full(self.series, calendar[name][target], dtype=np.float64)
            for name in (
                "day_of_month",
                "month",
                "day_of_year",
                "holiday",
                "days_to_holiday",
                "days_after_holiday",
            )
        }
        features.update(
            {
                "days_ahead": np.full(self.series, float(days_ahead)),
                "weekday": np.full(
                    self.series, calendar["dow"][target], dtype=np.float64
                ),
                "snap": self.snap[:, target].astype(np.float64),
                "same_weekday_last": last,
                "same_weekday_mean_4": four,
                "same_weekday_mean_8": eight,
                "weekday_index": _ratio(eight, origin_features["mean_56"]),
                "year_ago": self.stats.value_at(target - 364),
                "year_ago_mean_7": year_ago_mean,
                "year_ago_shape": _ratio(
                    year_ago_mean, origin_features["_level_year_ago"]
                ),
            }
        )
        for (name, members, group), (mean_56, level_year_ago) in zip(
            self.groups, origin_features["_group_origin"]
        ):
            _, _, group_eight = group.same_weekday_means(anchor)
            features[f"{name}_weekday_index"] = _ratio(group_eight, mean_56)[members]
            features[f"{name}_year_ago_shape"] = _ratio(
                group.mean(target - 367, target - 361), level_year_ago
            )[members]
        return features


def _static_columns(keys, statics):
    columns = {}
    for field in STATIC_FIELDS:
        raw = [(statics.get(key) or {}).get(field) for key in keys]
        labels = sorted({str(value) for value in raw if value not in (None, "")})
        if len(labels) < 2:
            continue
        codes = {label: float(code) for code, label in enumerate(labels)}
        columns[field] = np.array(
            [
                codes.get(str(value), np.nan) if value not in (None, "") else np.nan
                for value in raw
            ]
        )
    return columns


def _fill_block(
    destination, panel, origin, days_ahead, origin_features, static_columns, names
):
    target_features = panel.target_features(origin, days_ahead, origin_features)
    for column, name in enumerate(names):
        if name in target_features:
            destination[:, column] = target_features[name]
        elif name in origin_features:
            destination[:, column] = origin_features[name]
        else:
            destination[:, column] = static_columns[name]


def _training_rows(panel, origins, static_columns, names):
    """Rows for every origin and horizon step whose target falls in history."""
    last_day = panel.days - 1
    values = panel.stats.values
    plan = []
    for origin in origins:
        listed = panel.first_sale <= origin
        for days_ahead in range(1, panel.horizon + 1):
            target = origin + days_ahead
            if target > last_day:
                break
            keep = listed & ~np.isnan(values[:, target])
            if keep.any():
                plan.append((origin, days_ahead, keep))
    total = sum(int(keep.sum()) for _, _, keep in plan)
    features = np.empty((total, len(names)), dtype=np.float32)
    targets = np.empty(total, dtype=np.float32)
    block = np.empty((panel.series, len(names)), dtype=np.float32)
    position = 0
    cached_origin, origin_features = None, None
    for origin, days_ahead, keep in plan:
        if origin != cached_origin:
            cached_origin, origin_features = origin, panel.origin_features(origin)
        _fill_block(
            block, panel, origin, days_ahead, origin_features, static_columns, names
        )
        size = int(keep.sum())
        rows = slice(position, position + size)
        features[rows] = block[keep]
        targets[rows] = values[keep, origin + days_ahead]
        position += size
    return features, targets


def _prediction_rows(panel, static_columns, names):
    origin = panel.days - 1
    origin_features = panel.origin_features(origin)
    rows = np.empty((panel.horizon * panel.series, len(names)), dtype=np.float32)
    for step in range(panel.horizon):
        _fill_block(
            rows[step * panel.series : (step + 1) * panel.series],
            panel,
            origin,
            step + 1,
            origin_features,
            static_columns,
            names,
        )
    return rows


def _fallback(histories, keys, horizon_days, window_days, reason, details):
    predictions = {
        key: tuple(
            round(float(value), 2)
            for value in rolling_average_forecast(
                histories[key], horizon_days, window_days
            )
        )
        for key in keys
    }
    return LightGBMOutcome(
        predictions=predictions,
        used_fallback=True,
        fallback_reason=reason,
        details={
            **details,
            "fallback_reason": reason,
            "fallback_window_days": window_days,
        },
    )


def forecast_panel(
    histories,
    *,
    end_date: date,
    horizon_days: int,
    statics=None,
    fallback_window_days: int = 7,
    max_training_rows: int = DEFAULT_MAX_TRAINING_ROWS,
    origin_stride_days: int = ORIGIN_STRIDE_DAYS,
    num_threads: int | None = None,
    params: dict | None = None,
) -> LightGBMOutcome:
    """Train one model on every series and forecast ``horizon_days`` past ``end_date``.

    ``histories`` maps a series key to daily demand ending on ``end_date``.
    Series may start on different dates. ``statics`` optionally maps a key to
    ``item``, ``location``, ``category``, ``subcategory``, and ``region``
    labels; ``region`` enables M5 SNAP-day features for CA, TX, and WI.

    When the history is too short to train a model, every series receives the
    trailing ``fallback_window_days`` mean and the outcome says so. A missing
    LightGBM installation is a deployment error and raises.
    """
    if not 1 <= horizon_days <= MAX_HORIZON_DAYS:
        raise ValueError(f"horizon_days must be between 1 and {MAX_HORIZON_DAYS}")
    if fallback_window_days not in {7, 14, 30}:
        raise ValueError("fallback_window_days must be 7, 14, or 30")
    if origin_stride_days < 1 or origin_stride_days % 7:
        raise ValueError("origin_stride_days must be a positive multiple of 7")
    keys = list(histories)
    if not keys:
        raise ValueError("At least one series is required")
    if any(len(histories[key]) == 0 for key in keys):
        raise ValueError("Every series needs at least one day of history")
    statics = statics or {}

    try:
        import lightgbm as lgb
    except ImportError as exc:
        raise RuntimeError("LightGBM is required for LightGBM forecasting") from exc

    started = time.perf_counter()
    threads = num_threads or lightgbm_num_threads()
    panel = _Panel(histories, keys, end_date, horizon_days, statics)
    static_columns = _static_columns(keys, statics)
    names = [
        *SERIES_FEATURES,
        *panel.group_feature_names,
        *CALENDAR_FEATURES,
        *static_columns,
    ]
    categorical = list(static_columns)
    details = {
        "model": LIGHTGBM_MODEL_NAME,
        "library_version": lgb.__version__,
        "strategy": "global model, direct multi-horizon",
        "series": len(keys),
        "series_with_sales": int(panel.has_sale.sum()),
        "history_days": panel.days,
        "history_start": panel.start_date.isoformat(),
        "history_end": end_date.isoformat(),
        "aggregates": [name for name, _, _ in panel.groups],
        "invalid_history_values": panel.invalid_values,
        "num_threads": threads,
    }

    last_day = panel.days - 1
    if panel.days < MIN_HISTORY_DAYS or not panel.has_sale.any():
        return _fallback(
            histories,
            keys,
            horizon_days,
            fallback_window_days,
            "insufficient_history",
            details,
        )

    listed_series = max(1, int(panel.has_sale.sum()))
    origin_budget = max(1, max_training_rows // (listed_series * horizon_days))
    origins = [
        last_day - origin_stride_days * step
        for step in range(1, origin_budget + 1)
        if last_day - origin_stride_days * step >= 0
    ]
    features, targets = _training_rows(panel, origins, static_columns, names)
    rounds = boosting_rounds(int(targets.size))
    details.update(
        {
            "origins": len(origins),
            "origin_stride_days": origin_stride_days,
            "training_rows": int(targets.size),
            "boosting_rounds": rounds,
            "first_origin": (
                (panel.start_date + timedelta(days=origins[-1])).isoformat()
                if origins
                else None
            ),
        }
    )
    if targets.size < MIN_TRAINING_ROWS or targets.sum() <= 0:
        return _fallback(
            histories,
            keys,
            horizon_days,
            fallback_window_days,
            "insufficient_history",
            details,
        )

    model_params = {
        **DEFAULT_PARAMS,
        **(params or {}),
        "num_threads": threads,
        "seed": RANDOM_SEED,
    }
    try:
        with _FIT_LOCK:
            dataset = lgb.Dataset(
                features,
                label=targets,
                feature_name=names,
                categorical_feature=categorical,
                params=model_params,
                free_raw_data=True,
            ).construct()
            # LightGBM keeps its own binned copy; drop the float32 matrix so
            # training does not hold both.
            del features
            booster = lgb.train(model_params, dataset, num_boost_round=rounds)
            raw = booster.predict(
                _prediction_rows(panel, static_columns, names), num_threads=threads
            )
            gains = booster.feature_importance(importance_type="gain")
    except lgb.basic.LightGBMError as exc:
        logger.warning(
            "LightGBM training failed; using the rolling-average fallback",
            exc_info=True,
        )
        return _fallback(
            histories,
            keys,
            horizon_days,
            fallback_window_days,
            "fit_error",
            {**details, "error": str(exc)[:500]},
        )

    predictions = np.clip(raw.reshape(horizon_days, panel.series).T, 0.0, None)
    if not np.isfinite(predictions).all():
        return _fallback(
            histories,
            keys,
            horizon_days,
            fallback_window_days,
            "invalid_predictions",
            details,
        )
    # A series that has never sold has no demand signal for the model to use.
    predictions[~panel.has_sale] = 0.0

    total_gain = float(gains.sum()) or 1.0
    importance = sorted(
        (
            {
                "feature": name,
                "label": FEATURE_LABELS.get(name, name),
                "gain_pct": round(100 * float(gain) / total_gain, 2),
            }
            for name, gain in zip(names, gains)
            if gain > 0
        ),
        key=lambda item: item["gain_pct"],
        reverse=True,
    )
    details.update(
        {
            "trees": int(booster.num_trees()),
            "features": names,
            "categorical_features": categorical,
            "feature_importance": importance,
            "zero_history_series": int((~panel.has_sale).sum()),
            "params": {
                key: model_params[key]
                for key in (
                    "objective",
                    "tweedie_variance_power",
                    "learning_rate",
                    "num_leaves",
                    "min_data_in_leaf",
                    "feature_fraction",
                    "bagging_fraction",
                    "lambda_l2",
                )
                if key in model_params
            },
            "training_seconds": round(time.perf_counter() - started, 2),
        }
    )
    return LightGBMOutcome(
        predictions={
            key: tuple(round(float(value), 2) for value in predictions[row])
            for row, key in enumerate(keys)
        },
        used_fallback=False,
        fallback_reason=None,
        details=details,
    )
