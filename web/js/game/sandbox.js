// Free sandbox: experiment with the frequency model without a score or failure.

import { simulateFrequency, minFrequency } from "../physics/frequency.js";

export const SANDBOX_DURATION_S = 120.0;
export const SANDBOX_DT_S = 0.05;

export const SANDBOX_LIMITS = {
  inertia_gva_s: { min: 60, max: 400, step: 10 },
  demand_mw: { min: 15000, max: 40000, step: 1000 },
  loss_mw: { min: 0, max: 2500, step: 100 },
  dynamic_mw: { min: 0, max: 1000, step: 50 },
  enhanced_mw: { min: 0, max: 600, step: 50 },
  static_mw: { min: 0, max: 800, step: 50 },
  lfdd_mw: { min: 0, max: 1200, step: 100 },
};

export const SANDBOX_DEFAULT_CONFIG = {
  inertia_gva_s: 210,
  demand_mw: 29000,
  loss_mw: 1000,
  dynamic_mw: 400,
  enhanced_mw: 150,
  static_mw: 200,
  lfdd_mw: 0,
};

export function normalizeSandboxConfig(config) {
  const out = { ...SANDBOX_DEFAULT_CONFIG };
  for (const key of Object.keys(SANDBOX_DEFAULT_CONFIG)) {
    if (config[key] !== undefined) {
      const limits = SANDBOX_LIMITS[key];
      const numeric = Number(config[key]);
      out[key] = Math.min(Math.max(numeric, limits.min), limits.max);
    }
  }
  return out;
}

export function simulateSandbox(config) {
  const normalized = normalizeSandboxConfig(config);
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
              name: "static block",
            },
          ]
        : [],
    full_deviation_hz: 0.5,
    delivery_scale: 1.0,
  };
  return simulateFrequency(SANDBOX_DURATION_S, {
    inertia_gva_s: normalized.inertia_gva_s,
    demand_mw: normalized.demand_mw,
    losses: [{ time_s: 0.0, loss_mw: normalized.loss_mw }],
    response,
    lfdd_mw: normalized.lfdd_mw,
    lfdd_trigger_hz: 48.8,
    dt_s: SANDBOX_DT_S,
    f_initial_hz: 50.0,
  });
}

export class SandboxSession {
  constructor(seed = 1, data = null) {
    this.levelId = "sandbox";
    this.seed = Number(seed);
    this.data = data;
    this.fixedDt = 0.1;
    this.duration = SANDBOX_DURATION_S;
    this.time = 0.0;
    this.actions = [];
    this.config = { ...SANDBOX_DEFAULT_CONFIG };
    this.trace = simulateSandbox(this.config);
    this.result = null;
    this.paused = false;
  }

  applyAction(action) {
    if (action.type === "config") {
      this.config = normalizeSandboxConfig({ ...this.config, ...action });
      this.actions.push({ t: this.time, type: "config", ...this.config });
      this.trace = simulateSandbox(this.config);
      return this.actions[this.actions.length - 1];
    }
    throw new Error(`unknown sandbox action ${action.type}`);
  }

  resetConfig(config = {}) {
    this.config = normalizeSandboxConfig({ ...SANDBOX_DEFAULT_CONFIG, ...config });
    this.time = 0.0;
    this.actions = [];
    this.result = null;
    this.trace = simulateSandbox(this.config);
  }

  restart() {
    this.time = 0.0;
    this.result = null;
    this.trace = simulateSandbox(this.config);
  }

  currentFrequency() {
    const idx = Math.min(
      this.trace.frequency_hz.length - 1,
      Math.max(0, Math.round(this.time / SANDBOX_DT_S)),
    );
    return this.trace.frequency_hz[idx];
  }

  step() {
    if (this.time >= this.duration - 1e-9) {
      this.time = this.duration;
      return;
    }
    this.time = Math.min(this.duration, Math.round((this.time + this.fixedDt) * 1e6) / 1e6);
  }

  isDone() {
    return this.time >= this.duration - 1e-9;
  }

  getView() {
    const minInfo = minFrequency(this.trace);
    return {
      levelId: "sandbox",
      time: this.time,
      duration: this.duration,
      frequency: this.currentFrequency(),
      trace: this.trace,
      minimum_hz: minInfo.minimum_hz,
      minimum_time_s: minInfo.minimum_time_s,
      config: { ...this.config },
      limits: SANDBOX_LIMITS,
      result: null,
      actions: this.actions.slice(),
    };
  }
}

export function createSandboxSession(seed, data) {
  return new SandboxSession(seed, data);
}
