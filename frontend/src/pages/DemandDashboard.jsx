import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { authFetch } from "../api";
import { useAuth } from "../AuthContext";
import { formatDateTime, formatQuantity } from "../format";
import { postForecast } from "../forecastJobs";
import PageHeader from "../components/PageHeader";
import LineChart from "../components/charts/LineChart";
import BarList from "../components/charts/BarList";
import ColumnChart from "../components/charts/ColumnChart";
import Sparkline from "../components/charts/Sparkline";
import { isoDate, longDate, shortDate } from "../components/charts/chartMath";

const MODEL_LABELS = {
  rolling_average_7d: "7-day average",
  rolling_average_14d: "14-day average",
  rolling_average_30d: "30-day average",
  seasonal_naive_7d: "Seasonal naive",
  arima_with_fallback: "ARIMA(1,1,1)",
  lightgbm: "LightGBM",
};
// Saved prediction names for each benchmark model, used to read one series.
const MODEL_RESULT_NAMES = {
  rolling_average_7d: ["7-day rolling average"],
  rolling_average_14d: ["14-day rolling average"],
  rolling_average_30d: ["30-day rolling average"],
  seasonal_naive_7d: ["Seasonal naive (weekly)"],
  arima_with_fallback: ["ARIMA(1,1,1)", "ARIMA(1,1,1) fallback"],
  lightgbm: ["LightGBM", "LightGBM fallback"],
};
const PATTERNS = {
  smooth: { label: "Smooth", detail: "sells most days, steady quantities" },
  erratic: { label: "Erratic", detail: "sells most days, quantities swing" },
  intermittent: { label: "Intermittent", detail: "many zero days, steady quantities" },
  lumpy: { label: "Lumpy", detail: "many zero days, quantities swing" },
  no_demand: { label: "No recent demand", detail: "no sale in the last 365 days" },
};
const PERIODS = [28, 91, 182, 364];
const DRILLDOWN_HISTORY_DAYS = 56;

function errorMessage(data, fallback) {
  if (typeof data?.detail === "string") return data.detail;
  if (Array.isArray(data?.detail)) return data.detail.map(item => item.msg).filter(Boolean).join("; ") || fallback;
  if (typeof data?.detail?.message === "string") return data.detail.message;
  return fallback;
}

async function getJson(path, signal) {
  const response = await authFetch(path, { signal });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(errorMessage(data, "The request failed."));
  return data;
}

function percent(value, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  return `${Number(value).toFixed(digits)}%`;
}

function signedPercent(value, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const number = Number(value);
  const sign = number > 0 ? "+" : number < 0 ? "−" : "";
  return `${sign}${Math.abs(number).toFixed(digits)}%`;
}

function decimal(value, digits = 3) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  return Number(value).toFixed(digits);
}

function signedDecimal(value, digits = 3) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const number = Number(value);
  return `${number > 0 ? "+" : number < 0 ? "−" : ""}${Math.abs(number).toFixed(digits)}`;
}

function interval(ci) {
  if (!Array.isArray(ci) || ci.length !== 2) return null;
  return `${Number(ci[0]).toFixed(1)}% to ${Number(ci[1]).toFixed(1)}%`;
}

/** The same interval, read as a change in LightGBM's error (negative is better). */
function errorChangeInterval(ci) {
  if (!Array.isArray(ci) || ci.length !== 2) return null;
  return `${signedPercent(-ci[1])} to ${signedPercent(-ci[0])}`;
}

function addDays(value, days) {
  const date = isoDate(value);
  date.setDate(date.getDate() + days);
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function dateRange(start, end) {
  const days = [];
  for (let current = start; current <= end; current = addDays(current, 1)) days.push(current);
  return days;
}

function movingAverage(values, window) {
  return values.map((_, index) => {
    if (index < window - 1) return null;
    const slice = values.slice(index - window + 1, index + 1);
    return slice.reduce((total, value) => total + value, 0) / window;
  });
}

function runLabel(run) {
  const when = run.completed_at || run.started_at;
  const window = run.window || {};
  const base = run.kind === "m5_evaluation" ? window.label : `${run.source} holdout comparison`;
  const series = run.series ? ` · ${formatQuantity(run.series)} series` : "";
  const status = run.status === "success" ? "" : ` · ${run.status}`;
  return `#${run.id} · ${base}${series}${when ? ` · ${formatDateTime(when)}` : ""}${status}`;
}

function SummaryCell({ label, value, foot, tone }) {
  return (
    <div className={`summary-cell summary-cell--static${tone ? ` summary-cell--${tone}` : ""}`}>
      <dt className="summary-cell__label">{label}</dt>
      <dd className="summary-cell__value">{value}</dd>
      {foot && <dd className="summary-cell__foot">{foot}</dd>}
    </div>
  );
}

function SectionHead({ id, eyebrow, title, children }) {
  return (
    <div className="dash-section__head">
      <div>
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h2 className="dash-section__title" id={id}>{title}</h2>
      </div>
      {children && <div className="dash-section__controls">{children}</div>}
    </div>
  );
}

function Segmented({ label, options, value, onChange, disabled }) {
  return (
    <div className="activity-range" role="group" aria-label={label}>
      {options.map(option => (
        <button
          type="button"
          key={option.value}
          className={`activity-range__button${value === option.value ? " is-active" : ""}`}
          aria-pressed={value === option.value}
          disabled={disabled}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

function Elapsed({ since }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.round((now - since) / 1000));
  return <span className="dash-elapsed">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</span>;
}

function BenchmarkLauncher({ onStarted, onFinished, disabled }) {
  const [experiment, setExperiment] = useState("final");
  const [seriesLimit, setSeriesLimit] = useState(1000);
  const [arimaLimit, setArimaLimit] = useState(100);
  const [running, setRunning] = useState(null);
  const [error, setError] = useState("");

  const start = async event => {
    event.preventDefault();
    if (running) return;
    setError("");
    const startedAt = Date.now();
    setRunning({ startedAt, status: "starting" });
    onStarted?.();
    try {
      const { ok, data } = await postForecast(
        "/forecasts/m5-evaluations",
        { experiment, series_limit: seriesLimit, max_arima_series: Math.min(arimaLimit, seriesLimit) },
        { onProgress: progress => setRunning({ startedAt, status: progress.status }) },
      );
      if (!ok) throw new Error(errorMessage(data, "The benchmark did not finish."));
      onFinished?.(data.run_id);
    } catch (caught) {
      setError(caught.message || "The benchmark did not finish.");
      onFinished?.(null);
    } finally {
      setRunning(null);
    }
  };

  return (
    <form className="dash-launcher" onSubmit={start} aria-busy={Boolean(running)}>
      <fieldset disabled={Boolean(running) || disabled}>
        <legend className="dash-launcher__legend">Run the M5 benchmark</legend>
        <label className="dash-launcher__field">
          <span className="input-label">Split</span>
          <select className="select" value={experiment} onChange={event => setExperiment(event.target.value)}>
            <option value="final">Final (d_1914–d_1941)</option>
            <option value="development">Development (d_1886–d_1913)</option>
          </select>
        </label>
        <label className="dash-launcher__field">
          <span className="input-label">Series</span>
          <select className="select" value={seriesLimit} onChange={event => setSeriesLimit(Number(event.target.value))}>
            {[100, 250, 500, 1000].map(size => <option key={size} value={size}>{formatQuantity(size)}</option>)}
          </select>
        </label>
        <label className="dash-launcher__field">
          <span className="input-label">ARIMA fits</span>
          <select className="select" value={arimaLimit} onChange={event => setArimaLimit(Number(event.target.value))}>
            {[50, 100, 250].map(size => <option key={size} value={size}>{size}</option>)}
          </select>
        </label>
        <button className="btn btn-primary" type="submit">
          {running ? "Running…" : "Run benchmark"}
        </button>
      </fieldset>
      {running && (
        <p className="dash-launcher__status" role="status">
          <span className="spinner" aria-hidden="true" />
          {running.status === "queued" ? "Queued" : "Training six models on the same history"} · <Elapsed since={running.startedAt} />
        </p>
      )}
      {error && <div className="alert alert-error" role="alert">{error}</div>}
    </form>
  );
}

function Leaderboard({ report }) {
  const benchmark = report.benchmark;
  const models = [...report.models].sort((a, b) => {
    const left = a.metrics?.wape_pct ?? Infinity;
    const right = b.metrics?.wape_pct ?? Infinity;
    return left - right;
  });
  const worst = Math.max(...models.map(model => model.metrics?.wape_pct || 0));
  return (
    <div className="table-container">
      <table className="leaderboard" aria-label="Model accuracy on the holdout">
        <thead>
          <tr>
            <th scope="col">Model</th>
            <th scope="col" className="num">WAPE ↓</th>
            <th scope="col" className="num">RMSSE ↓</th>
            <th scope="col" className="num">MASE ↓</th>
            <th scope="col" className="num">MAE ↓</th>
            <th scope="col" className="num">Bias</th>
            <th scope="col" className="num">LightGBM error vs this model</th>
            <th scope="col" className="num">Series LightGBM wins</th>
          </tr>
        </thead>
        <tbody>
          {models.map((model, index) => {
            const metrics = model.metrics || {};
            const versus = benchmark?.versus?.[model.key];
            const isChallenger = model.key === "lightgbm";
            const isBest = benchmark?.best_baseline === model.key;
            const width = worst > 0 && metrics.wape_pct ? (metrics.wape_pct / worst) * 100 : 0;
            return (
              <tr key={model.key} className={isChallenger ? "is-challenger" : undefined}>
                <th scope="row">
                  <span className="leaderboard__rank">{index + 1}</span>
                  <span className="leaderboard__name">{MODEL_LABELS[model.key] || model.label}</span>
                  {isBest && <span className="badge badge-info">Best baseline</span>}
                </th>
                <td className="num">
                  <span className="leaderboard__bar" aria-hidden="true"><span style={{ width: `${width}%` }} /></span>
                  {percent(metrics.wape_pct, 2)}
                </td>
                <td className="num">{decimal(metrics.rmsse)}</td>
                <td className="num">{decimal(metrics.mase)}</td>
                <td className="num">{decimal(metrics.mae)}</td>
                <td className="num">{signedDecimal(metrics.bias)}</td>
                <td className="num">
                  {isChallenger || !versus ? <span className="muted">—</span> : (
                    <>
                      <span className={versus.wape_pct?.relative_improvement_pct > 0 ? "delta-good" : "delta-bad"}>
                        {signedPercent(-versus.wape_pct?.relative_improvement_pct)}
                      </span>
                      {versus.wape_pct?.ci95 && <span className="leaderboard__ci">95% CI {errorChangeInterval(versus.wape_pct.ci95)}</span>}
                    </>
                  )}
                </td>
                <td className="num">
                  {isChallenger || !versus ? <span className="muted">—</span> : percent(versus.series_win_rate_pct, 0)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function SeriesDrilldown({ report, item, onClose }) {
  const [state, setState] = useState({ loading: true, error: "", chart: null });
  const benchmark = report.benchmark;
  const best = benchmark?.best_baseline;
  const holdoutStart = report.window?.holdout_start;
  const holdoutEnd = report.window?.holdout_end;

  useEffect(() => {
    if (!holdoutStart || !holdoutEnd) return undefined;
    const controller = new AbortController();
    const load = async () => {
      setState({ loading: true, error: "", chart: null });
      try {
        const start = addDays(holdoutStart, -DRILLDOWN_HISTORY_DAYS);
        const query = `product_id=${item.product_id}&warehouse_id=${item.warehouse_id}`;
        const [history, results] = await Promise.all([
          getJson(`/forecasts/demand-history?source=${report.run.source}&${query}&start=${start}&end=${holdoutEnd}`, controller.signal),
          getJson(`/forecasts/runs/${report.run.id}/results?${query}&limit=500`, controller.signal),
        ]);
        const labels = dateRange(start, holdoutEnd);
        const actual = new Map((history.data || []).map(day => [day.date, day.units]));
        const byModel = {};
        (results.data || []).forEach(row => {
          const date = String(row.forecast_date).slice(0, 10);
          Object.entries(MODEL_RESULT_NAMES).forEach(([key, names]) => {
            if (names.includes(row.model_name)) {
              byModel[key] = byModel[key] || new Map();
              byModel[key].set(date, Number(row.predicted_demand));
            }
          });
        });
        const forecastValues = key => labels.map(date => (byModel[key]?.has(date) ? byModel[key].get(date) : null));
        setState({
          loading: false,
          error: "",
          chart: {
            labels,
            divider: labels.indexOf(holdoutStart),
            series: [
              { key: "actual", label: "Actual", tone: "actual", values: labels.map(date => actual.get(date) ?? 0) },
              { key: "lightgbm", label: "LightGBM", tone: "challenger", values: forecastValues("lightgbm") },
              ...(best ? [{ key: best, label: MODEL_LABELS[best], tone: "baseline", dashed: true, values: forecastValues(best) }] : []),
              { key: "seasonal_naive_7d", label: "Seasonal naive", tone: "muted", values: forecastValues("seasonal_naive_7d"), hidden: true },
            ],
          },
        });
      } catch (caught) {
        if (caught.name !== "AbortError") setState({ loading: false, error: caught.message, chart: null });
      }
    };
    load();
    return () => controller.abort();
  }, [best, holdoutEnd, holdoutStart, item.product_id, item.warehouse_id, report.run.id, report.run.source]);

  return (
    <div className="dash-drilldown" aria-live="polite">
      <div className="dash-drilldown__head">
        <div>
          <h4 className="dash-card__title">{item.product_name || item.sku || `Product ${item.product_id}`}</h4>
          <p className="muted dash-note">
            {item.sku}{item.warehouse_code ? ` · ${item.warehouse_code}` : ""} · {PATTERNS[item.pattern]?.label || item.pattern} demand ·
            LightGBM MAE {decimal(item.challenger_mae)} vs {decimal(item.baseline_mae)}
          </p>
        </div>
        <button className="btn btn-ghost btn-xs" type="button" onClick={onClose}>Close</button>
      </div>
      {state.loading ? (
        <div className="empty-state"><div className="empty-state-text">Loading the series…</div></div>
      ) : state.error ? (
        <div className="alert alert-error" role="alert">{state.error}</div>
      ) : state.chart && (
        <LineChart
          key={`${report.run.id}-${item.product_id}-${item.warehouse_id}`}
          labels={state.chart.labels}
          series={state.chart.series}
          divider={{ index: state.chart.divider, label: "Holdout" }}
          formatValue={value => formatQuantity(value)}
          ariaLabel={`Daily units for ${item.sku || item.product_name}: ${DRILLDOWN_HISTORY_DAYS} days of training history, then the holdout with each model's forecast`}
          height={240}
        />
      )}
    </div>
  );
}

function Highlights({ report, onSelect, selected }) {
  const highlights = report.benchmark?.highlights;
  if (!highlights || (!highlights.gains?.length && !highlights.losses?.length)) return null;
  const baselineLabel = MODEL_LABELS[highlights.baseline];
  const renderList = (items, kind) => (
    <ul className="highlight-list">
      {items.map(item => {
        const key = `${item.product_id}-${item.warehouse_id}`;
        const active = selected && `${selected.product_id}-${selected.warehouse_id}` === key;
        return (
          <li key={key}>
            <button type="button" className="highlight-list__item" aria-pressed={active} onClick={() => onSelect(active ? null : item)}>
              <span className="highlight-list__name">{item.product_name || item.sku || `Product ${item.product_id}`}</span>
              <span className="highlight-list__meta">{item.warehouse_code || `Warehouse ${item.warehouse_id}`} · {PATTERNS[item.pattern]?.label || item.pattern}</span>
              <span className={`highlight-list__value ${kind === "gain" ? "delta-good" : "delta-bad"}`}>
                {kind === "gain" ? "−" : "+"}{formatQuantity(Math.abs(item.absolute_error_saved))} units of error
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
  return (
    <div className="grid-2 dash-grid">
      <section className="dash-card" aria-labelledby="highlights-gains">
        <h3 className="dash-card__title" id="highlights-gains">Largest gains</h3>
        <p className="muted dash-note">Series where LightGBM removed the most absolute error compared with the {baselineLabel?.toLowerCase()}.</p>
        {highlights.gains?.length ? renderList(highlights.gains, "gain") : <p className="muted">None</p>}
      </section>
      <section className="dash-card" aria-labelledby="highlights-losses">
        <h3 className="dash-card__title" id="highlights-losses">Largest misses</h3>
        <p className="muted dash-note">Series where the {baselineLabel?.toLowerCase()} was closer. Worth reading before trusting the average.</p>
        {highlights.losses?.length ? renderList(highlights.losses, "loss") : <p className="muted">None</p>}
      </section>
    </div>
  );
}

function BenchmarkReport({ report }) {
  const [selectedSeries, setSelectedSeries] = useState(null);
  const benchmark = report.benchmark;
  const metrics = Object.fromEntries(report.models.map(model => [model.key, model.metrics || {}]));
  const challenger = metrics.lightgbm;
  const best = benchmark?.best_baseline;
  const versusBest = best ? benchmark.versus?.[best] : null;
  const window = report.window || {};
  const lightgbm = report.lightgbm || {};

  if (!challenger || !benchmark) {
    return (
      <div className="alert alert-warning" role="status">
        This run predates the LightGBM benchmark, so it only has baseline scores. Run the benchmark again to compare LightGBM.
      </div>
    );
  }

  const improvement = versusBest?.wape_pct?.relative_improvement_pct;
  const ciLow = versusBest?.wape_pct?.ci95?.[0];
  const horizon = benchmark.horizon;
  const daily = benchmark.daily_totals;
  const horizonSeries = [
    { key: "lightgbm", label: "LightGBM", tone: "challenger", values: horizon.models.lightgbm.wape_pct },
    ...(best ? [{ key: best, label: MODEL_LABELS[best], tone: "baseline", dashed: true, values: horizon.models[best].wape_pct }] : []),
    ...Object.keys(horizon.models)
      .filter(key => key !== "lightgbm" && key !== best)
      .map(key => ({ key, label: MODEL_LABELS[key] || key, tone: "muted", values: horizon.models[key].wape_pct, hidden: key !== "seasonal_naive_7d" })),
  ];
  const dailySeries = [
    { key: "actual", label: "Actual", tone: "actual", values: daily.actual },
    { key: "lightgbm", label: "LightGBM", tone: "challenger", values: daily.models.lightgbm },
    ...(best ? [{ key: best, label: MODEL_LABELS[best], tone: "baseline", dashed: true, values: daily.models[best] }] : []),
    ...Object.keys(daily.models)
      .filter(key => key !== "lightgbm" && key !== best)
      .map(key => ({ key, label: MODEL_LABELS[key] || key, tone: "muted", values: daily.models[key], hidden: true })),
  ];
  const importance = (lightgbm.feature_importance || []).slice(0, 10).map((feature, index) => ({
    key: feature.feature,
    label: feature.label,
    value: feature.gain_pct,
    tone: index === 0 ? "challenger" : "muted",
  }));

  return (
    <>
      <section className="summary-band" aria-label="Headline result">
        <dl className="summary-band__grid">
          <SummaryCell
            label="LightGBM WAPE"
            value={percent(challenger.wape_pct)}
            foot={`RMSSE ${decimal(challenger.rmsse)} · MASE ${decimal(challenger.mase, 2)}`}
          />
          <SummaryCell
            label="Best baseline WAPE"
            value={percent(metrics[best]?.wape_pct)}
            foot={MODEL_LABELS[best]}
          />
          <SummaryCell
            label="Error reduction"
            value={percent(improvement)}
            tone={ciLow > 0 ? "good" : improvement > 0 ? undefined : "bad"}
            foot={versusBest?.wape_pct?.ci95 ? `95% CI ${interval(versusBest.wape_pct.ci95)} · RMSSE ${signedPercent(-versusBest.rmsse?.relative_improvement_pct)}` : null}
          />
          <SummaryCell
            label="Series won"
            value={percent(versusBest?.series_win_rate_pct, 0)}
            foot={`${formatQuantity(versusBest?.series_wins)} of ${formatQuantity((versusBest?.series_wins || 0) + (versusBest?.series_losses || 0))} decided series`}
          />
        </dl>
      </section>

      <p className="dash-protocol">
        <strong>{window.label}</strong>
        {window.training_day_range ? ` · trained on ${window.training_day_range}` : ""} ({window.training_start} to {window.training_end})
        {" · "}scored on {window.holdout_day_range || "the holdout"} ({window.holdout_start} to {window.holdout_end})
        {" · "}{formatQuantity(report.series)} series, {formatQuantity(report.observations)} daily observations
        {report.series_sample_truncated ? " · deterministic sample" : ""}
      </p>

      <Leaderboard report={report} />

      <div className="grid-2 dash-grid">
        <section className="dash-card" aria-labelledby="chart-horizon">
          <h3 className="dash-card__title" id="chart-horizon">Error by days ahead</h3>
          <p className="muted dash-note">WAPE on each day of the holdout. Day 1 is the day after the training cutoff.</p>
          <LineChart
            key={`horizon-${report.run.id}`}
            labels={horizon.days_ahead.map(String)}
            series={horizonSeries}
            formatLabel={label => `d${label}`}
            formatTooltipLabel={label => `Day ${label} ahead`}
            formatValue={value => percent(value, 0)}
            ariaLabel="WAPE by forecast day for LightGBM and the baselines"
          />
        </section>
        <section className="dash-card" aria-labelledby="chart-daily">
          <h3 className="dash-card__title" id="chart-daily">Total demand, actual vs forecast</h3>
          <p className="muted dash-note">Units summed across every scored series, per holdout day.</p>
          <LineChart
            key={`daily-${report.run.id}`}
            labels={daily.dates}
            series={dailySeries}
            formatValue={value => formatQuantity(value)}
            ariaLabel="Daily total demand against the LightGBM and baseline forecasts over the holdout"
          />
        </section>
      </div>

      <div className="grid-2 dash-grid">
        <section className="dash-card" aria-labelledby="chart-importance">
          <h3 className="dash-card__title" id="chart-importance">What the model relies on</h3>
          <p className="muted dash-note">
            Share of total split gain in the final model.
            {lightgbm.boosting_rounds ? ` ${formatQuantity(lightgbm.boosting_rounds)} trees from ${formatQuantity(lightgbm.training_rows)} training rows.` : ""}
          </p>
          {importance.length ? (
            <BarList items={importance} formatValue={value => percent(value)} ariaLabel="LightGBM feature importance by gain" />
          ) : (
            <p className="muted">{lightgbm.used_fallback ? `LightGBM fell back to a rolling average (${String(lightgbm.fallback_reason || "").replaceAll("_", " ")}).` : "No importance was saved."}</p>
          )}
        </section>
        <section className="dash-card" aria-labelledby="table-segments">
          <h3 className="dash-card__title" id="table-segments">Accuracy by demand pattern</h3>
          <p className="muted dash-note">Syntetos–Boylan classes from each series' last 365 training days.</p>
          <div className="table-container">
            <table aria-labelledby="table-segments">
              <thead>
                <tr>
                  <th scope="col">Pattern</th>
                  <th scope="col" className="num">Series</th>
                  <th scope="col" className="num">{MODEL_LABELS[best]}</th>
                  <th scope="col" className="num">LightGBM</th>
                  <th scope="col" className="num">Change</th>
                </tr>
              </thead>
              <tbody>
                {benchmark.segments.map(segment => {
                  const base = segment.models[best]?.wape_pct;
                  const ours = segment.models.lightgbm?.wape_pct;
                  const change = base && ours !== null && ours !== undefined ? 100 * (ours / base - 1) : null;
                  return (
                    <tr key={segment.pattern}>
                      <th scope="row">
                        <span className="cell-strong">{PATTERNS[segment.pattern]?.label || segment.pattern}</span>
                        <span className="cell-sub">{PATTERNS[segment.pattern]?.detail}</span>
                      </th>
                      <td className="num">{formatQuantity(segment.series)}</td>
                      <td className="num">{percent(base)}</td>
                      <td className="num">{percent(ours)}</td>
                      <td className="num">
                        <span className={change === null ? "muted" : change < 0 ? "delta-good" : "delta-bad"}>{signedPercent(change)}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <Highlights report={report} selected={selectedSeries} onSelect={setSelectedSeries} />
      {selectedSeries && (
        <SeriesDrilldown key={`${selectedSeries.product_id}-${selectedSeries.warehouse_id}`} report={report} item={selectedSeries} onClose={() => setSelectedSeries(null)} />
      )}

      <details className="dash-method">
        <summary>How this is measured</summary>
        <ul>
          <li>Every model forecasts the same {horizon.days_ahead.length} holdout days from the same training cutoff and never sees the holdout. The baselines are 7-, 14-, and 30-day moving averages, a weekly seasonal naive forecast (the M5 competition benchmark), and ARIMA(1,1,1) with a 7-day fallback for series it cannot fit.</li>
          <li>LightGBM is one model trained across every series. It forecasts each horizon day directly from features known at the cutoff, so errors do not compound, and it uses Tweedie loss for zero-heavy demand. Its settings were chosen on three earlier backtests (cutoffs d_1829, d_1857, d_1885) before the final split was scored.</li>
          <li>WAPE is total absolute error divided by total demand. RMSSE is the M5 metric: each series' RMSE scaled by its own day-to-day variation, then averaged. MASE does the same with absolute error. Bias is the mean of forecast minus actual.</li>
          <li>The error reduction is relative to the best baseline by WAPE. Its 95% interval comes from {formatQuantity(benchmark.bootstrap?.replicates)} paired bootstrap resamples of whole series. A series is won when LightGBM's MAE is lower.</li>
        </ul>
      </details>
    </>
  );
}

function BenchmarkSection({ canRun }) {
  const [runs, setRuns] = useState([]);
  const [runsLoaded, setRunsLoaded] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [benchmarkRunning, setBenchmarkRunning] = useState(false);

  const loadRuns = useCallback(async (preferId = null) => {
    try {
      const data = await getJson("/forecasts/benchmarks?limit=50");
      const list = data.data || [];
      setRuns(list);
      setSelectedId(current => {
        if (preferId && list.some(run => run.id === preferId)) return preferId;
        if (current && list.some(run => run.id === current && run.status === "success")) return current;
        const preferred = list.find(run => run.status === "success" && run.kind === "m5_evaluation" && run.includes_lightgbm)
          || list.find(run => run.status === "success" && run.includes_lightgbm)
          || list.find(run => run.status === "success");
        return preferred?.id ?? null;
      });
    } catch (caught) {
      setError(caught.message || "Could not load benchmark runs.");
    } finally {
      setRunsLoaded(true);
    }
  }, []);

  useEffect(() => { loadRuns(); }, [loadRuns]);

  useEffect(() => {
    if (!selectedId) {
      setReport(null);
      return undefined;
    }
    const controller = new AbortController();
    const load = async () => {
      setLoading(true);
      setError("");
      try {
        setReport(await getJson(`/forecasts/runs/${selectedId}/benchmark`, controller.signal));
      } catch (caught) {
        if (caught.name !== "AbortError") {
          setReport(null);
          setError(caught.message || "Could not load the benchmark report.");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    load();
    return () => controller.abort();
  }, [selectedId]);

  const successful = runs.filter(run => run.status === "success");

  return (
    <section className="dash-section" aria-labelledby="dash-benchmark" aria-busy={loading}>
      <SectionHead id="dash-benchmark" eyebrow="Forecast accuracy" title="LightGBM against the baselines">
        {successful.length > 0 && (
          <label className="dash-select">
            <span className="visually-hidden">Benchmark run</span>
            <select className="select" value={selectedId || ""} onChange={event => setSelectedId(Number(event.target.value))}>
              {successful.map(run => <option key={run.id} value={run.id}>{runLabel(run)}</option>)}
            </select>
          </label>
        )}
      </SectionHead>

      {canRun && (
        <BenchmarkLauncher
          disabled={!runsLoaded}
          onStarted={() => setBenchmarkRunning(true)}
          onFinished={runId => {
            setBenchmarkRunning(false);
            loadRuns(runId);
          }}
        />
      )}

      {error && <div className="alert alert-error" role="alert">{error}</div>}

      {!runsLoaded || (loading && !report) ? (
        <div className="dash-card"><div className="empty-state"><div className="empty-state-text">Loading benchmark results…</div></div></div>
      ) : !successful.length ? (
        <div className="dash-card dash-empty">
          <h3 className="dash-card__title">No benchmark has run yet</h3>
          <p className="muted">
            {benchmarkRunning
              ? "The first benchmark is training. Results appear here when it finishes."
              : canRun
                ? "Run the M5 benchmark above. It scores LightGBM and five baselines on the same 28-day holdout. Load the M5 sample first if the test catalog is empty (see the README)."
                : "Ask someone with reports write access to run the M5 benchmark."}
          </p>
        </div>
      ) : report && <BenchmarkReport key={report.run.id} report={report} />}
    </section>
  );
}

function DemandSection({ canRun }) {
  const [source, setSource] = useState("WMS");
  const [days, setDays] = useState(91);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [forecasting, setForecasting] = useState(null);
  const [forecastError, setForecastError] = useState("");
  const autoSwitched = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      setLoading(true);
      setError("");
      try {
        const data = await getJson(`/forecasts/demand-summary?source=${source}&days=${days}`, controller.signal);
        // A new install has no outbound demand yet. Show the M5 sample instead
        // of an empty dashboard, once, without overriding a later choice.
        if (!data.has_demand && source === "WMS" && !autoSwitched.current) {
          autoSwitched.current = true;
          setSource("M5");
          return;
        }
        setSummary(data);
      } catch (caught) {
        if (caught.name !== "AbortError") setError(caught.message || "Could not load demand.");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    load();
    return () => controller.abort();
  }, [days, refreshKey, source]);

  const chart = useMemo(() => {
    if (!summary?.has_demand) return null;
    const history = summary.daily || [];
    const forecast = summary.forecast;
    const end = forecast && forecast.end > summary.period.end ? forecast.end : summary.period.end;
    const labels = dateRange(summary.period.start, end);
    const actual = new Map(history.map(day => [day.date, day.units]));
    const actualValues = labels.map(date => (date <= summary.period.end ? actual.get(date) ?? 0 : null));
    const average = movingAverage(actualValues.map(value => value ?? 0), 7).map((value, index) => (actualValues[index] === null ? null : value));
    const predicted = new Map((forecast?.data || []).map(day => [day.date, day.units]));
    const series = [
      { key: "actual", label: "Daily units", tone: "muted", values: actualValues },
      { key: "average", label: "7-day average", tone: "actual", values: average },
    ];
    if (forecast) {
      series.push({
        key: "forecast",
        label: `${forecast.model_name} forecast`,
        tone: "challenger",
        values: labels.map(date => (predicted.has(date) ? predicted.get(date) : null)),
      });
    }
    const firstForecast = forecast ? labels.findIndex(date => predicted.has(date)) : -1;
    return { labels, series, divider: firstForecast > 0 ? { index: firstForecast, label: "Forecast" } : null };
  }, [summary]);

  const runForecast = async () => {
    if (forecasting) return;
    setForecastError("");
    setForecasting({ startedAt: Date.now() });
    try {
      const { ok, data } = await postForecast("/forecasts/lightgbm", { source, horizon_days: 28 });
      if (!ok) throw new Error(errorMessage(data, "The forecast did not finish."));
      setRefreshKey(key => key + 1);
    } catch (caught) {
      setForecastError(caught.message || "The forecast did not finish.");
    } finally {
      setForecasting(null);
    }
  };

  const kpis = summary?.kpis;
  const forecastTotal = summary?.forecast?.data?.reduce((total, day) => total + day.units, 0);
  const peakWeekday = summary?.weekday_profile?.reduce((top, day) => (day.average_units > (top?.average_units ?? -1) ? day : top), null);

  return (
    <section className="dash-section" aria-labelledby="dash-demand" aria-busy={loading}>
      <SectionHead id="dash-demand" eyebrow="Demand" title="Where demand is heading">
        <Segmented
          label="Demand source"
          value={source}
          onChange={value => { autoSwitched.current = true; setSource(value); }}
          options={[{ value: "WMS", label: "Operational" }, { value: "M5", label: "M5 sample" }]}
        />
        <Segmented
          label="Period"
          value={days}
          onChange={setDays}
          options={PERIODS.map(value => ({ value, label: `${value}d` }))}
        />
      </SectionHead>

      {error && <div className="alert alert-error" role="alert">{error}</div>}

      {loading && !summary ? (
        <div className="dash-card"><div className="empty-state"><div className="empty-state-text">Loading demand…</div></div></div>
      ) : !summary?.has_demand ? (
        <div className="dash-card dash-empty">
          <h3 className="dash-card__title">No {source === "WMS" ? "operational" : "M5"} demand yet</h3>
          <p className="muted">
            {source === "WMS"
              ? "Outbound shipments from operational warehouses become demand history. Record some, or switch to the M5 sample."
              : "Load the M5 sample into the test catalog with the bootstrap and loader scripts in the README."}
          </p>
        </div>
      ) : (
        <>
          <section className="summary-band" aria-label="Demand summary">
            <dl className="summary-band__grid">
              <SummaryCell
                label={`Units, last ${summary.period_days} days`}
                value={formatQuantity(kpis.units)}
                foot={kpis.change_pct === null ? "No earlier period to compare" : `${signedPercent(kpis.change_pct)} vs the ${summary.period_days} days before`}
                tone={kpis.change_pct > 0 ? "good" : undefined}
              />
              <SummaryCell
                label="Average per day"
                value={formatQuantity(kpis.average_daily_units)}
                foot={kpis.peak_day ? `Peak ${formatQuantity(kpis.peak_day.units)} on ${shortDate(kpis.peak_day.date)}` : null}
              />
              <SummaryCell
                label="Selling series"
                value={formatQuantity(kpis.active_series)}
                foot={`${formatQuantity(kpis.active_products)} products with a sale`}
              />
              <SummaryCell
                label={`Forecast, next ${summary.forecast?.data?.length || 28} days`}
                value={summary.forecast ? formatQuantity(forecastTotal) : "—"}
                foot={summary.forecast ? `${summary.forecast.model_name} · run #${summary.forecast.run_id}` : "No current forward forecast"}
              />
            </dl>
          </section>

          <section className="dash-card" aria-labelledby="chart-demand">
            <div className="dash-card__row">
              <div>
                <h3 className="dash-card__title" id="chart-demand">Daily demand</h3>
                <p className="muted dash-note">
                  {longDate(summary.period.start)} to {longDate(summary.period.end)}
                  {summary.forecast ? ` · forecast ${shortDate(summary.forecast.start)} to ${shortDate(summary.forecast.end)} for ${formatQuantity(summary.forecast.series)} series` : ""}
                </p>
              </div>
              {canRun && (
                <button className="btn btn-secondary btn-sm" type="button" onClick={runForecast} disabled={Boolean(forecasting)}>
                  {forecasting ? <>Forecasting… <Elapsed since={forecasting.startedAt} /></> : "Forecast next 28 days with LightGBM"}
                </button>
              )}
            </div>
            {forecastError && <div className="alert alert-error" role="alert">{forecastError}</div>}
            {chart && (
              <LineChart
                key={`${summary.source}-${summary.period_days}-${summary.forecast?.run_id || "none"}`}
                labels={chart.labels}
                series={chart.series}
                divider={chart.divider}
                formatValue={value => formatQuantity(value)}
                ariaLabel={`Daily ${summary.source} demand over ${summary.period_days} days with the latest forecast`}
                height={280}
              />
            )}
          </section>

          <div className="grid-2 dash-grid">
            <section className="dash-card" aria-labelledby="chart-weekday">
              <h3 className="dash-card__title" id="chart-weekday">Average units by weekday</h3>
              <p className="muted dash-note">{peakWeekday ? `${peakWeekday.label} is the busiest day in this period.` : ""}</p>
              <ColumnChart
                items={(summary.weekday_profile || []).map(day => ({
                  key: day.weekday,
                  label: day.label,
                  value: day.average_units,
                  emphasis: peakWeekday?.weekday === day.weekday,
                  title: `${day.label}: ${formatQuantity(day.average_units)} units on average`,
                }))}
                formatValue={value => formatQuantity(value)}
                ariaLabel="Average daily units by weekday"
              />
            </section>
            <section className="dash-card" aria-labelledby="table-top-products">
              <h3 className="dash-card__title" id="table-top-products">Top products</h3>
              <p className="muted dash-note">By units in the period, with the weekly trend and the change from the period before.</p>
              {summary.top_products?.length ? (
                <ol className="top-products">
                  {summary.top_products.map(product => (
                    <li className="top-products__row" key={product.product_id}>
                      <span className="top-products__id">
                        <span className="top-products__name">{product.product_name}</span>
                        <span className="top-products__sku">{product.sku}</span>
                      </span>
                      <Sparkline values={product.weekly} />
                      <span className="top-products__units">{formatQuantity(product.units)}</span>
                      <span className={`top-products__change ${product.change_pct === null ? "muted" : product.change_pct >= 0 ? "delta-good" : "delta-bad"}`}>
                        {product.change_pct === null ? "new" : signedPercent(product.change_pct)}
                      </span>
                    </li>
                  ))}
                </ol>
              ) : <p className="muted">No product sold in this period.</p>}
            </section>
          </div>
        </>
      )}
    </section>
  );
}

export default function DemandDashboard() {
  const { can } = useAuth();
  const canRun = can("reports", "write");
  return (
    <section className="demand-dashboard">
      <PageHeader
        eyebrow="Reports"
        title="Demand Dashboard"
        subtitle="Holdout accuracy for LightGBM and five baselines, and the demand behind it"
        actions={<Link className="btn btn-secondary btn-xs" to="/forecasts">Forecast workspace</Link>}
      />
      <BenchmarkSection canRun={canRun} />
      <DemandSection canRun={canRun} />
    </section>
  );
}
