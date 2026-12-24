// Overload time-to-trip rule, shared by the cascade model and the network level.

export const DEFAULT_CASCADE_CONFIG = Object.freeze({
  above_continuous_s: 900.0,
  above_long_time_s: 60.0,
  above_short_time_s: 1.0,
  balance_tol_mw: 1e-6,
  max_cascade_steps: 200,
});

export function overloadDurationS(absFlowMw, params) {
  const {
    rate_a,
    rate_b,
    rate_c,
    config = DEFAULT_CASCADE_CONFIG,
  } = params;
  if (absFlowMw > rate_c && rate_c > 0.0) return config.above_short_time_s;
  if (absFlowMw > rate_b && rate_b > 0.0) return config.above_long_time_s;
  if (absFlowMw > rate_a && rate_a > 0.0) return config.above_continuous_s;
  return null;
}

export function overloadTier(absFlowMw, params) {
  const {
    rate_a,
    rate_b,
    rate_c,
    config = DEFAULT_CASCADE_CONFIG,
  } = params;
  if (absFlowMw > rate_c && rate_c > 0.0) {
    return { tier: "short", limit_s: config.above_short_time_s, label: "short-time emergency" };
  }
  if (absFlowMw > rate_b && rate_b > 0.0) {
    return { tier: "long", limit_s: config.above_long_time_s, label: "long-time emergency" };
  }
  if (absFlowMw > rate_a && rate_a > 0.0) {
    return { tier: "continuous", limit_s: config.above_continuous_s, label: "continuous rating" };
  }
  return null;
}
