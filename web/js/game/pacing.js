// Real-time clock pacing shared by the browser loop and the human-limit tests.
// Rates are simulated seconds (or hours for level 5) per real second.

export const BASE_CLOCK_RATES = Object.freeze({
  balance: 2.0,
  bigloss: 2.0,
  aug9: 2.0,
  network: 20.0,
  storm: 4.0,
  apr28: 1.0,
  sandbox: 2.0,
});

export const NETWORK_FAST_RATE = 20.0;
export const NETWORK_CAREFUL_RATE = 4.0;
export const NETWORK_URGENT_TIMER_S = 120.0;

export function networkClockRate(view) {
  const events = view?.events || [];
  const secondFailureHappened = events.some((event) => event.kind === "line_failure");
  const urgentTimer = (view?.overloads || []).some(
    (overload) => Number(overload.remaining_s) <= NETWORK_URGENT_TIMER_S,
  );
  if (!secondFailureHappened || urgentTimer) return NETWORK_CAREFUL_RATE;
  return NETWORK_FAST_RATE;
}

export function baseClockRate(levelId, view) {
  if (levelId === "network") return networkClockRate(view);
  return BASE_CLOCK_RATES[levelId] ?? 2.0;
}

export function clockRate(levelId, view, speed = 1.0) {
  return baseClockRate(levelId, view) * Number(speed);
}

export function formatClockRate(rate) {
  const value = Number(rate);
  if (!Number.isFinite(value)) return "—";
  return String(Number(value.toFixed(2)));
}

export function clockLabel(levelId, view, speed = 1.0) {
  const rate = formatClockRate(clockRate(levelId, view, speed));
  // Level 5 counts hours, the other levels seconds.
  if (levelId === "storm") return `Clock: ${rate} h per second`;
  return `Clock: ${rate}x real time`;
}

export function advanceClock(accumulator, realDtSeconds, rate) {
  return accumulator + Math.max(0, realDtSeconds) * Number(rate);
}

export function takeClockSteps(accumulator, fixedDt, maxSteps = 4000) {
  if (!(fixedDt > 0)) return { steps: 0, accumulator };
  const steps = Math.min(maxSteps, Math.floor((accumulator + 1e-9) / fixedDt));
  return { steps, accumulator: accumulator - steps * fixedDt };
}
