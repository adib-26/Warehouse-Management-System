"""Fixed M5 backtest splits shared by the API and the offline benchmark."""

from datetime import date, timedelta


M5_DAY_ONE = date(2011, 1, 29)
M5_EVALUATION_EXPERIMENTS = {
    "development": {
        "label": "Development validation",
        "source_file": "sales_train_validation.csv",
        "training_start_day": 1,
        "training_end_day": 1885,
        "test_start_day": 1886,
        "test_end_day": 1913,
    },
    "final": {
        "label": "Final validation",
        "source_file": "sales_train_evaluation.csv",
        "training_start_day": 1,
        "training_end_day": 1913,
        "test_start_day": 1914,
        "test_end_day": 1941,
    },
}


def m5_day_date(day_number: int) -> date:
    return M5_DAY_ONE + timedelta(days=day_number - 1)


def m5_evaluation_window(experiment: str) -> dict:
    specification = M5_EVALUATION_EXPERIMENTS[experiment]
    return {
        **specification,
        "experiment": experiment,
        "training_start": m5_day_date(specification["training_start_day"]),
        "training_end": m5_day_date(specification["training_end_day"]),
        "test_start": m5_day_date(specification["test_start_day"]),
        "test_end": m5_day_date(specification["test_end_day"]),
        "training_days": (
            specification["training_end_day"] - specification["training_start_day"] + 1
        ),
        "test_days": (
            specification["test_end_day"] - specification["test_start_day"] + 1
        ),
    }


def m5_evaluation_protocol(window: dict) -> dict:
    """Return a JSON-safe description of a fixed M5 backtest split."""
    return {
        "experiment": window["experiment"],
        "label": window["label"],
        "source_file": window["source_file"],
        "training_days": window["training_days"],
        "test_days": window["test_days"],
        "training_day_range": (
            f"d_{window['training_start_day']}–d_{window['training_end_day']}"
        ),
        "test_day_range": f"d_{window['test_start_day']}–d_{window['test_end_day']}",
        "training_start": window["training_start"].isoformat(),
        "training_end": window["training_end"].isoformat(),
        "test_start": window["test_start"].isoformat(),
        "test_end": window["test_end"].isoformat(),
    }


def m5_series_statics(item_id: str, store_id: str) -> dict:
    """Hierarchy labels encoded in M5 identifiers, e.g. FOODS_3_090 at CA_1."""
    item_parts = item_id.rsplit("_", 1)
    department = item_parts[0] if len(item_parts) == 2 else None
    category = department.split("_", 1)[0] if department else None
    region = store_id.split("_", 1)[0] if "_" in store_id else None
    return {
        "item": item_id,
        "location": store_id,
        "category": category,
        "subcategory": department,
        "region": region,
    }
