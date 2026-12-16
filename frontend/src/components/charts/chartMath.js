/** Round a positive step to 1, 2, 2.5, or 5 times a power of ten. */
function niceStep(rawStep) {
  if (!Number.isFinite(rawStep) || rawStep <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(rawStep));
  const fraction = rawStep / power;
  const nice = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 2.5 ? 2.5 : fraction <= 5 ? 5 : 10;
  return nice * power;
}

/** Evenly spaced, human-friendly axis ticks that cover [min, max]. */
export function niceTicks(min, max, count = 4) {
  let low = Number.isFinite(min) ? min : 0;
  let high = Number.isFinite(max) ? max : 1;
  if (high === low) {
    high = low === 0 ? 1 : low + Math.abs(low) * 0.5;
  }
  if (high < low) [low, high] = [high, low];
  const step = niceStep((high - low) / Math.max(1, count));
  const start = Math.floor(low / step) * step;
  const end = Math.ceil(high / step) * step;
  const ticks = [];
  for (let value = start; value <= end + step / 2; value += step) {
    ticks.push(Number(value.toFixed(10)));
  }
  return ticks;
}

/** Finite values from several arrays, skipping null and undefined. */
export function finiteValues(arrays) {
  const values = [];
  arrays.forEach(array => {
    (array || []).forEach(value => {
      if (value !== null && value !== undefined && Number.isFinite(Number(value))) values.push(Number(value));
    });
  });
  return values;
}

/**
 * SVG path for one series. A null breaks the line so a gap is not drawn as a
 * straight segment across missing days.
 */
export function linePath(values, x, y) {
  let path = "";
  let open = false;
  values.forEach((value, index) => {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) {
      open = false;
      return;
    }
    path += `${open ? "L" : "M"}${x(index).toFixed(1)},${y(Number(value)).toFixed(1)}`;
    open = true;
  });
  return path;
}

export function compactNumber(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  return new Intl.NumberFormat(undefined, {
    notation: Math.abs(Number(value)) >= 10_000 ? "compact" : "standard",
    maximumFractionDigits: Math.abs(Number(value)) >= 100 ? 0 : 1,
  }).format(Number(value));
}

/** Parse an ISO calendar date at local noon so the weekday never shifts. */
export function isoDate(value) {
  const [year, month, day] = String(value).slice(0, 10).split("-").map(Number);
  return new Date(year, month - 1, day, 12);
}

export function shortDate(value) {
  return isoDate(value).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function longDate(value) {
  return isoDate(value).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
}
