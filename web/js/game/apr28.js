// Level 6: 28 April 2025 overvoltage cascade over 90 s from 12:32:00.

import {
  simulateVoltage,
  GROUPS_GW,
  DURATION_S,
  DT_S,
  MANUAL_DELAY_S,
} from "../physics/voltage.js";
import { clamp } from "./util.js";

export const APR28_LEVEL_ID = "apr28";
export const APR28_DURATION_S = DURATION_S;
export const APR28_DT_S = DT_S;
export const APR28_BUDGET = 600.0;
export const APR28_COST_PER_CONTROL_PCT = 10.0;
export const APR28_PROTECTION_COST = 400.0;
export const APR28_AUTO_REACTOR_COST = 150.0;
export const APR28_MAX_LOST_MW = 355.0;
export const APR28_MAX_COMMANDS = 4;
export const APR28_COMMAND_DELAY_S = MANUAL_DELAY_S;
export const APR28_LATEST_COMMAND_S = 16.1;
export const APR28_CLOCK_START_H = 12;
export const APR28_CLOCK_START_M = 32;
export const APR28_CLOCK_START_S = 0;

export const APR28_DISCLAIMER =
  "A teaching model with chosen numbers. The operators did not know what was coming; the official report names several factors and assigns no liability.";
export const APR28_BRIEFING_URL =
  "https://eepublicdownloads.blob.core.windows.net/public-cdn-container/clean-documents/Publications/2025/iberian-blackout/260318_Final%20report_press%20%62riefing%20PPT_Final.pdf";

export const APR28_REPORTED_TRIPS = Object.freeze([
  Object.freeze({ time_s: 57, lost_mw: 355 }),
  Object.freeze({ time_s: 76, lost_mw: 727 }),
  Object.freeze({ time_s: 77, lost_mw: 928 }),
]);

export const APR28_LIMITS = {
  control_pct: { min: 0, max: 50, step: 10, cost: APR28_COST_PER_CONTROL_PCT },
  protection_review: { min: 0, max: 1, step: 1, cost: APR28_PROTECTION_COST },
  auto_reactors: { min: 0, max: 2, step: 1, cost: APR28_AUTO_REACTOR_COST },
};

export const APR28_DEFAULT_CONFIG = {
  control_pct: 0,
  protection_review: false,
  auto_reactors: 0,
};

export function normalizeApr28Config(config = {}) {
  const out = { ...APR28_DEFAULT_CONFIG };
  const controlInput =
    config.control_pct !== undefined
      ? config.control_pct
      : config.control_share !== undefined
        ? Number(config.control_share) * 100.0
        : undefined;
  if (controlInput !== undefined) {
    const limits = APR28_LIMITS.control_pct;
    const raw = Number(controlInput);
    const clamped = Math.min(Math.max(Number.isFinite(raw) ? raw : 0, limits.min), limits.max);
    out.control_pct = Math.round(clamped / limits.step) * limits.step;
  }
  if (config.protection_review !== undefined) {
    out.protection_review = Boolean(config.protection_review);
  }
  if (config.auto_reactors !== undefined) {
    const limits = APR28_LIMITS.auto_reactors;
    const raw = Math.round(Number(config.auto_reactors));
    out.auto_reactors = Math.min(
      Math.max(Number.isFinite(raw) ? raw : 0, limits.min),
      limits.max,
    );
  }
  return out;
}

export function apr28Cost(config = {}) {
  const cfg = normalizeApr28Config(config);
  return (
    cfg.control_pct * APR28_COST_PER_CONTROL_PCT +
    (cfg.protection_review ? APR28_PROTECTION_COST : 0) +
    cfg.auto_reactors * APR28_AUTO_REACTOR_COST
  );
}

export function simulateApr28(config = {}, commandTimes = []) {
  const cfg = normalizeApr28Config(config);
  return simulateVoltage({
    control_share: cfg.control_pct / 100.0,
    protection_review: cfg.protection_review,
    auto_reactors: cfg.auto_reactors,
    manual_command_times_s: Array.from(commandTimes, (value) => Number(value)),
  });
}

export function evaluateApr28(config = {}, commandTimes = []) {
  const cfg = normalizeApr28Config(config);
  const trace = simulateApr28(cfg, commandTimes);
  const cost = apr28Cost(cfg);
  const withinBudget = cost <= APR28_BUDGET + 1e-9;
  const lostMw = trace.lost_mw;
  const lostOk = lostMw <= APR28_MAX_LOST_MW + 1e-9;
  const nothingLost = lostMw <= 1e-9;
  const won = withinBudget && lostOk;
  let score = 0;
  if (won) {
    score = Math.round(
      60.0 + 25.0 * (nothingLost ? 1.0 : 0.0) + 15.0 * (1.0 - cost / APR28_BUDGET),
    );
  }
  return { trace, cost, withinBudget, lostMw, lostOk, nothingLost, won, score };
}

export class Apr28Session {
  constructor(seed = 1, data = null) {
    this.levelId = APR28_LEVEL_ID;
    this.seed = Number(seed);
    this.data = data;
    this.fixedDt = APR28_DT_S;
    this.duration = APR28_DURATION_S;
    this.time = 0.0;
    this.actions = [];
    this.config = { ...APR28_DEFAULT_CONFIG };
    this.reactorCommands = [];
    this.evaluation = evaluateApr28(this.config, this.commandTimes());
    this.trace = this.evaluation.trace;
    this.result = null;
  }

  commandTimes() {
    return this.reactorCommands.map((command) => command.t);
  }

  applyAction(action) {
    if (this.result) throw new Error("the event is over");
    if (action.type === "config") {
      if (this.time > 1e-9) throw new Error("choices are fixed before the event");
      this.config = normalizeApr28Config({ ...this.config, ...action });
      this.actions.push({ t: 0.0, type: "config", ...this.config });
      this.evaluation = evaluateApr28(this.config, this.commandTimes());
      this.trace = this.evaluation.trace;
      return this.actions[this.actions.length - 1];
    }
    if (
      action.type === "reactor" ||
      action.type === "connect_reactor" ||
      action.type === "manual_reactor"
    ) {
      if (this.reactorCommands.length >= APR28_MAX_COMMANDS) {
        throw new Error(`at most ${APR28_MAX_COMMANDS} reactor commands are allowed`);
      }
      const t = Math.round(this.time * 1e6) / 1e6;
      const record = {
        t,
        type: "reactor",
        arrival_t: Math.round((t + APR28_COMMAND_DELAY_S) * 1e6) / 1e6,
      };
      this.reactorCommands.push({ t, arrival_t: record.arrival_t });
      this.actions.push({ t, type: "reactor" });
      this.evaluation = evaluateApr28(this.config, this.commandTimes());
      this.trace = this.evaluation.trace;
      return record;
    }
    throw new Error(`unknown 28 April action ${action.type}`);
  }

  currentIndex() {
    return Math.min(
      this.trace.times_s.length - 1,
      Math.max(0, Math.round(this.time / APR28_DT_S)),
    );
  }

  step() {
    if (this.result) return;
    if (this.time >= this.duration - 1e-9) {
      this.finalize();
      return;
    }
    this.time = Math.min(
      this.duration,
      Math.round((this.time + this.fixedDt) * 1e6) / 1e6,
    );
    if (this.time >= this.duration - 1e-9) this.finalize();
  }

  revealTrips(trace) {
    const trips = [];
    for (let idx = 0; idx < trace.trip_times_s.length; idx += 1) {
      const tripTime = trace.trip_times_s[idx];
      if (tripTime !== null && tripTime <= this.time + 1e-9) {
        trips.push({
          group_index: idx,
          time_s: tripTime,
          mw: GROUPS_GW[idx] * 1000.0,
          voltage_kv:
            trace.voltages_kv[Math.min(
              trace.voltages_kv.length - 1,
              Math.round(tripTime / APR28_DT_S),
            )],
        });
      }
    }
    trips.sort((a, b) => a.time_s - b.time_s || a.group_index - b.group_index);
    return trips;
  }

  sliceTrace(trace) {
    const timesS = [];
    const voltagesKv = [];
    const generationMw = [];
    const last = Math.min(trace.times_s.length - 1, Math.round(this.time / APR28_DT_S));
    for (let idx = 0; idx <= last; idx += 1) {
      if (trace.times_s[idx] > this.time + 1e-9) break;
      timesS.push(trace.times_s[idx]);
      voltagesKv.push(trace.voltages_kv[idx]);
      generationMw.push(trace.generation_mw[idx]);
    }
    if (timesS.length === 0) {
      timesS.push(0.0);
      voltagesKv.push(trace.voltages_kv[0]);
      generationMw.push(trace.generation_mw[0]);
    }
    return { times_s: timesS, voltages_kv: voltagesKv, generation_mw: generationMw };
  }

  finalize() {
    if (this.result) return;
    const evaluation = evaluateApr28(this.config, this.commandTimes());
    this.evaluation = evaluation;
    this.trace = evaluation.trace;
    const trips = this.trace.trips.map((trip) => ({
      ...trip,
      voltage_kv:
        this.trace.voltages_kv[Math.min(
          this.trace.voltages_kv.length - 1,
          Math.round(trip.time_s / APR28_DT_S),
        )],
    }));
    const commandTimes = this.commandTimes();
    const latestCommand =
      commandTimes.length > 0 ? Math.max(...commandTimes) : null;
    this.result = {
      levelId: APR28_LEVEL_ID,
      won: evaluation.won,
      score: evaluation.score,
      lost_mw: evaluation.lostMw,
      cost: evaluation.cost,
      budget: APR28_BUDGET,
      within_budget: evaluation.withinBudget,
      max_lost_mw: APR28_MAX_LOST_MW,
      max_kv: this.trace.max_kv,
      initial_kv: this.trace.initial_kv,
      final_voltage_kv:
        this.trace.voltages_kv[this.trace.voltages_kv.length - 1],
      first_trip_s: this.trace.first_trip_s,
      trip_times_s: this.trace.trip_times_s.map((value) =>
        value === null ? null : value,
      ),
      trips,
      reactors_connected: this.trace.reactors_connected,
      command_count: commandTimes.length,
      command_times_s: commandTimes.slice(),
      latest_command_s: latestCommand,
      config: { ...this.config },
    };
  }

  isDone() {
    return this.result !== null;
  }

  getView() {
    const index = this.currentIndex();
    const trace = this.sliceTrace(this.trace);
    const trips = this.revealTrips(this.trace);
    let lostMw = 0.0;
    for (const trip of trips) lostMw += trip.mw;
    const commands = this.reactorCommands.map((command, idx) => ({
      index: idx + 1,
      t: command.t,
      arrival_t: command.arrival_t,
      remaining_s: Math.max(0.0, Math.round((command.arrival_t - this.time) * 1e6) / 1e6),
      arrived: command.arrival_t <= this.time + 1e-9,
    }));
    const cost = apr28Cost(this.config);
    return {
      levelId: APR28_LEVEL_ID,
      time: this.time,
      duration: this.duration,
      voltage_kv: this.trace.voltages_kv[index],
      generation_mw: this.trace.generation_mw[index],
      connected_groups_mw: this.trace.connected_groups_mw[index],
      lost_mw: lostMw,
      trace,
      trips,
      reported_trips: APR28_REPORTED_TRIPS.map((trip) => ({ ...trip })),
      cost,
      budget: APR28_BUDGET,
      within_budget: cost <= APR28_BUDGET + 1e-9,
      config: { ...this.config },
      limits: APR28_LIMITS,
      command_count: commands.length,
      max_commands: APR28_MAX_COMMANDS,
      commands,
      max_lost_mw: APR28_MAX_LOST_MW,
      latest_command_deadline_s: APR28_LATEST_COMMAND_S,
      result: this.result,
      actions: this.actions.slice(),
    };
  }
}

export function createApr28Session(seed, data) {
  return new Apr28Session(seed, data);
}

export function apr28ReferenceActions() {
  return [
    { t: 0, type: "config", control_pct: 0, protection_review: true, auto_reactors: 0 },
  ];
}

export function apr28CommandActions(time, count = APR28_MAX_COMMANDS) {
  return Array.from({ length: count }, () => ({ t: Number(time), type: "reactor" }));
}
