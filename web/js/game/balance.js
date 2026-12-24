// Level 1: follow seeded demand changes with one ramp-limited controllable plant.

import { simulateFrequency, minFrequency, sliceTrace } from "../physics/frequency.js";
import { makeRng } from "../physics/random.js";
import { clamp } from "./util.js";

export const BALANCE_DURATION_S = 120.0;
export const BALANCE_DT_S = 0.05;
export const BALANCE_BASE_DEMAND_MW = 25000.0;
export const BALANCE_INERTIA_GVA_S = 210.0;
export const BALANCE_DROOP_MW = 500.0;
export const BALANCE_STEP_MW = 100.0;
export const BALANCE_RAMP_MW_PER_S = 100.0;
export const BALANCE_BAND_LOW_HZ = 49.8;
export const BALANCE_BAND_HIGH_HZ = 50.2;
export const BALANCE_WIN_FRACTION = 0.90;
export const BALANCE_FORECAST_HORIZON_S = 30.0;

export function balanceDemandSchedule(seed = 1) {
  const rng = makeRng(seed, 101, 7);
  const events = [];
  let t = 8 + rng.next() * 4;
  let previousSign = rng.next() < 0.5 ? 1 : -1;
  while (t < BALANCE_DURATION_S - 8) {
    const magnitude = 300 + Math.round(rng.range(0, 1) * 6) * 50; // 300..600 MW
    // Mostly alternating direction, with occasional same-direction runs.
    const sign = rng.next() < 0.75 ? -previousSign : previousSign;
    previousSign = sign;
    events.push({
      time_s: Math.round(t * 5) / 5,
      delta_mw: sign * magnitude,
    });
    t += 9 + rng.next() * 4;
  }
  return events;
}

export function normalizeBalanceAction(action) {
  const mw = Number(action.mw);
  if (!Number.isFinite(mw) || mw === 0) throw new Error("plant change must be non-zero");
  return { t: Number(action.t ?? 0), type: "delta", mw };
}

function buildPlantProfile(actions, duration, ramp) {
  const groups = [];
  const sorted = actions
    .map((action) => ({ t: Math.max(0, Number(action.t ?? 0)), mw: Number(action.mw) }))
    .sort((a, b) => a.t - b.t);
  for (const action of sorted) {
    const last = groups[groups.length - 1];
    if (last && Math.abs(last.t - action.t) < 1e-9) last.mw += action.mw;
    else groups.push({ ...action });
  }
  const segments = [];
  let target = 0.0;
  let actual = 0.0;
  let t = 0.0;
  const advance = (nextT) => {
    if (nextT <= t + 1e-12) return;
    const span = nextT - t;
    const gap = target - actual;
    if (Math.abs(gap) <= 1e-12) {
      segments.push({ t0: t, t1: nextT, v0: actual, v1: actual });
    } else if (Math.abs(gap) <= ramp * span + 1e-12) {
      const hitT = t + Math.abs(gap) / ramp;
      if (hitT > t + 1e-12) {
        segments.push({ t0: t, t1: hitT, v0: actual, v1: target });
      }
      if (nextT > hitT + 1e-12) {
        segments.push({ t0: hitT, t1: nextT, v0: target, v1: target });
      }
      actual = target;
    } else {
      const endValue = actual + Math.sign(gap) * ramp * span;
      segments.push({ t0: t, t1: nextT, v0: actual, v1: endValue });
      actual = endValue;
    }
    t = nextT;
  };
  for (const group of groups) {
    if (group.t > duration) break;
    if (group.t > t) advance(group.t);
    target += group.mw;
  }
  if (duration > t) advance(duration);
  if (segments.length === 0) segments.push({ t0: 0, t1: duration, v0: 0, v1: 0 });
  const actualAt = (time) => {
    if (time <= 0) return segments[0].v0;
    if (time >= duration) return segments[segments.length - 1].v1;
    let lo = 0;
    let hi = segments.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (segments[mid].t1 < time) lo = mid + 1;
      else hi = mid;
    }
    const seg = segments[lo];
    if (seg.t1 <= seg.t0 + 1e-12) return seg.v1;
    const frac = clamp((time - seg.t0) / (seg.t1 - seg.t0), 0, 1);
    return seg.v0 + frac * (seg.v1 - seg.v0);
  };
  const targetAt = (time) => {
    let value = 0.0;
    for (const group of groups) {
      if (group.t <= time + 1e-9) value += group.mw;
    }
    return value;
  };
  return { actualAt, targetAt };
}

export class BalanceSession {
  constructor(seed = 1, data = null) {
    this.levelId = "balance";
    this.seed = Number(seed);
    this.data = data;
    this.fixedDt = BALANCE_DT_S;
    this.duration = BALANCE_DURATION_S;
    this.time = 0.0;
    this.stepIndex = 0;
    this.actions = [];
    this.demandEvents = balanceDemandSchedule(this.seed);
    this.inBandTime = 0.0;
    this.totalTime = 0.0;
    this.profile = null;
    this.trace = null;
    this.result = null;
    this.recomputeTrace();
  }

  recomputeTrace() {
    const losses = [];
    for (const event of this.demandEvents) {
      losses.push({ time_s: event.time_s, loss_mw: event.delta_mw });
    }
    this.profile = buildPlantProfile(
      this.actions,
      BALANCE_DURATION_S,
      BALANCE_RAMP_MW_PER_S,
    );
    this.trace = simulateFrequency(BALANCE_DURATION_S, {
      inertia_gva_s: BALANCE_INERTIA_GVA_S,
      demand_mw: BALANCE_BASE_DEMAND_MW,
      losses,
      response: {
        dynamic_mw: BALANCE_DROOP_MW,
        enhanced_mw: 0.0,
        tau_dynamic_s: 2.0,
        tau_enhanced_s: 0.5,
        static_blocks: [],
        full_deviation_hz: 0.5,
        delivery_scale: 1.0,
      },
      lfdd_mw: 0.0,
      dt_s: BALANCE_DT_S,
      f_initial_hz: 50.0,
      extra_injection_fn: (t) => this.profile.actualAt(t),
    });
  }

  applyAction(action) {
    if (this.result) throw new Error("the shift is over");
    const t = action.t === undefined ? this.time : Number(action.t);
    if (action.type === "delta") {
      const mw = Number(action.mw);
      if (!Number.isFinite(mw) || mw === 0) throw new Error("plant change must be non-zero");
      const record = { t: Math.max(0, t), type: "delta", mw };
      this.actions.push(record);
      this.actions.sort((a, b) => a.t - b.t);
      this.recomputeTrace();
      return record;
    }
    throw new Error(`unknown balance action ${action.type}`);
  }

  frequencyAt(t) {
    const idx = Math.min(
      this.trace.frequency_hz.length - 1,
      Math.max(0, Math.round(t / BALANCE_DT_S)),
    );
    return this.trace.frequency_hz[idx];
  }

  currentFrequency() {
    return this.frequencyAt(this.time);
  }

  initialDemand() {
    return BALANCE_BASE_DEMAND_MW;
  }

  demandAt(t) {
    let value = this.initialDemand();
    for (const event of this.demandEvents) {
      if (event.time_s <= t + 1e-9) value += event.delta_mw;
    }
    return value;
  }

  buildForecast() {
    const horizon = Math.min(BALANCE_FORECAST_HORIZON_S, this.duration - this.time);
    const currentDemand = this.demandAt(this.time);
    const points = [];
    for (let lead = 0; lead <= horizon + 1e-9; lead += 2.0) {
      const width = 120 + 12 * lead;
      points.push({
        time_s: Math.round((this.time + lead) * 100) / 100,
        lead_s: lead,
        nominal_mw: currentDemand,
        low_mw: currentDemand - width,
        high_mw: currentDemand + width,
      });
    }
    return {
      horizon_s: horizon,
      nominal_mw: currentDemand,
      uncertainty_mw: 120 + 12 * horizon,
      points,
    };
  }

  step() {
    if (this.result) return;
    if (this.time >= this.duration - 1e-9) {
      this.finalize();
      return;
    }
    this.time = Math.round((this.time + BALANCE_DT_S) * 1e6) / 1e6;
    this.stepIndex += 1;
    const f = this.currentFrequency();
    const inBand = f >= BALANCE_BAND_LOW_HZ && f <= BALANCE_BAND_HIGH_HZ;
    this.totalTime += BALANCE_DT_S;
    if (inBand) this.inBandTime += BALANCE_DT_S;
    if (this.time >= this.duration - 1e-9) this.finalize();
  }

  finalize() {
    if (this.result) return;
    const fraction = this.totalTime > 0 ? this.inBandTime / this.totalTime : 0.0;
    const minInfo = minFrequency(this.trace);
    let maxF = -Infinity;
    for (const value of this.trace.frequency_hz) if (value > maxF) maxF = value;
    const won = fraction >= BALANCE_WIN_FRACTION - 1e-12;
    this.result = {
      levelId: "balance",
      won,
      score: Math.round(100 * fraction),
      in_band_fraction: fraction,
      in_band_seconds: this.inBandTime,
      duration_s: this.duration,
      final_frequency_hz: this.currentFrequency(),
      min_frequency_hz: minInfo.minimum_hz,
      max_frequency_hz: maxF,
      action_count: this.actions.length,
    };
  }

  isDone() {
    return this.result !== null;
  }

  getView() {
    const observedTrace = sliceTrace(this.trace, this.time);
    const minInfo = minFrequency(observedTrace);
    let maxF = -Infinity;
    for (const value of observedTrace.frequency_hz) if (value > maxF) maxF = value;
    return {
      levelId: "balance",
      seed: this.seed,
      time: this.time,
      duration: this.duration,
      frequency: this.currentFrequency(),
      trace: observedTrace,
      min_frequency: minInfo.minimum_hz,
      max_frequency: maxF,
      demand_mw: this.demandAt(this.time),
      plant_output_mw: this.profile.actualAt(this.time),
      plant_target_mw: this.profile.targetAt(this.time),
      generation_offset_mw: this.profile.actualAt(this.time),
      plant_ramp_mw_per_s: BALANCE_RAMP_MW_PER_S,
      ramp_gap_mw: this.profile.targetAt(this.time) - this.profile.actualAt(this.time),
      demand_events: this.demandEvents
        .filter((event) => event.time_s <= this.time + 1e-9)
        .map((event) => ({ ...event })),
      forecast: this.buildForecast(),
      in_band_fraction: this.totalTime > 0 ? this.inBandTime / this.totalTime : 0.0,
      action_count: this.actions.length,
      result: this.result,
      actions: this.actions.slice(),
    };
  }
}

export function createBalanceSession(seed, data) {
  return new BalanceSession(seed, data);
}

export function balanceOnlineRule(view) {
  const desired = Number(view.demand_mw) - BALANCE_BASE_DEMAND_MW;
  const gap = desired - Number(view.plant_target_mw);
  if (Math.abs(gap) <= 1e-9) return [];
  const sign = Math.sign(gap);
  const actions = [];
  let remaining = Math.abs(gap);
  while (remaining > 1e-9) {
    const step = Math.min(BALANCE_STEP_MW, remaining);
    actions.push({ t: Number(view.time), type: "delta", mw: sign * step });
    remaining -= step;
  }
  return actions;
}

const balanceReferenceCache = new Map();

export function balanceReferenceActions(seed = 1) {
  const key = Number(seed);
  const cached = balanceReferenceCache.get(key);
  if (cached) return cached.map((action) => ({ ...action }));
  const session = new BalanceSession(seed);
  const actions = [];
  let guard = 0;
  while (!session.isDone() && guard < 20000) {
    guard += 1;
    const view = session.getView();
    for (const action of balanceOnlineRule(view)) {
      session.applyAction(action);
      actions.push(action);
    }
    session.step();
  }
  balanceReferenceCache.set(key, actions.map((action) => ({ ...action })));
  return actions;
}

export function balanceLateActions(seed = 1, delay = 0) {
  return balanceReferenceActions(seed).map((action) => ({
    ...action,
    t: Math.round((action.t + delay) * 1000) / 1000,
  }));
}
