import { compactNumber } from "./chartMath";

/**
 * Vertical columns with the value printed above each one.
 *
 * items: [{ key, label, value, title, emphasis }]
 */
export default function ColumnChart({ items, formatValue = compactNumber, ariaLabel, height = 168 }) {
  const largest = Math.max(0, ...items.map(item => Number(item.value) || 0));
  return (
    <ol className="column-chart" aria-label={ariaLabel} style={{ "--column-chart-height": `${height}px` }}>
      {items.map(item => {
        const value = Number(item.value) || 0;
        const share = largest > 0 ? (value / largest) * 100 : 0;
        return (
          <li
            className={`column-chart__item${item.emphasis ? " is-emphasis" : ""}`}
            key={item.key ?? item.label}
            title={item.title}
          >
            <span className="column-chart__value">{formatValue(value)}</span>
            <span className="column-chart__bar" aria-hidden="true">
              <span style={{ height: `${value > 0 ? Math.max(3, share) : 0}%` }} />
            </span>
            <span className="column-chart__label">{item.label}</span>
          </li>
        );
      })}
    </ol>
  );
}
