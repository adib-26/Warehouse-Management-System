import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { authFetch } from "../api";
import { actionLabel, formatDelta, formatQuantity, formatShortDateTime, parseApiDate } from "../format";
import PageHeader from "../components/PageHeader";
import { AnimatedNumber, FadeItem, GrowBar, Stagger } from "../motion";

const PLACEHOLDER = "—";
const LOW_STOCK_PREVIEW = 5;

/** Fill ratio of on-hand against the low-stock level, clamped to 0–100. */
function fillPercent(quantity, threshold) {
  const amount = Number(quantity);
  const limit = Number(threshold);
  if (!Number.isFinite(amount) || amount <= 0) return 0;
  if (!Number.isFinite(limit) || limit <= 0) return 100;
  return Math.min(100, Math.max(0, (amount / limit) * 100));
}

/** Figures render as dashes until they arrive, so the band keeps its height. */
function figure(value) {
  return value === undefined || value === null ? PLACEHOLDER : <AnimatedNumber value={value} />;
}

function ArrowIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.25" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 12h14M13 6l6 6-6 6" />
    </svg>
  );
}

/**
 * One band of four figures divided by rules. The low-stock cell turns red and
 * offers a review link while anything is at or below its minimum.
 */
function SummaryBand({ stats, activityDays }) {
  const short = Number(stats?.low_stock_count) > 0;
  return (
    <section className="summary-band" aria-label="Stock summary">
      <Stagger as="dl" className="summary-band__grid">
        <FadeItem as="div" className="summary-cell">
          <dt className="summary-cell__label">Total products</dt>
          <dd className="summary-cell__value">
            <Link className="summary-cell__metric-link" to="/products" aria-label="View all products">
              {figure(stats?.total_products)}
            </Link>
          </dd>
        </FadeItem>
        <FadeItem as="div" className="summary-cell">
          <dt className="summary-cell__label">Stock units</dt>
          <dd className="summary-cell__value">
            <Link className="summary-cell__metric-link" to="/products" aria-label="View stock products">
              {figure(stats?.total_stock)}
            </Link>
          </dd>
        </FadeItem>
        <FadeItem as="div" className={`summary-cell${short ? " summary-cell--alarm" : ""}`}>
          <dt className="summary-cell__label">Low stock items</dt>
          <dd className="summary-cell__value">
            <Link className="summary-cell__metric-link" to="/products?low_stock=true" aria-label="View low stock items">
              {figure(stats?.low_stock_count)}
            </Link>
          </dd>
          {short && (
            <dd className="summary-cell__action">
              <span className="summary-cell__link">
                View items <ArrowIcon />
              </span>
            </dd>
          )}
        </FadeItem>
        <FadeItem as="div" className="summary-cell">
          <dt className="summary-cell__label">Activity, {activityDays} days</dt>
          <dd className="summary-cell__value">
            <Link className="summary-cell__metric-link" to="/activity" aria-label="View recent activity">
              {figure(stats?.recent_activity)}
            </Link>
          </dd>
        </FadeItem>
      </Stagger>
    </section>
  );
}

function LowStockLedger({ items }) {
  return (
    <Stagger as="ul" className="stock-ledger">
      {items.map(p => (
        <FadeItem as="li" key={p.id}>
          <Link
            className="stock-ledger__row"
            to={`/products?q=${encodeURIComponent(p.sku)}&low_stock=true`}
            aria-label={`View ${p.name}, ${formatQuantity(p.quantity)} in stock, minimum ${formatQuantity(p.low_stock)}`}
          >
            <span className="stock-ledger__id">
              <span className="stock-ledger__name">{p.name}</span>
              <span className="stock-ledger__sku">{p.sku}</span>
            </span>
            <span className="stock-ledger__level">
              {/* Decorative: the same figures follow as text. */}
              <span className="meter" aria-hidden="true">
                <GrowBar axis="x" className="meter__fill" style={{ width: `${fillPercent(p.quantity, p.low_stock)}%` }} />
              </span>
              <span className="stock-ledger__qty">
                {formatQuantity(p.quantity)}
                <span className="stock-ledger__min"> / {formatQuantity(p.low_stock)}</span>
              </span>
            </span>
          </Link>
        </FadeItem>
      ))}
    </Stagger>
  );
}

function ActivityTimeline({ items }) {
  return (
    <Stagger as="ol" className="timeline">
      {items.map((item, index) => {
        const delta = Number(item.delta);
        const direction = delta > 0 ? "up" : delta < 0 ? "down" : "flat";
        const when = parseApiDate(item.created_at);
        return (
          <FadeItem as="li" key={item.id ?? index}>
            <Link className="timeline__item" to={`/products?q=${encodeURIComponent(item.sku || item.name)}`} aria-label={`View product ${item.name}`}>
              <span className="timeline__name">{item.name}</span>
              <span className={`timeline__delta ledger-num--${direction}`}>
                {delta === 0 || !Number.isFinite(delta) ? PLACEHOLDER : formatDelta(delta)}
              </span>
              <span className="timeline__meta">
                {actionLabel(item.action_type)}
                {item.sku && ` · ${item.sku}`}
                {when && (
                  <>
                    {" · "}
                    <time dateTime={when.toISOString()}>{formatShortDateTime(when)}</time>
                  </>
                )}
              </span>
            </Link>
          </FadeItem>
        );
      })}
    </Stagger>
  );
}

function dateKeyLabel(dateKey, options = { month: "short", day: "numeric" }) {
  const [year, month, day] = dateKey.split("-").map(Number);
  return new Date(year, month - 1, day, 12).toLocaleDateString(undefined, options);
}

function makeActivityDays(dayCount, activityByDay) {
  const counts = new Map((activityByDay || []).map(day => [day.activity_date, Number(day.total) || 0]));
  const todayKey = new Date().toISOString().slice(0, 10);
  const today = new Date(`${todayKey}T00:00:00Z`);
  return Array.from({ length: dayCount }, (_, index) => {
    const date = new Date(today);
    date.setUTCDate(today.getUTCDate() - (dayCount - index - 1));
    const key = date.toISOString().slice(0, 10);
    return { date: key, label: dateKeyLabel(key), total: counts.get(key) || 0 };
  });
}

function ActivityBars({ days, range, selectedDay, onSelect }) {
  const max = Math.max(1, ...days.map(day => day.total));
  return (
    <div className={`activity-chart activity-chart--${range}`} role="group" aria-label="Choose a day to filter activity">
      {days.map((day, index) => {
        const showLabel = range === 7 || index === 0 || index === days.length - 1 || index % 5 === 0;
        const selected = selectedDay === day.date;
        return (
          <button
            type="button"
            key={day.date}
            className="activity-chart__day"
            aria-label={`${dateKeyLabel(day.date, { weekday: "long", month: "long", day: "numeric" })}: ${day.total} movement${day.total === 1 ? "" : "s"}`}
            aria-pressed={selected}
            title={`${day.label}: ${day.total} movement${day.total === 1 ? "" : "s"}`}
            onClick={() => onSelect(selected ? null : day.date)}
          >
            <span className="activity-chart__bar" aria-hidden="true">
              <GrowBar
                delay={index * 0.025}
                style={{ height: `${day.total ? Math.max(8, (day.total / max) * 100) : 0}%` }}
              />
            </span>
            <span className="activity-chart__label">
              {showLabel ? (range === 30 ? dateKeyLabel(day.date, { day: "numeric" }) : day.label) : ""}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function EmptyPanel({ children }) {
  return (
    <div className="empty-state">
      <div className="empty-state-text">{children}</div>
    </div>
  );
}

export default function Dashboard() {
  const [stats, setStats] = useState(null);
  const [lowStock, setLowStock] = useState({ items: [], total: 0 });
  const [recentActivity, setRecentActivity] = useState([]);
  const [activityDays, setActivityDays] = useState(7);
  const [selectedDay, setSelectedDay] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        const [statsRes, lowRes, histRes] = await Promise.all([
          authFetch(`/stats?activity_days=${activityDays}`),
          authFetch(`/products?low_stock=true&limit=${LOW_STOCK_PREVIEW}`),
          authFetch(`/movements?limit=500`),
        ]);
        if (!statsRes.ok || !lowRes.ok || !histRes.ok) throw new Error("Request failed");
        const [statsData, lowData, histData] = await Promise.all([
          statsRes.json(),
          lowRes.json(),
          histRes.json(),
        ]);
        if (!active) return;
        setStats(statsData);
        setLowStock({ items: lowData.data, total: lowData.meta?.total ?? lowData.data.length });
        setRecentActivity(histData.data);
        setError(null);
      } catch {
        if (active) setError("Could not load dashboard data. Check the API connection and reload.");
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    return () => { active = false; };
  }, [refreshKey, activityDays]);

  const asOf = new Date().toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  const activityChartDays = makeActivityDays(activityDays, stats?.activity_by_day);
  const selectedActivityDay = activityChartDays.find(day => day.date === selectedDay);
  const activityItems = recentActivity.filter(item => {
    const date = String(item.created_at || "").slice(0, 10);
    return date >= activityChartDays[0].date && date <= activityChartDays[activityChartDays.length - 1].date
      && (!selectedDay || date === selectedDay);
  });
  const activityPreview = activityItems.slice(0, 8);

  return (
    <section aria-busy={loading}>
      <PageHeader
        eyebrow="Overview"
        title="Dashboard"
        subtitle={`Stock position as of ${asOf}`}
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-xs"
            onClick={() => setRefreshKey(key => key + 1)}
            disabled={loading}
          >
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        }
      />

      {error && (
        <div className="alert alert-error" role="alert" style={{ marginBottom: 20 }}>
          <span>{error}</span>
          <button
            type="button"
            className="btn btn-ghost btn-xs"
            onClick={() => setRefreshKey(key => key + 1)}
            disabled={loading}
          >
            Retry
          </button>
        </div>
      )}

      <SummaryBand stats={stats} activityDays={activityDays} />

      {/* Top-aligned so the shorter panel does not stretch to the timeline's height. */}
      <Stagger as="div" className="grid-2" style={{ alignItems: "start" }}>
        <FadeItem as="section" className="panel" aria-labelledby="dashboard-low-stock">
          <div className="panel__head">
            <h2 className="panel__title" id="dashboard-low-stock">Low stock</h2>
            {lowStock.total > LOW_STOCK_PREVIEW && (
              <Link className="panel__link" to="/products?low_stock=true">View all {lowStock.total}</Link>
            )}
          </div>
          <div className="panel__body">
            {lowStock.items.length === 0 ? (
              <EmptyPanel>{loading ? "Checking stock levels..." : "Every product is above its minimum"}</EmptyPanel>
            ) : (
              <LowStockLedger items={lowStock.items} />
            )}
          </div>
        </FadeItem>

        <FadeItem as="section" className="panel" aria-labelledby="dashboard-activity">
          <div className="panel__head">
            <h2 className="panel__title" id="dashboard-activity">Recent activity</h2>
            <Link className="panel__link" to="/activity">Full log</Link>
          </div>
          <div className="panel__body">
            <div className="activity-controls">
              <div className="activity-range" role="group" aria-label="Activity date range">
                {[7, 30].map(range => (
                  <button
                    type="button"
                    className={`activity-range__button${activityDays === range ? " is-active" : ""}`}
                    aria-pressed={activityDays === range}
                    key={range}
                    onClick={() => {
                      setActivityDays(range);
                      setSelectedDay(null);
                    }}
                  >
                    {range} days
                  </button>
                ))}
              </div>
              <span className="panel__count" role="status">
                {selectedActivityDay
                  ? `${selectedActivityDay.total} movement${selectedActivityDay.total === 1 ? "" : "s"} · ${selectedActivityDay.label}`
                  : `${stats?.recent_activity === undefined || stats?.recent_activity === null ? PLACEHOLDER : formatQuantity(stats.recent_activity)} movements in ${activityDays} days`}
              </span>
            </div>
            <ActivityBars
              days={activityChartDays}
              range={activityDays}
              selectedDay={selectedDay}
              onSelect={setSelectedDay}
            />
            {selectedDay && (
              <button type="button" className="activity-clear" onClick={() => setSelectedDay(null)}>
                Clear day filter
              </button>
            )}
            {activityPreview.length === 0 ? (
              <EmptyPanel>
                {loading
                  ? "Loading movements..."
                  : selectedDay
                    ? "No movement details for this day"
                    : "No recent activity"}
              </EmptyPanel>
            ) : (
              <ActivityTimeline items={activityPreview} />
            )}
            {activityItems.length > activityPreview.length && (
              <div className="activity-more">
                Showing {activityPreview.length} of {activityItems.length} movements
                {selectedDay && ` on ${selectedActivityDay?.label}`}. <Link to="/activity">Open full log</Link>
              </div>
            )}
          </div>
        </FadeItem>
      </Stagger>
    </section>
  );
}
