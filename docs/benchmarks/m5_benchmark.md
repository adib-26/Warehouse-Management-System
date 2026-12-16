# M5 forecasting benchmark

Generated 2026-12-16T07:06:25+00:00 by `python scripts/benchmark_m5.py` (LightGBM 4.7.0, Python 3.11.14).

Data: the committed 1,000-series sample (100 items in all 10 stores, daily unit sales). Every model is scored on the same 28-day holdout it never saw. LightGBM's settings were chosen on three backtests with cutoffs d_1829, d_1857, and d_1885; the last of these is the development split below, so its numbers are optimistic. The final split was scored once, after the settings were fixed.

## Development validation

Train d_1–d_1885 (2011-01-29 to 2016-03-27), score d_1886–d_1913 (2016-03-28 to 2016-04-24). 1,000 series, 28,000 daily observations.

| Model | WAPE ↓ | RMSSE ↓ | MASE ↓ | MAE ↓ | RMSE ↓ | Bias |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **LightGBM (global, direct)** | 68.36% | 0.738 | 1.786 | 1.043 | 2.150 | -0.114 |
| 14-day rolling average | 72.73% | 0.763 | 1.870 | 1.110 | 2.323 | -0.060 |
| ARIMA(1,1,1) + 7-day fallback | 72.96% | 0.755 | 1.935 | 1.113 | 2.307 | -0.009 |
| 7-day rolling average | 73.56% | 0.784 | 1.948 | 1.123 | 2.316 | -0.069 |
| 30-day rolling average | 73.97% | 0.760 | 1.869 | 1.129 | 2.325 | +0.005 |
| Seasonal naive (weekly) | 83.74% | 0.977 | 2.097 | 1.278 | 2.810 | -0.069 |

LightGBM against each baseline. Improvement is the relative reduction in pooled absolute error (WAPE) or mean RMSSE; the interval is a 95% paired bootstrap over series (2,000 resamples). A win is a series with lower MAE.

| Baseline | WAPE improvement | 95% CI | RMSSE improvement | 95% CI | Series won |
| --- | ---: | ---: | ---: | ---: | ---: |
| 7-day rolling average | 7.1% | 5.2% to 8.8% | 5.9% | 5.0% to 6.8% | 58.0% |
| 14-day rolling average (best baseline) | 6.0% | 4.4% to 7.8% | 3.3% | 2.7% to 4.0% | 57.7% |
| 30-day rolling average | 7.6% | 5.6% to 9.7% | 3.0% | 2.3% to 3.7% | 61.8% |
| Seasonal naive (weekly) | 18.4% | 16.0% to 20.6% | 24.5% | 22.9% to 26.0% | 62.4% |
| ARIMA(1,1,1) + 7-day fallback | 6.3% | 4.7% to 8.0% | 2.3% | 1.8% to 2.9% | 64.4% |

WAPE by demand pattern (Syntetos–Boylan classes on the last 365 training days):

| Pattern | Series | 14-day rolling average | LightGBM |
| --- | ---: | ---: | ---: |
| smooth | 93 | 47.82% | 44.06% |
| erratic | 32 | 68.72% | 62.20% |
| intermittent | 768 | 86.67% | 83.84% |
| lumpy | 106 | 102.44% | 92.31% |
| no demand | 1 | 100.00% | 100.08% |

LightGBM trained 1,500 trees on 1,266,832 rows from 53 forecast origins 28 days apart, in 51 s. Top features by gain: 28-day mean demand 38.2%, 14-day mean demand 27.1%, item 5.6%, 364-day mean demand 5.5%, 112-day mean demand 4.1%.

## Final validation

Train d_1–d_1913 (2011-01-29 to 2016-04-24), score d_1914–d_1941 (2016-04-25 to 2016-05-22). 1,000 series, 28,000 daily observations.

| Model | WAPE ↓ | RMSSE ↓ | MASE ↓ | MAE ↓ | RMSE ↓ | Bias |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **LightGBM (global, direct)** | 74.47% | 0.734 | 1.579 | 1.081 | 2.341 | -0.018 |
| ARIMA(1,1,1) + 7-day fallback | 77.69% | 0.747 | 1.612 | 1.128 | 2.445 | +0.071 |
| 7-day rolling average | 77.74% | 0.777 | 1.645 | 1.129 | 2.447 | -0.024 |
| 14-day rolling average | 78.34% | 0.761 | 1.629 | 1.138 | 2.522 | +0.027 |
| 30-day rolling average | 78.91% | 0.751 | 1.628 | 1.146 | 2.552 | +0.092 |
| Seasonal naive (weekly) | 90.09% | 0.981 | 1.853 | 1.308 | 2.897 | -0.024 |

LightGBM against each baseline. Improvement is the relative reduction in pooled absolute error (WAPE) or mean RMSSE; the interval is a 95% paired bootstrap over series (2,000 resamples). A win is a series with lower MAE.

| Baseline | WAPE improvement | 95% CI | RMSSE improvement | 95% CI | Series won |
| --- | ---: | ---: | ---: | ---: | ---: |
| 7-day rolling average | 4.2% | 2.4% to 6.1% | 5.5% | 4.7% to 6.4% | 55.6% |
| 14-day rolling average | 5.0% | 3.4% to 6.4% | 3.5% | 3.0% to 4.1% | 57.7% |
| 30-day rolling average | 5.6% | 3.9% to 7.7% | 2.3% | 1.8% to 2.8% | 58.8% |
| Seasonal naive (weekly) | 17.3% | 15.1% to 19.7% | 25.2% | 23.8% to 26.6% | 64.3% |
| ARIMA(1,1,1) + 7-day fallback (best baseline) | 4.1% | 2.9% to 5.4% | 1.8% | 1.3% to 2.3% | 62.2% |

WAPE by demand pattern (Syntetos–Boylan classes on the last 365 training days):

| Pattern | Series | ARIMA(1,1,1) + 7-day fallback | LightGBM |
| --- | ---: | ---: | ---: |
| smooth | 102 | 51.01% | 48.70% |
| erratic | 30 | 65.73% | 60.75% |
| intermittent | 766 | 103.73% | 99.76% |
| lumpy | 102 | 83.59% | 81.48% |

LightGBM trained 1,500 trees on 1,272,516 rows from 53 forecast origins 28 days apart, in 56 s. Top features by gain: 28-day mean demand 37.6%, 14-day mean demand 27.1%, 364-day mean demand 6.7%, item 5.4%, 112-day mean demand 4.3%.
