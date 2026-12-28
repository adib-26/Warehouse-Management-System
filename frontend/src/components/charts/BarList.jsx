import { compactNumber } from "./chartMath";
import { GrowBar } from "../../motion";

/**
 * Horizontal bars as a labelled list. Each row keeps its value as text, so the
 * bar is decoration and the list still reads correctly without it.
 *
 * items: [{ key, label, value, detail, tone }]
 */
export default function BarList({ items, formatValue = compactNumber, max = null, ariaLabel }) {
  const largest = max ?? Math.max(0, ...items.map(item => Number(item.value) || 0));
  return (
    <ol className="bar-list" aria-label={ariaLabel}>
      {items.map((item, index) => {
        const value = Number(item.value) || 0;
        const width = largest > 0 ? Math.max(1.5, (value / largest) * 100) : 0;
        return (
          <li className={`bar-list__row chart-tone--${item.tone || "muted"}`} key={item.key ?? item.label}>
            <span className="bar-list__label">
              {item.label}
              {item.detail && <span className="bar-list__detail">{item.detail}</span>}
            </span>
            <span className="bar-list__track" aria-hidden="true">
              <GrowBar axis="x" className="bar-list__fill" delay={index * 0.03} style={{ width: `${width}%` }} />
            </span>
            <span className="bar-list__value">{formatValue(item.value)}</span>
          </li>
        );
      })}
    </ol>
  );
}
