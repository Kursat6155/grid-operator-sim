// Two-bus overvoltage cascade model, ported from gridops.voltage.
// Pure functions, no DOM or file access. Same bisection, steps and timers.

export const BASE_POWER_GVA = 1.0;
export const BASE_KV = 400.0;
export const E_PU = 1.02;
export const X_PU = 0.04;
export const POWER_FACTOR = 0.98;
export const VOLTAGE_CONTROL_GAIN = 0.33;
export const B0 = 1.8;
export const B_RISE = 0.4;
export const RAMP_GW = 0.5;
export const RAMP_TIME_S = 80.0;
export const REACTOR_STEP_B = 0.15;
export const MANUAL_DELAY_S = 60.0;
export const AUTO_THRESHOLD_KV = 420.0;
export const AUTO_DWELL_S = 5.0;
export const TRIP_DWELL_S = 0.5;
export const DT_S = 0.1;
export const DURATION_S = 90.0;
export const REVIEW_THRESHOLD_KV = 440.0;

export const GROUPS_GW = Object.freeze([0.355, 0.727, 0.928, 0.6, 0.6, 0.6, 0.6, 0.6]);
export const TRIP_THRESHOLDS_KV = Object.freeze([
  419.3, 424.5, 426.0, 427.0, 428.0, 429.0, 430.0, 431.0,
]);

export function reactivePowerGvar(
  pGw,
  vKv,
  { control_share = 0.0, power_factor = POWER_FACTOR } = {},
) {
  const tanPhi = Math.tan(Math.acos(power_factor));
  let u = (vKv - BASE_KV) / 20.0;
  if (u < -1.0) u = -1.0;
  else if (u > 1.0) u = 1.0;
  return (
    -tanPhi * pGw * (1.0 - control_share) -
    VOLTAGE_CONTROL_GAIN * u * control_share * pGw
  );
}

export function twoBusVoltagePu(
  pPu,
  qPu,
  bPu,
  { e_pu = E_PU, x_pu = X_PU } = {},
) {
  const k = 1.0 - bPu * x_pu;
  if (k === 0.0) {
    throw new Error("two-bus voltage has no finite solution when 1 - b X = 0");
  }
  const a = 2.0 * k * qPu * x_pu + e_pu * e_pu;
  const discriminant = a * a - 4.0 * k * k * x_pu * x_pu * (pPu * pPu + qPu * qPu);
  if (discriminant < 0.0) {
    throw new Error(
      "no AC solution for the two-bus voltage equation " +
        `(P=${pPu}, Q=${qPu}, b=${bPu}, discriminant=${discriminant.toPrecision(6)})`,
    );
  }
  const vSquared = (a + Math.sqrt(discriminant)) / (2.0 * k * k);
  if (vSquared < 0.0) {
    throw new Error("two-bus voltage equation has a negative V^2");
  }
  return Math.sqrt(vSquared);
}

export function twoBusResidual(
  vPu,
  pPu,
  qPu,
  bPu,
  { e_pu = E_PU, x_pu = X_PU } = {},
) {
  const k = 1.0 - bPu * x_pu;
  const a = pPu * x_pu;
  const b = k * vPu * vPu - qPu * x_pu;
  const c = e_pu * vPu;
  return a * a + b * b - c * c;
}

export function solveVoltagePu(
  pGw,
  bPu,
  {
    control_share = 0.0,
    power_factor = POWER_FACTOR,
    e_pu = E_PU,
    x_pu = X_PU,
    lower_pu = 0.8,
    upper_pu = 1.4,
    iterations = 45,
  } = {},
) {
  const tanPhi = Math.tan(Math.acos(power_factor));
  const fixedQ = -tanPhi * pGw * (1.0 - control_share);
  const controlCoeff = VOLTAGE_CONTROL_GAIN * control_share * pGw;
  const pTerm = (pGw * x_pu) * (pGw * x_pu);
  const k = 1.0 - bPu * x_pu;

  const residual = (v) => {
    let u = (BASE_KV * v - BASE_KV) / 20.0;
    if (u < -1.0) u = -1.0;
    else if (u > 1.0) u = 1.0;
    const q = fixedQ - controlCoeff * u;
    const flow = k * v * v - q * x_pu;
    const e = e_pu * v;
    return pTerm + flow * flow - e * e;
  };

  const fLower = residual(lower_pu);
  const fUpper = residual(upper_pu);
  if (fLower > 0.0 || fUpper < 0.0) {
    throw new Error(
      "no high-voltage solution in bracket " +
        `[${lower_pu}, ${upper_pu}] for P=${pGw} GW and b=${bPu}`,
    );
  }
  let low = lower_pu;
  let high = upper_pu;
  for (let i = 0; i < iterations; i += 1) {
    const mid = 0.5 * (low + high);
    if (residual(mid) < 0.0) low = mid;
    else high = mid;
  }
  return 0.5 * (low + high);
}

export const reactive_power_gvar = reactivePowerGvar;
export const two_bus_voltage_pu = twoBusVoltagePu;
export const two_bus_residual = twoBusResidual;
export const solve_voltage_pu = solveVoltagePu;

export function normalizeVoltageConfig(config = {}) {
  const manual = config.manual_command_times_s ?? [];
  const thresholds = config.thresholds_kv ?? TRIP_THRESHOLDS_KV;
  const groups = config.groups_gw ?? GROUPS_GW;
  if (thresholds.length !== groups.length) {
    throw new Error("thresholds_kv and groups_gw must have the same length");
  }
  const dt = Number(config.dt_s ?? DT_S);
  const duration = Number(config.duration_s ?? DURATION_S);
  if (!(dt > 0.0) || duration < 0.0) {
    throw new Error("dt_s must be positive and duration_s non-negative");
  }
  return {
    e_pu: Number(config.e_pu ?? E_PU),
    x_pu: Number(config.x_pu ?? X_PU),
    power_factor: Number(config.power_factor ?? POWER_FACTOR),
    control_share: Number(config.control_share ?? 0.0),
    protection_review: Boolean(config.protection_review ?? false),
    auto_reactors: Math.max(0, Math.round(Number(config.auto_reactors ?? 0))),
    manual_command_times_s: Array.from(manual, (value) => Number(value)),
    b0: Number(config.b0 ?? B0),
    b_rise: Number(config.b_rise ?? B_RISE),
    ramp_gw: Number(config.ramp_gw ?? RAMP_GW),
    ramp_time_s: Number(config.ramp_time_s ?? RAMP_TIME_S),
    reactor_step_b: Number(config.reactor_step_b ?? REACTOR_STEP_B),
    manual_delay_s: Number(config.manual_delay_s ?? MANUAL_DELAY_S),
    thresholds_kv: Array.from(thresholds, (value) => Number(value)),
    groups_gw: Array.from(groups, (value) => Number(value)),
    dt_s: dt,
    duration_s: duration,
    trip_dwell_s: Number(config.trip_dwell_s ?? TRIP_DWELL_S),
    auto_threshold_kv: Number(config.auto_threshold_kv ?? AUTO_THRESHOLD_KV),
    auto_dwell_s: Number(config.auto_dwell_s ?? AUTO_DWELL_S),
  };
}

export function simulateVoltage(config = {}) {
  const cfg = normalizeVoltageConfig(config);
  const nSteps = Math.round(cfg.duration_s / cfg.dt_s) + 1;
  const tripSteps = Math.max(1, Math.round(cfg.trip_dwell_s / cfg.dt_s));
  const autoSteps = Math.max(1, Math.round(cfg.auto_dwell_s / cfg.dt_s));
  const thresholds = cfg.protection_review
    ? cfg.groups_gw.map(() => REVIEW_THRESHOLD_KV)
    : cfg.thresholds_kv;
  const nGroups = cfg.groups_gw.length;
  const alive = new Array(nGroups).fill(true);
  const groupTimers = new Array(nGroups).fill(0);
  const tripTimes = new Array(nGroups).fill(null);
  const pending = cfg.manual_command_times_s
    .map((q) => q + cfg.manual_delay_s)
    .sort((a, b) => a - b);
  let pendingIndex = 0;
  let reactors = 0;
  let autoLeft = cfg.auto_reactors;
  let autoTimer = 0;
  const times = [];
  const voltages = [];
  const generation = [];
  const connectedGroups = [];
  let lostGw = 0.0;
  let maxKv = -Infinity;
  let initialKv = 0.0;

  for (let step = 0; step < nSteps; step += 1) {
    const t = Math.round(step * cfg.dt_s * 1e10) / 1e10;
    while (pendingIndex < pending.length && pending[pendingIndex] <= t + 1e-9) {
      reactors += 1;
      pendingIndex += 1;
    }
    const f = Math.min(t / cfg.ramp_time_s, 1.0);
    let connectedGw = 0.0;
    for (let idx = 0; idx < nGroups; idx += 1) {
      if (alive[idx]) connectedGw += cfg.groups_gw[idx];
    }
    const pGw = connectedGw + cfg.ramp_gw * (1.0 - f);
    const bPu = cfg.b0 + cfg.b_rise * f - cfg.reactor_step_b * reactors;
    const vPu = solveVoltagePu(pGw, bPu, {
      control_share: cfg.control_share,
      power_factor: cfg.power_factor,
      e_pu: cfg.e_pu,
      x_pu: cfg.x_pu,
    });
    const vKv = BASE_KV * vPu;
    times.push(t);
    voltages.push(vKv);
    generation.push(pGw * 1000.0);
    connectedGroups.push(connectedGw * 1000.0);
    if (step === 0) initialKv = vKv;
    if (vKv > maxKv) maxKv = vKv;

    if (autoLeft > 0) {
      if (vKv >= cfg.auto_threshold_kv) {
        autoTimer += 1;
        if (autoTimer >= autoSteps) {
          reactors += 1;
          autoLeft -= 1;
          autoTimer = 0;
        }
      } else {
        autoTimer = 0;
      }
    }

    for (let idx = 0; idx < nGroups; idx += 1) {
      if (!alive[idx]) continue;
      if (vKv >= thresholds[idx]) {
        groupTimers[idx] += 1;
        if (groupTimers[idx] >= tripSteps) {
          alive[idx] = false;
          groupTimers[idx] = 0;
          lostGw += cfg.groups_gw[idx];
          tripTimes[idx] = t;
        }
      } else {
        groupTimers[idx] = 0;
      }
    }
  }

  let firstTrip = null;
  for (const tripTime of tripTimes) {
    if (tripTime !== null) {
      firstTrip = tripTime;
      break;
    }
  }
  const trips = [];
  for (let idx = 0; idx < nGroups; idx += 1) {
    if (tripTimes[idx] !== null) {
      trips.push({
        group_index: idx,
        time_s: tripTimes[idx],
        mw: cfg.groups_gw[idx] * 1000.0,
      });
    }
  }
  trips.sort((a, b) => a.time_s - b.time_s || a.group_index - b.group_index);
  return {
    times_s: times,
    voltages_kv: voltages,
    generation_mw: generation,
    connected_groups_mw: connectedGroups,
    trip_times_s: tripTimes,
    trips,
    lost_gw: lostGw,
    lost_mw: 1000.0 * lostGw,
    max_kv: maxKv,
    initial_kv: initialKv,
    reactors_connected: reactors,
    first_trip_s: firstTrip,
  };
}

export const simulate_voltage = simulateVoltage;
