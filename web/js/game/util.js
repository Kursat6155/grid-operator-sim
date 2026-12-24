// Shared helpers for game levels. No DOM and no file access.

export function clamp(value, low, high) {
  return Math.min(Math.max(value, low), high);
}

export function roundTo(value, digits = 0) {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

export function formatNumber(value, digits = 1) {
  if (!Number.isFinite(value)) return "—";
  return Number(value).toFixed(digits);
}

export function cloneObject(value) {
  return { ...value };
}

export function sumValues(object) {
  let total = 0.0;
  for (const value of Object.values(object)) total += Number(value);
  return total;
}
