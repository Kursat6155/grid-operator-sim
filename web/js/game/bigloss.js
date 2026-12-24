// Level 2: choose inertia and reserves before a 1,000 MW loss.

import { simulateFrequency, minFrequency, sliceTrace, averageRocoF } from "../physics/frequency.js";
import { clamp } from "./util.js";

export const BIGLOSS_DURATION_S = 60.0;
export const BIGLOSS_DT_S = 0.05;
export const BIGLOSS_DEMAND_MW = 29000.0;
export const BIGLOSS_LOSS_MW = 1000.0;
export const BIGLOSS_TARGET_HZ = 49.2;
export const BIGLOSS_ROCOF_WINDOW_S = 0.5;
export const BIGLOSS_ROCOF_LIMIT_HZ_PER_S = 0.125;
export const BIGLOSS_ROCOF_ALTERNATIVE_HZ_PER_S = 0.5;
export const BIGLOSS_BUDGET = 2200.0;
export const BIGLOSS_REFERENCE_COST = 1900.0;

export const BIGLOSS_LIMITS = {
  inertia_gva_s: { min: 60, max: 300, step: 20, cost: 5.0 },
  dynamic_mw: { min: 0, max: 300, step: 50, cost: 2.0 },
  enhanced_mw: { min: 0, max: 300, step: 50, cost: 2.0 },
  static_mw: { min: 0, max: 300, step: 50, cost: 2.0 },
};

export const BIGLOSS_DEFAULT_CONFIG = {
  inertia_gva_s: 60,
  dynamic_mw: 0,
  enhanced_mw: 0,
  static_mw: 0,
};

export function normalizeBigLossConfig(config) {
  const out = { ...BIGLOSS_DEFAULT_CONFIG };
  for (const key of Object.keys(BIGLOSS_DEFAULT_CONFIG)) {
    if (config[key] !== undefined) {
      const numeric = Number(config[key]);
      const limits = BIGLOSS_LIMITS[key];
      out[key] = Math.min(Math.max(numeric, limits.min), limits.max);
    }
  }
  return out;
}

export function bigLossCost(config) {
  let cost = 0.0;
  for (const key of Object.keys(BIGLOSS_LIMITS)) {
    cost += Number(config[key]) * BIGLOSS_LIMITS[key].cost;
  }
  return cost;
}

export function simulateBigLoss(config) {
  const normalized = normalizeBigLossConfig(config);
  const response = {
    dynamic_mw: normalized.dynamic_mw,
    enhanced_mw: normalized.enhanced_mw,
    tau_dynamic_s: 2.5,
    tau_enhanced_s: 0.5,
    static_blocks:
      normalized.static_mw > 0
        ? [
            {
              mw: normalized.static_mw,
              trigger_hz: 49.6,
              delivery_s: 1.0,
              name: "static reserve",
            },
          ]
        : [],
    full_deviation_hz: 0.5,
    delivery_scale: 1.0,
  };
  return simulateFrequency(BIGLOSS_DURATION_S, {
    inertia_gva_s: normalized.inertia_gva_s,
    demand_mw: BIGLOSS_DEMAND_MW,
    losses: [{ time_s: 0.0, loss_mw: BIGLOSS_LOSS_MW }],
    response,
    lfdd_mw: 0.0,
    dt_s: BIGLOSS_DT_S,
    f_initial_hz: 50.0,
  });
}

export function evaluateBigLoss(config) {
  const trace = simulateBigLoss(config);
  const minInfo = minFrequency(trace);
  const rocof = averageRocoF(trace, BIGLOSS_ROCOF_WINDOW_S);
  const cost = bigLossCost(normalizeBigLossConfig(config));
  const withinBudget = cost <= BIGLOSS_BUDGET + 1e-9;
  const frequencyOk = minInfo.minimum_hz >= BIGLOSS_TARGET_HZ - 1e-9;
  const rocofOk =
    rocof !== null && Math.abs(rocof) <= BIGLOSS_ROCOF_LIMIT_HZ_PER_S + 1e-9;
  const won = withinBudget && frequencyOk && rocofOk;
  let score = 0;
  if (won) {
    const efficiency = clamp(
      (BIGLOSS_BUDGET - cost) / (BIGLOSS_BUDGET - BIGLOSS_REFERENCE_COST),
      0,
      1,
    );
    score = Math.round(50 + 50 * efficiency);
  }
  return {
    trace,
    minInfo,
    rocof,
    cost,
    withinBudget,
    frequencyOk,
    rocofOk,
    won,
    score,
  };
}

export class BigLossSession {
  constructor(seed = 1, data = null) {
    this.levelId = "bigloss";
    this.seed = Number(seed);
    this.data = data;
    this.fixedDt = 0.1;
    this.duration = BIGLOSS_DURATION_S;
    this.time = 0.0;
    this.actions = [];
    this.config = { ...BIGLOSS_DEFAULT_CONFIG };
    this.evaluation = evaluateBigLoss(this.config);
    this.trace = this.evaluation.trace;
    this.result = null;
  }

  applyAction(action) {
    if (this.result) throw new Error("the event is over");
    if (action.type === "config") {
      if (this.time > 1e-9) throw new Error("choices are fixed before the event");
      this.config = normalizeBigLossConfig({ ...this.config, ...action });
      this.actions.push({ t: 0.0, type: "config", ...this.config });
      this.evaluation = evaluateBigLoss(this.config);
      this.trace = this.evaluation.trace;
      return this.actions[this.actions.length - 1];
    }
    throw new Error(`unknown big loss action ${action.type}`);
  }

  currentFrequency() {
    const idx = Math.min(
      this.trace.frequency_hz.length - 1,
      Math.max(0, Math.round(this.time / BIGLOSS_DT_S)),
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
    const evaluation = evaluateBigLoss(this.config);
    this.evaluation = evaluation;
    this.result = {
      levelId: "bigloss",
      won: evaluation.won,
      score: evaluation.score,
      minimum_hz: evaluation.minInfo.minimum_hz,
      minimum_time_s: evaluation.minInfo.minimum_time_s,
      rocof_500ms_hz_per_s: evaluation.rocof,
      rocof_limit_hz_per_s: BIGLOSS_ROCOF_LIMIT_HZ_PER_S,
      target_hz: BIGLOSS_TARGET_HZ,
      cost: evaluation.cost,
      budget: BIGLOSS_BUDGET,
      within_budget: evaluation.withinBudget,
      frequency_ok: evaluation.frequencyOk,
      rocof_ok: evaluation.rocofOk,
      config: { ...this.config },
      final_frequency_hz: evaluation.trace.frequency_hz[evaluation.trace.frequency_hz.length - 1],
    };
  }

  isDone() {
    return this.result !== null;
  }

  getView() {
    const observedTrace = sliceTrace(this.trace, this.time);
    const minInfo = minFrequency(observedTrace);
    const rocof =
      this.time >= BIGLOSS_ROCOF_WINDOW_S - 1e-9
        ? averageRocoF(observedTrace, BIGLOSS_ROCOF_WINDOW_S)
        : null;
    return {
      levelId: "bigloss",
      time: this.time,
      duration: this.duration,
      frequency: this.currentFrequency(),
      trace: observedTrace,
      minimum_hz: minInfo.minimum_hz,
      rocof_500ms_hz_per_s: rocof,
      target_hz: BIGLOSS_TARGET_HZ,
      rocof_limit_hz_per_s: BIGLOSS_ROCOF_LIMIT_HZ_PER_S,
      cost: bigLossCost(this.config),
      budget: BIGLOSS_BUDGET,
      config: { ...this.config },
      limits: BIGLOSS_LIMITS,
      result: this.result,
      actions: this.actions.slice(),
    };
  }
}

export function createBigLossSession(seed, data) {
  return new BigLossSession(seed, data);
}

export function bigLossReferenceActions() {
  return [
    {
      t: 0,
      type: "config",
      inertia_gva_s: 200,
      dynamic_mw: 50,
      enhanced_mw: 100,
      static_mw: 300,
    },
  ];
}
