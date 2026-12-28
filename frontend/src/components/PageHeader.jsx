import { motion as Motion } from "motion/react";
import { ease } from "../motionTokens";

/**
 * Shared page header: a small mono eyebrow naming the section the page belongs
 * to, the title, a one-line subtitle, and optional actions on the right.
 */
export default function PageHeader({ eyebrow, title, subtitle, actions }) {
  return (
    <Motion.div
      className="page-header"
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.24, ease }}
    >
      <div className="page-header__text">
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h1 className="page-title">{title}</h1>
        {subtitle && <p className="page-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="page-header__actions">{actions}</div>}
    </Motion.div>
  );
}
