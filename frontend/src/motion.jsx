import { useEffect } from "react";
import { animate, motion as Motion, useMotionValue, useReducedMotion, useTransform } from "motion/react";
import { formatQuantity } from "./format";
import { ease, fadeUp, stagger } from "./motionTokens";

const TAGS = {
  div: Motion.div,
  dl: Motion.dl,
  li: Motion.li,
  ol: Motion.ol,
  section: Motion.section,
  ul: Motion.ul,
};

export function PageMotion({ children }) {
  return (
    <Motion.div
      className="route-view"
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -6 }}
      transition={{ duration: 0.22, ease }}
    >
      {children}
    </Motion.div>
  );
}

export function Stagger({ as = "div", className, children, ...props }) {
  const Tag = TAGS[as] || Motion.div;
  return (
    <Tag
      className={className}
      initial="hidden"
      animate="show"
      variants={stagger}
      {...props}
    >
      {children}
    </Tag>
  );
}

export function FadeItem({ as = "div", className, children, ...props }) {
  const Tag = TAGS[as] || Motion.div;
  return (
    <Tag className={className} variants={fadeUp} transition={{ duration: 0.28, ease }} {...props}>
      {children}
    </Tag>
  );
}

/**
 * Counts a figure up on first paint and when the value changes.
 * Screen readers still get the formatted final value from the surrounding label.
 */
export function AnimatedNumber({ value, format = formatQuantity }) {
  const reduceMotion = useReducedMotion();
  const numeric = Number(value);
  const valid = value !== undefined && value !== null && value !== "" && Number.isFinite(numeric);
  const motionValue = useMotionValue(valid && !reduceMotion ? 0 : numeric || 0);
  const formatted = useTransform(motionValue, (latest) => format(latest));

  useEffect(() => {
    if (!valid) return undefined;
    if (reduceMotion) {
      motionValue.set(numeric);
      return undefined;
    }
    const controls = animate(motionValue, numeric, { duration: 0.62, ease });
    return () => controls.stop();
  }, [valid, numeric, reduceMotion, motionValue]);

  if (!valid) return format(value);
  return <Motion.span>{formatted}</Motion.span>;
}

export function GrowBar({ axis = "y", delay = 0, style, className }) {
  const reduceMotion = useReducedMotion();
  const from = axis === "x" ? { scaleX: 0 } : { scaleY: 0 };
  const to = axis === "x" ? { scaleX: 1 } : { scaleY: 1 };

  return (
    <Motion.span
      className={className}
      initial={reduceMotion ? false : from}
      animate={to}
      transition={{ duration: 0.42, delay, ease }}
      style={{
        transformOrigin: axis === "x" ? "left center" : "center bottom",
        ...style,
      }}
    />
  );
}
