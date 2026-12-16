import { useEffect, useId, useRef, useState } from "react";
import { compactNumber, finiteValues, linePath, longDate, niceTicks, shortDate } from "./chartMath";

const MARGIN = { top: 16, right: 16, bottom: 30, left: 52 };

/**
 * Responsive multi-series line chart drawn in SVG.
 *
 * series: [{ key, label, values, tone, dashed, hidden }]
 *   tone is one of actual, challenger, baseline, muted, or forecast and maps
 *   to theme-aware colours in index.css.
 * divider: optional { index, label } marking, for example, where history
 *   ends and the forecast begins. Points from that index on are shaded.
 *
 * The plot is keyboard reachable: focus it and use the arrow keys, Home, and
 * End to move the readout between days.
 */
export default function LineChart({
  labels,
  series,
  height = 260,
  ariaLabel,
  formatValue = compactNumber,
  formatLabel = shortDate,
  formatTooltipLabel = longDate,
  divider = null,
  yMin = null,
  legend = true,
}) {
  const containerRef = useRef(null);
  const [width, setWidth] = useState(640);
  const [hidden, setHidden] = useState(() => new Set(series.filter(item => item.hidden).map(item => item.key)));
  const [hover, setHover] = useState(null);
  const descriptionId = useId();

  useEffect(() => {
    const element = containerRef.current;
    if (!element || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(entries => {
      const next = Math.round(entries[0]?.contentRect?.width || 0);
      if (next > 0) setWidth(next);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const count = labels.length;
  const visible = series.filter(item => !hidden.has(item.key));
  const innerWidth = Math.max(40, width - MARGIN.left - MARGIN.right);
  const innerHeight = Math.max(40, height - MARGIN.top - MARGIN.bottom);
  const values = finiteValues(visible.map(item => item.values));
  const low = yMin ?? (values.length && Math.min(...values) < 0 ? Math.min(...values) : 0);
  const ticks = niceTicks(low, values.length ? Math.max(...values) : 1, 4);
  const domainLow = ticks[0];
  const domainHigh = ticks[ticks.length - 1];
  const x = index => MARGIN.left + (count <= 1 ? innerWidth / 2 : (index / (count - 1)) * innerWidth);
  const y = value => MARGIN.top + innerHeight - ((value - domainLow) / (domainHigh - domainLow || 1)) * innerHeight;
  const labelSlots = Math.max(2, Math.floor(innerWidth / 84));
  const labelEvery = Math.max(1, Math.ceil(count / labelSlots));
  // Label the final day too, unless it would crowd the previous label.
  const lastLabelled = Math.floor((count - 1) / labelEvery) * labelEvery;
  const showLastLabel = count - 1 - lastLabelled >= Math.ceil(labelEvery / 2);
  const activeIndex = hover === null ? null : Math.min(Math.max(hover, 0), count - 1);

  const pointerIndex = event => {
    const rect = event.currentTarget.getBoundingClientRect();
    const scale = rect.width ? width / rect.width : 1;
    const offset = (event.clientX - rect.left) * scale - MARGIN.left;
    if (count <= 1) return 0;
    return Math.min(count - 1, Math.max(0, Math.round((offset / innerWidth) * (count - 1))));
  };

  const onKeyDown = event => {
    if (!count) return;
    const current = activeIndex ?? (event.key === "ArrowLeft" ? count : -1);
    const moves = { ArrowRight: current + 1, ArrowLeft: current - 1, Home: 0, End: count - 1 };
    if (event.key in moves) {
      event.preventDefault();
      setHover(Math.min(count - 1, Math.max(0, moves[event.key])));
    } else if (event.key === "Escape") {
      setHover(null);
    }
  };

  const toggle = key => {
    setHidden(current => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else if (series.length - next.size > 1) next.add(key);
      return next;
    });
  };

  const tooltipLeft = activeIndex === null ? 0 : x(activeIndex);
  const tooltipOnLeft = tooltipLeft > width * 0.6;

  return (
    <div className="chart" ref={containerRef}>
      {legend && series.length > 1 && (
        <ul className="chart-legend" aria-label="Series">
          {series.map(item => (
            <li key={item.key}>
              <button
                type="button"
                className={`chart-legend__item chart-tone--${item.tone || "muted"}`}
                aria-pressed={!hidden.has(item.key)}
                onClick={() => toggle(item.key)}
              >
                <span className={`chart-legend__swatch${item.dashed ? " is-dashed" : ""}`} aria-hidden="true" />
                {item.label}
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="chart-plot">
        <svg
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={ariaLabel}
          aria-describedby={descriptionId}
          tabIndex={0}
          onPointerMove={event => setHover(pointerIndex(event))}
          onPointerLeave={() => setHover(null)}
          onKeyDown={onKeyDown}
          onBlur={() => setHover(null)}
        >
          <desc id={descriptionId}>
            {visible.map(item => item.label).join(", ")} over {count} days. Use the arrow keys to read values.
          </desc>
          {divider && divider.index >= 0 && divider.index < count && (
            <g className="chart-divider">
              <rect
                x={x(divider.index)}
                y={MARGIN.top}
                width={Math.max(0, MARGIN.left + innerWidth - x(divider.index))}
                height={innerHeight}
              />
              <line x1={x(divider.index)} x2={x(divider.index)} y1={MARGIN.top} y2={MARGIN.top + innerHeight} />
              {divider.label && (
                <text x={x(divider.index) + 6} y={MARGIN.top + 11}>{divider.label}</text>
              )}
            </g>
          )}
          <g className="chart-grid">
            {ticks.map(tick => (
              <g key={tick}>
                <line x1={MARGIN.left} x2={MARGIN.left + innerWidth} y1={y(tick)} y2={y(tick)} />
                <text x={MARGIN.left - 8} y={y(tick)} dy="0.32em" textAnchor="end">{formatValue(tick)}</text>
              </g>
            ))}
          </g>
          <g className="chart-axis">
            {labels.map((label, index) => (
              index % labelEvery === 0 || (index === count - 1 && showLastLabel)
                ? <text key={label} x={x(index)} y={height - 8} textAnchor="middle">{formatLabel(label)}</text>
                : null
            ))}
          </g>
          {visible.map(item => (
            <path
              key={item.key}
              className={`chart-line chart-tone--${item.tone || "muted"}`}
              d={linePath(item.values, x, y)}
              strokeDasharray={item.dashed ? "5 4" : undefined}
            />
          ))}
          {activeIndex !== null && (
            <g className="chart-cursor">
              <line x1={x(activeIndex)} x2={x(activeIndex)} y1={MARGIN.top} y2={MARGIN.top + innerHeight} />
              {visible.map(item => {
                const value = item.values[activeIndex];
                if (value === null || value === undefined || !Number.isFinite(Number(value))) return null;
                return (
                  <circle
                    key={item.key}
                    className={`chart-dot chart-tone--${item.tone || "muted"}`}
                    cx={x(activeIndex)}
                    cy={y(Number(value))}
                    r={3.5}
                  />
                );
              })}
            </g>
          )}
        </svg>
        {activeIndex !== null && (
          <div
            className="chart-tooltip"
            role="status"
            style={{
              left: tooltipOnLeft ? undefined : tooltipLeft + 12,
              right: tooltipOnLeft ? width - tooltipLeft + 12 : undefined,
            }}
          >
            <div className="chart-tooltip__title">{formatTooltipLabel(labels[activeIndex])}</div>
            {visible.map(item => (
              <div className="chart-tooltip__row" key={item.key}>
                <span className={`chart-legend__swatch chart-tone--${item.tone || "muted"}${item.dashed ? " is-dashed" : ""}`} aria-hidden="true" />
                <span className="chart-tooltip__label">{item.label}</span>
                <span className="chart-tooltip__value">{formatValue(item.values[activeIndex])}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
