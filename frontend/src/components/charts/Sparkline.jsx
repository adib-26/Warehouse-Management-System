import { motion as Motion, useReducedMotion } from "motion/react";
import { linePath } from "./chartMath";
import { ease } from "../../motionTokens";

/** A small trend line with no axes. The caller supplies a text equivalent. */
export default function Sparkline({ values, width = 96, height = 26, tone = "challenger" }) {
  const reduceMotion = useReducedMotion();
  const numbers = values.map(value => Number(value) || 0);
  const high = Math.max(...numbers, 0);
  const low = Math.min(...numbers, 0);
  const span = high - low || 1;
  const x = index => (numbers.length <= 1 ? width / 2 : 1 + (index / (numbers.length - 1)) * (width - 2));
  const y = value => height - 2 - ((value - low) / span) * (height - 4);
  return (
    <svg className="sparkline" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true" focusable="false">
      <Motion.path
        className={`chart-line chart-tone--${tone}`}
        d={linePath(numbers, x, y)}
        initial={reduceMotion ? false : { pathLength: 0, opacity: 0.4 }}
        animate={{ pathLength: 1, opacity: 1 }}
        transition={{ duration: 0.55, ease }}
      />
    </svg>
  );
}
