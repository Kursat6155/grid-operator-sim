// Level 3: 9 August 2019 over 180 s, recorded curve revealed with the clock.

import { simulateFrequency, minFrequency, sliceTrace, maeAgainst } from "../physics/frequency.js";
import { clamp } from "./util.js";

export const AUG9_DURATION_S = 180.0;
export const AUG9_DT_S = 0.05;
export const AUG9_TARGET_HZ = 48.8;
export const AUG9_BUDGET = 1200.0;
export const AUG9_REFERENCE_COST = 600.0;
export const AUG9_COST_PER_GVA_S = 3.0;
export const AUG9_COST_PER_MW_FAST = 4.0;
export const AUG9_COST_PER_MW_PUMPED = 2.0;

export const AUG9_LIMITS = {
  extra_inertia_gva_s: { min: 0, max: 120, step: 20, cost: AUG9_COST_PER_GVA_S },
  extra_fast_mw: { min: 0, max: 320, step: 20, cost: AUG9_COST_PER_MW_FAST },
  pumped_mw: { min: 0, max: 300, step: 50, cost: AUG9_COST_PER_MW_PUMPED },
  pumped_start_s: { min: 0, max: 120, step: 10, cost: 0.0 },
};

export const AUG9_DEFAULT_CONFIG = {
  extra_inertia_gva_s: 0,
  extra_fast_mw: 0,
  pumped_mw: 0,
  pumped_start_s: 40,
};

export function normalizeAug9Config(config) {
  const out = { ...AUG9_DEFAULT_CONFIG };
  for (const key of Object.keys(AUG9_DEFAULT_CONFIG)) {
    if (config[key] !== undefined) {
      const numeric = Number(config[key]);
      const limits = AUG9_LIMITS[key];
      out[key] = Math.min(Math.max(numeric, limits.min), limits.max);
    }
  }
  return out;
}

export function aug9Cost(config) {
  const cfg = normalizeAug9Config(config);
  return (
    cfg.extra_inertia_gva_s * AUG9_COST_PER_GVA_S +
    cfg.extra_fast_mw * AUG9_COST_PER_MW_FAST +
    cfg.pumped_mw * AUG9_COST_PER_MW_PUMPED
  );
}

export function simulateAug9(config, gb) {
  const normalized = normalizeAug9Config(config);
  const delivered = gb.response.as_delivered;
  const account = gb.accounts.operator_inputs;
  const inertia = 210.0 + normalized.extra_inertia_gva_s;
  const enhanced = delivered.enhanced_mw + normalized.extra_fast_mw;
  const losses = account.losses.map((item) => ({
    time_s: Number(item.time_s),
    loss_mw: Number(item.loss_mw),
  }));
  if (normalized.pumped_mw > 0) {
    losses.push({
      time_s: normalized.pumped_start_s,
      loss_mw: -normalized.pumped_mw,
    });
  }
  return simulateFrequency(AUG9_DURATION_S, {
    inertia_gva_s: inertia,
    demand_mw: 29000.0,
    losses,
    triggers: account.triggers,
    response: {
      dynamic_mw: delivered.dynamic_mw,
      enhanced_mw: enhanced,
      tau_dynamic_s: 2.0,
      tau_enhanced_s: 0.5,
      static_blocks: delivered.static_blocks,
      full_deviation_hz: 0.5,
      delivery_scale: 1.0,
    },
    lfdd_mw: account.lfdd_mw,
    lfdd_trigger_hz: AUG9_TARGET_HZ,
    f_initial_hz: 50.0,
    dt_s: AUG9_DT_S,
  });
}

export function evaluateAug9(config, gb) {
  const normalized = normalizeAug9Config(config);
  const trace = simulateAug9(normalized, gb);
  const minInfo = minFrequency(trace);
  const cost = aug9Cost(normalized);
  const withinBudget = cost <= AUG9_BUDGET + 1e-9;
  const survived =
    minInfo.minimum_hz >= AUG9_TARGET_HZ - 1e-9 &&
    trace.lfdd_trigger_time_s === null;
  const won = survived && withinBudget;
  let score = 0;
  if (won) {
    const efficiency = clamp(
      (AUG9_BUDGET - cost) / (AUG9_BUDGET - AUG9_REFERENCE_COST),
      0,
      1,
    );
    score = Math.round(60 + 40 * efficiency);
  }
  return { trace, minInfo, cost, withinBudget, survived, won, score };
}

export class Aug9Session {
  constructor(seed = 1, data) {
    this.levelId = "aug9";
    this.seed = Number(seed);
    this.data = data;
    this.gb = data.gb2019;
    this.fixedDt = 0.1;
    this.duration = AUG9_DURATION_S;
    this.time = 0.0;
    this.actions = [];
    this.config = { ...AUG9_DEFAULT_CONFIG };
    this.evaluation = evaluateAug9(this.config, this.gb);
    this.trace = this.evaluation.trace;
    this.result = null;
  }

  applyAction(action) {
    if (this.result) throw new Error("the event is over");
    if (action.type === "config") {
      if (this.time > 1e-9) throw new Error("choices are fixed before the event");
      this.config = normalizeAug9Config({ ...this.config, ...action });
      this.actions.push({ t: 0.0, type: "config", ...this.config });
      this.evaluation = evaluateAug9(this.config, this.gb);
      this.trace = this.evaluation.trace;
      return this.actions[this.actions.length - 1];
    }
    throw new Error(`unknown 9 August action ${action.type}`);
  }

  currentFrequency() {
    const idx = Math.min(
      this.trace.frequency_hz.length - 1,
      Math.max(0, Math.round(this.time / AUG9_DT_S)),
    );
    return this.trace.frequency_hz[idx];
  }

  step() {
    if (this.result) return;
    if (this.time >= this.duration - 1e-9) {
      this.finalize();
      return;
    }
    this.time = Math.min(this.duration, Math.round((this.time + this.fixedDt) * 1e6) / 1e6);
    if (this.time >= this.duration - 1e-9) this.finalize();
  }

  finalize() {
    if (this.result) return;
    const evaluation = evaluateAug9(this.config, this.gb);
    this.evaluation = evaluation;
    const observed = this.gb.observed["2019-08-09"];
    const mae = maeAgainst(
      evaluation.trace.times,
      evaluation.trace.frequency_hz,
      observed.times,
      observed.frequency_hz,
      180.0,
    );
    this.result = {
      levelId: "aug9",
      won: evaluation.won,
      score: evaluation.score,
      minimum_hz: evaluation.minInfo.minimum_hz,
      minimum_time_s: evaluation.minInfo.minimum_time_s,
      recorded_minimum_hz: Math.min(...observed.frequency_hz),
      cost: evaluation.cost,
      budget: AUG9_BUDGET,
      within_budget: evaluation.withinBudget,
      mae_vs_recorded_hz: mae,
      lfdd_trigger_time_s: evaluation.trace.lfdd_trigger_time_s,
      trigger_times_s: evaluation.trace.trigger_times_s,
      config: { ...this.config },
    };
  }

  isDone() {
    return this.result !== null;
  }

  getView() {
    const observedTrace = sliceTrace(this.trace, this.time);
    const minInfo = minFrequency(observedTrace);
    const cost = aug9Cost(this.config);
    const observed = this.gb.observed["2019-08-09"];
    const revealTimes = [];
    const revealFreq = [];
    for (let i = 0; i < observed.times.length; i += 1) {
      if (observed.times[i] > this.time + 1e-9) break;
      revealTimes.push(observed.times[i]);
      revealFreq.push(observed.frequency_hz[i]);
    }
    const lfddSoFar =
      this.trace.lfdd_trigger_time_s !== null &&
      this.trace.lfdd_trigger_time_s <= this.time + 1e-9
        ? this.trace.lfdd_trigger_time_s
        : null;
    return {
      levelId: "aug9",
      time: this.time,
      duration: this.duration,
      frequency: this.currentFrequency(),
      trace: observedTrace,
      minimum_hz: minInfo.minimum_hz,
      observed: { times: revealTimes, frequency_hz: revealFreq },
      recorded_minimum_hz:
        revealFreq.length > 0 ? Math.min(...revealFreq) : null,
      cost,
      budget: AUG9_BUDGET,
      config: { ...this.config },
      limits: AUG9_LIMITS,
      lfdd_mw: this.gb.accounts.operator_inputs.lfdd_mw,
      lfdd_triggered_so_far: lfddSoFar !== null,
      lfdd_trigger_time_s: lfddSoFar,
      result: this.result,
      actions: this.actions.slice(),
    };
  }
}

export function createAug9Session(seed, data) {
  return new Aug9Session(seed, data);
}

export function aug9ReferenceActions() {
  return [
    {
      t: 0,
      type: "config",
      extra_inertia_gva_s: 0,
      extra_fast_mw: 0,
      pumped_mw: 300,
      pumped_start_s: 40,
    },
  ];
}

export function aug9LatePumpedActions(delay = 0) {
  return [
    {
      t: 0,
      type: "config",
      extra_inertia_gva_s: 0,
      extra_fast_mw: 0,
      pumped_mw: 300,
      pumped_start_s: 40 + delay,
    },
  ];
}
