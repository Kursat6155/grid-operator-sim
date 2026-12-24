// Level 5: storm week with real cascade checks, 1 h emergency hold,
// exported O1/O2 redispatches, repair queues and a second crew.

import { simulateCascade } from "../physics/cascade.js";
import { busIndexMap, dcPowerFlow } from "../physics/dcflow.js";
import { makeRng } from "../physics/random.js";
import { clamp } from "./util.js";

export const STORM_DURATION_H = 168.0;
export const STORM_DT_H = 0.25;
export const STORM_VOLL_USD_PER_MWH = 10000.0;
export const STORM_REENERGISE_H = 1.0;

const BASE_TEMPLATE_H = [28.0, 33.0, 38.0, 58.0, 82.0, 106.0];
const BASE_JITTER_H = 3.0;

function roundQuarter(value) {
  return Math.round(value * 4) / 4;
}

export function stormSchedule(seed, data) {
  const level = data.network.level5;
  const rng = makeRng(Number(seed), 505, 17);
  const template = level.failure_hours_template || BASE_TEMPLATE_H;
  const jitter = Number(level.failure_jitter_h ?? BASE_JITTER_H);
  const scaleRange = level.repair_scale_range || [0.75, 1.35];
  const candidates = level.candidate_branches.slice();
  const order = rng.shuffle(candidates.map((_, index) => index));
  const failures = [];
  for (let i = 0; i < template.length; i += 1) {
    const candidate = candidates[order[i % order.length]];
    const jitterH = (rng.next() * 2 - 1) * jitter;
    let timeH = roundQuarter(template[i] + jitterH);
    timeH = clamp(timeH, 0.25, STORM_DURATION_H - 1.0);
    const scale =
      Number(scaleRange[0]) +
      rng.next() * (Number(scaleRange[1]) - Number(scaleRange[0]));
    const repairH = Math.max(1.0, roundQuarter(Number(candidate.repair_h) * scale));
    failures.push({
      index: i,
      branch_pos: Number(candidate.position),
      branch_id: String(candidate.branch_id),
      time_h: timeH,
      repair_h: repairH,
      applied: false,
    });
  }
  failures.sort((a, b) => a.time_h - b.time_h || a.index - b.index);
  // Keep scheduled failure times distinct while preserving order.
  for (let i = 1; i < failures.length; i += 1) {
    if (failures[i].time_h <= failures[i - 1].time_h + 0.25) {
      failures[i].time_h = roundQuarter(failures[i - 1].time_h + 0.25);
    }
  }
  return failures;
}

function dispatchEntry(level, policy, mask, levelIdx) {
  const list = level.dispatch[policy];
  const found = list.find((entry) => entry.mask === mask && entry.load_idx === levelIdx);
  if (!found) throw new Error(`missing storm dispatch ${policy} mask=${mask} level=${levelIdx}`);
  return found;
}

function outageMaskFor(candidatePositions, outages) {
  let mask = 0;
  for (let i = 0; i < candidatePositions.length; i += 1) {
    if (outages.has(candidatePositions[i])) mask |= 1 << i;
  }
  return mask;
}

export function stormDispatchMaps(busIds, dispatch) {
  const generation = {};
  const load = {};
  busIds.forEach((id, idx) => {
    generation[id] = Number(dispatch.gen_by_bus_mw[idx] ?? 0.0);
    load[id] = Number(dispatch.load_by_bus_mw[idx] ?? 0.0);
  });
  return { generation, load };
}

export function runStormCascade(network, busIds, dispatch, outagedBranches, config) {
  const { generation, load } = stormDispatchMaps(busIds, dispatch);
  return simulateCascade(network, {
    generation_by_bus_mw: generation,
    load_by_bus_mw: load,
    outaged_branches: outagedBranches,
    config: config || network.cascade_config,
  });
}

function generatorCapacities(network) {
  const pmax = {};
  for (const gen of network.case.generators) {
    if (gen.status !== 1) continue;
    pmax[gen.bus] = (pmax[gen.bus] ?? 0.0) + Number(gen.pmax);
  }
  return pmax;
}

export class StormSession {
  constructor(seed = 1, data, options = {}) {
    this.levelId = "storm";
    this.seed = Number(seed);
    this.data = data;
    this.network = data.network;
    this.level = data.network.level5;
    this.fixedDt = STORM_DT_H;
    this.duration = Number(this.level.horizon_h || STORM_DURATION_H);
    this.time = 0.0;
    this.actions = [];
    this.policy = options.policy === "secure" ? "secure" : "cheap";
    this.lastPolicyDay = null;
    this.priority = [];
    this.outages = new Set();
    this.jobs = [];
    this.nextJobId = 0;
    this.crews = [{ id: 1, busyJobId: null, freeAtH: 0.0 }];
    this.secondCrewHired = false;
    this.hireCostUsd = 0.0;
    this.eensMwh = 0.0;
    this.generationCostUsd = 0.0;
    this.emergencyEensMwh = 0.0;
    this.emergencyHours = 0.0;
    this.emergencyMaxMw = 0.0;
    this.cascadeEventCount = 0;
    this.repairLog = [];
    this.failureLog = [];
    this.emergencyLog = [];
    this.cascadeLog = [];
    this.schedule = stormSchedule(this.seed, data);
    this.failures = this.schedule.map((item) => ({ ...item }));
    this.candidatePositions = this.level.candidate_branches.map((c) => Number(c.position));
    this.busIds = this.level.dispatch_bus_ids.map(Number);
    this.busIndex = new Map(this.busIds.map((id, idx) => [id, idx]));
    this.networkBusIndex = busIndexMap(this.network);
    this.flowCache = new Map();
    this.levelFactors = this.level.load_level_factors;
    this.travelH = Number(this.level.crew_travel_h ?? 1.0);
    this.vom = Number(this.level.vom_usd_per_mwh ?? STORM_VOLL_USD_PER_MWH);
    this.secondCrewCost = Number(this.level.second_crew_cost_usd ?? 650000);
    this.cascadeConfig = this.network.cascade_config;
    this.pmax = generatorCapacities(this.network);
    this.emergency = null;
    this.result = null;
    this.skipBaseline = Boolean(options.skipBaseline);
    this.dayCount = Math.ceil(this.duration / 24);
    this.flowViewKey = null;
    this.flowViewValue = null;
  }

  loadIndexAt(timeH) {
    const hour = Math.min(
      this.level.load_factors_week51.length - 1,
      Math.max(0, Math.floor(timeH + 1e-9)),
    );
    const factor = Number(this.level.load_factors_week51[hour]);
    let bestIdx = 0;
    let bestDiff = Infinity;
    for (let i = 0; i < this.levelFactors.length; i += 1) {
      const diff = Math.abs(Number(this.levelFactors[i]) - factor);
      if (diff < bestDiff) {
        bestDiff = diff;
        bestIdx = i;
      }
    }
    return bestIdx;
  }

  policyKey() {
    return this.policy === "secure" ? "O2" : "O1";
  }

  currentMask() {
    return outageMaskFor(this.candidatePositions, this.outages);
  }

  allOutagedPositions() {
    const set = new Set(this.outages);
    if (this.emergency) {
      for (const pos of this.emergency.tripped) set.add(pos);
    }
    return set;
  }

  getDispatch(policyKeyValue = this.policyKey(), mask = this.currentMask(), loadIdx = null) {
    const levelIdx = loadIdx === null ? this.loadIndexAt(this.time) : loadIdx;
    return dispatchEntry(this.level, policyKeyValue, mask, levelIdx);
  }

  applyAction(action) {
    if (this.result) throw new Error("the storm week is over");
    const t = action.t === undefined ? this.time : Number(action.t);
    if (action.type === "policy") {
      if (action.value !== "cheap" && action.value !== "secure") {
        throw new Error("policy must be cheap or secure");
      }
      const day = Math.floor(Math.max(0, t) / 24 + 1e-9) + 1;
      if (this.lastPolicyDay === day) {
        throw new Error("policy may be changed once per day");
      }
      const record = { t, type: "policy", value: action.value };
      this.policy = action.value;
      this.lastPolicyDay = day;
      this.actions.push(record);
      return record;
    }
    if (action.type === "priority") {
      const order = (action.order || action.branches || []).map(Number);
      const record = { t, type: "priority", order: order.slice() };
      this.priority = order;
      this.actions.push(record);
      return record;
    }
    if (action.type === "hire_crew") {
      if (this.secondCrewHired) throw new Error("the second crew is already hired");
      this.secondCrewHired = true;
      this.hireCostUsd += this.secondCrewCost;
      this.crews.push({ id: 2, busyJobId: null, freeAtH: this.time });
      const record = { t, type: "hire_crew" };
      this.actions.push(record);
      return record;
    }
    throw new Error(`unknown storm action ${action.type}`);
  }

  makeJob(failure) {
    const job = {
      id: this.nextJobId,
      branch_pos: failure.branch_pos,
      branch_id: failure.branch_id,
      arrival_h: failure.time_h,
      repair_h: failure.repair_h,
      state: "waiting",
      crew_id: null,
      start_h: null,
      finish_h: null,
    };
    this.nextJobId += 1;
    this.jobs.push(job);
    return job;
  }

  compareWaiting(a, b) {
    const rankA = this.priority.indexOf(a.branch_pos);
    const rankB = this.priority.indexOf(b.branch_pos);
    const effA = rankA >= 0 ? rankA : this.priority.length + a.arrival_h * 10 + a.id * 1e-4;
    const effB = rankB >= 0 ? rankB : this.priority.length + b.arrival_h * 10 + b.id * 1e-4;
    if (effA !== effB) return effA - effB;
    if (a.arrival_h !== b.arrival_h) return a.arrival_h - b.arrival_h;
    return a.id - b.id;
  }

  runFailureCascade(failure) {
    const previousEmergency = this.emergency;
    const dispatch = previousEmergency
      ? previousEmergency.dispatch
      : this.getDispatch(this.policyKey(), this.currentMask(), this.loadIndexAt(this.time));
    this.outages.add(failure.branch_pos);
    this.makeJob(failure);
    this.failureLog.push({
      time_h: failure.time_h,
      branch_pos: failure.branch_pos,
      branch_id: failure.branch_id,
    });
    const outaged = [...this.allOutagedPositions()].sort((a, b) => a - b);
    const result = runStormCascade(
      this.network,
      this.busIds,
      dispatch,
      outaged,
      this.cascadeConfig,
    );
    const baseShed = Number(dispatch.total_shed_mw) || 0.0;
    const candidateShed = baseShed + Number(result.load_shed_mw);
    const previousShed = previousEmergency ? previousEmergency.shed_mw : 0.0;
    const shedMw = Math.max(previousShed, candidateShed);
    const tripped = new Set(previousEmergency ? previousEmergency.tripped : []);
    for (const pos of result.tripped_branches || []) tripped.add(Number(pos));
    const cascadeShed = Number(result.load_shed_mw) || 0.0;
    const hasHold = previousEmergency || cascadeShed > 1e-6 || tripped.size > 0;
    const flows = {};
    for (const [pos, value] of Object.entries(result.final_branch_flows_mw || {})) {
      flows[Number(pos)] = Number(value);
    }
    const untilH = hasHold
      ? Math.max(
          previousEmergency ? previousEmergency.until_h : -Infinity,
          failure.time_h + STORM_REENERGISE_H,
        )
      : null;
    this.emergency = hasHold
      ? {
          until_h: untilH,
          shed_mw: shedMw,
          base_shed_mw: baseShed,
          cascade_shed_mw: cascadeShed,
          tripped,
          dispatch,
          costRate: Number(dispatch.linear_generation_cost),
          flows_by_pos: flows,
          started_h: failure.time_h,
        }
      : null;
    if (cascadeShed > 1e-6 || (result.tripped_branches || []).length > 0) {
      this.cascadeEventCount += 1;
    }
    this.emergencyMaxMw = Math.max(this.emergencyMaxMw, cascadeShed);
    const logEntry = {
      time_h: failure.time_h,
      branch_pos: failure.branch_pos,
      branch_id: failure.branch_id,
      policy: this.policy,
      load_shed_mw: Number(result.load_shed_mw) || 0.0,
      tripped_branches: (result.tripped_branches || []).slice(),
      outaged_branches: outaged,
      cascade_time_s: Number(result.cascade_time_s) || 0.0,
      n_islands: Number(result.n_islands) || 0,
      stable: Boolean(result.stable),
    };
    this.cascadeLog.push(logEntry);
    if (cascadeShed > 1e-6 || (result.tripped_branches || []).length > 0) {
      this.emergencyLog.push({
        time_h: failure.time_h,
        shed_mw: cascadeShed,
        policy: this.policy,
        overload_lines: (result.tripped_branches || []).length,
        tripped_branches: (result.tripped_branches || []).slice(),
        until_h: untilH,
      });
    }
  }

  processAtCurrentTime() {
    // Complete jobs whose repair finish time has arrived.
    for (const crew of this.crews) {
      if (crew.busyJobId === null) continue;
      const job = this.jobs.find((item) => item.id === crew.busyJobId);
      if (job && job.finish_h <= this.time + 1e-9) {
        job.state = "done";
        crew.busyJobId = null;
        this.outages.delete(job.branch_pos);
        this.repairLog.push({
          time_h: this.time,
          branch_pos: job.branch_pos,
          branch_id: job.branch_id,
          job_id: job.id,
        });
      }
    }
    // A cascade emergency lasts one hour; overload-tripped lines then return
    // and the exported dispatch for the remaining storm outages applies.
    if (this.emergency && this.time >= this.emergency.until_h - 1e-9) {
      this.emergency = null;
      this.flowViewKey = null;
    }
    // Apply storm failures that have arrived, each with a real cascade.
    for (const failure of this.failures) {
      if (failure.applied) continue;
      if (failure.time_h > this.time + 1e-9) continue;
      failure.applied = true;
      if (!this.outages.has(failure.branch_pos)) {
        this.runFailureCascade(failure);
        this.flowViewKey = null;
      }
    }
    // Assign idle crews to the highest-priority waiting jobs.
    for (const crew of this.crews) {
      if (crew.busyJobId !== null) continue;
      const waiting = this.jobs
        .filter((job) => job.state === "waiting")
        .sort((a, b) => this.compareWaiting(a, b));
      if (waiting.length === 0) break;
      const job = waiting[0];
      job.state = "assigned";
      job.crew_id = crew.id;
      job.start_h = this.time;
      job.finish_h = this.time + this.travelH + job.repair_h;
      crew.busyJobId = job.id;
      crew.freeAtH = job.finish_h;
    }
  }

  operatingStateAt(timeH) {
    const loadIdx = this.loadIndexAt(timeH);
    if (this.emergency) {
      return {
        dispatch: this.emergency.dispatch,
        shedMw: this.emergency.shed_mw,
        generationCostRate: this.emergency.costRate,
        emergency: true,
        loadIdx,
      };
    }
    const dispatch = this.getDispatch(this.policyKey(), this.currentMask(), loadIdx);
    return {
      dispatch,
      shedMw: Number(dispatch.total_shed_mw) || 0.0,
      generationCostRate: Number(dispatch.linear_generation_cost) || 0.0,
      emergency: false,
      loadIdx,
    };
  }

  step() {
    if (this.result) return;
    if (this.time >= this.duration - 1e-9) {
      this.finalize();
      return;
    }
    this.processAtCurrentTime();
    const dt = Math.min(this.fixedDt, this.duration - this.time);
    const state = this.operatingStateAt(this.time);
    this.eensMwh += state.shedMw * dt;
    this.generationCostUsd += state.generationCostRate * dt;
    if (state.emergency && state.shedMw > 1e-6) {
      this.emergencyHours += dt;
      this.emergencyEensMwh += state.shedMw * dt;
      this.emergencyMaxMw = Math.max(this.emergencyMaxMw, state.shedMw);
    }
    this.time = Math.round((this.time + dt) * 1e6) / 1e6;
    this.processAtCurrentTime();
    if (this.time >= this.duration - 1e-9) this.finalize();
  }

  finalize() {
    if (this.result) return;
    if (Math.abs(this.eensMwh) < 1e-6) this.eensMwh = 0.0;
    const objective =
      this.generationCostUsd + this.hireCostUsd + this.vom * this.eensMwh;
    const baselines = this.skipBaseline ? null : stormBaselines(this.seed, this.data);
    const bestBaseline = baselines
      ? Math.min(baselines.cheap.objective_cost_usd, baselines.secure.objective_cost_usd)
      : null;
    const won =
      bestBaseline === null ? false : objective < bestBaseline - 1e-4;
    let score = 0;
    if (won && bestBaseline > 0) {
      const improvement = (bestBaseline - objective) / bestBaseline;
      score = Math.round(60 + 40 * clamp(improvement / 0.08, 0, 1));
    }
    this.result = {
      levelId: "storm",
      won,
      score,
      eens_mwh: this.eensMwh,
      emergency_eens_mwh: this.emergencyEensMwh,
      generation_cost_usd: this.generationCostUsd,
      hire_cost_usd: this.hireCostUsd,
      objective_cost_usd: objective,
      policy: this.policy,
      second_crew_hired: this.secondCrewHired,
      priority: this.priority.slice(),
      baselines,
      best_baseline_objective: bestBaseline,
      cascade_event_count: this.cascadeEventCount,
      emergency_hours: this.emergencyHours,
      emergency_max_mw: this.emergencyMaxMw,
      failure_log: this.failureLog.slice(),
      repair_log: this.repairLog.slice(),
      emergency_log: this.emergencyLog.slice(),
      cascade_log: this.cascadeLog.slice(),
      action_count: this.actions.length,
      final_outages: [...this.outages].sort((a, b) => a - b),
      jobs: this.jobs.map((job) => ({ ...job })),
    };
  }

  isDone() {
    return this.result !== null;
  }

  queueView() {
    return this.jobs
      .map((job) => ({ ...job, active: job.state === "assigned" }))
      .filter((job) => job.state !== "done")
      .sort((a, b) => {
        if (a.state === "assigned" && b.state !== "assigned") return -1;
        if (b.state === "assigned" && a.state !== "assigned") return 1;
        if (a.state === "assigned" && b.state === "assigned") {
          return a.crew_id - b.crew_id;
        }
        return this.compareWaiting(a, b);
      });
  }

  viewFlows(state, outagedSet, active) {
    const key = `${this.policyKey()}|${this.currentMask()}|${state.loadIdx}|${state.emergency ? "E" : "N"}|${[...outagedSet].sort((a, b) => a - b).join(",")}`;
    if (this.flowViewKey === key) return this.flowViewValue;
    let flows = {};
    if (state.emergency && this.emergency && this.emergency.flows_by_pos) {
      flows = { ...this.emergency.flows_by_pos };
    } else {
      try {
        const { generation, load } = stormDispatchMaps(this.busIds, state.dispatch);
        const injections = this.network.case.buses.map(
          (bus) => Number(generation[bus.id] ?? 0.0) - Number(load[bus.id] ?? 0.0),
        );
        const dc = dcFlows(this.network, injections, active);
        flows = dc;
      } catch (error) {
        flows = {};
      }
    }
    this.flowViewKey = key;
    this.flowViewValue = flows;
    return flows;
  }

  getView() {
    const state = this.operatingStateAt(this.time);
    const outagedSet = this.allOutagedPositions();
    const active = [];
    this.network.case.branches.forEach((branch, pos) => {
      if (branch.status === 1 && !outagedSet.has(pos)) active.push(pos);
    });
    const outaged = [...outagedSet]
      .filter((pos) => this.network.case.branches[pos]?.status === 1)
      .sort((a, b) => a - b);
    const flowsByPos = this.viewFlows(state, outagedSet, active);
    const gen = {};
    const load = {};
    this.busIds.forEach((id, idx) => {
      gen[id] = Number(state.dispatch.gen_by_bus_mw[idx] ?? 0.0);
      load[id] = Number(state.dispatch.load_by_bus_mw[idx] ?? 0.0);
    });
    const repairing = this.jobs
      .filter((job) => job.state === "assigned")
      .map((job) => job.branch_pos);
    const waiting = this.jobs
      .filter((job) => job.state === "waiting")
      .map((job) => job.branch_pos);
    const hour = Math.min(
      this.level.load_factors_week51.length - 1,
      Math.max(0, Math.floor(this.time + 1e-9)),
    );
    const loadForecast = [];
    for (let lead = 0; lead < 24; lead += 1) {
      const idx = Math.min(this.level.load_factors_week51.length - 1, hour + lead);
      loadForecast.push({
        lead_h: lead,
        load_factor: Number(this.level.load_factors_week51[idx]),
      });
    }
    return {
      levelId: "storm",
      seed: this.seed,
      time: this.time,
      duration: this.duration,
      day: Math.min(this.dayCount, Math.floor((this.time + 1e-9) / 24) + 1),
      day_count: this.dayCount,
      policy: this.policy,
      priority: this.priority.slice(),
      outages: [...this.outages].sort((a, b) => a - b),
      outaged,
      active,
      flowsByPos,
      overloads: [],
      overloadedPositions: [],
      repairing_positions: repairing,
      waiting_positions: waiting,
      gen,
      load,
      pmax: { ...this.pmax },
      emergency: this.emergency
        ? {
            active: true,
            until_h: this.emergency.until_h,
            shed_mw: this.emergency.shed_mw,
            tripped_branches: [...this.emergency.tripped].sort((a, b) => a - b),
          }
        : { active: false, until_h: null, shed_mw: 0, tripped_branches: [] },
      queue: this.queueView(),
      crews: this.crews.map((crew) => ({ ...crew })),
      second_crew_hired: this.secondCrewHired,
      second_crew_cost_usd: this.secondCrewCost,
      hire_cost_usd: this.hireCostUsd,
      eens_mwh: this.eensMwh,
      generation_cost_usd: this.generationCostUsd,
      objective_cost_usd:
        this.generationCostUsd + this.hireCostUsd + this.vom * this.eensMwh,
      current_load_shed_mw: state.shedMw,
      current_emergency_shed_mw: state.emergency ? state.shedMw : 0.0,
      current_dispatch_cost_per_hour: state.generationCostRate,
      load_factor:
        this.level.load_factors_week51[
          Math.min(
            this.level.load_factors_week51.length - 1,
            Math.max(0, Math.floor(this.time + 1e-9)),
          )
        ],
      load_level_factor: this.levelFactors[state.loadIdx],
      load_forecast: loadForecast,
      candidate_branches: this.level.candidate_branches,
      failures: this.failureLog.slice(),
      failure_log: this.failureLog.slice(),
      repair_log: this.repairLog.slice(),
      emergency_log: this.emergencyLog.slice(),
      cascade_log: this.cascadeLog.slice(),
      network: this.network,
      reference: this.data.reference,
      result: this.result,
      actions: this.actions.slice(),
    };
  }
}

function dcFlows(network, injections, active) {
  const dc = dcPowerFlow(network, injections, active, 0.05);
  const out = {};
  dc.active_branches.forEach((pos, idx) => {
    out[pos] = dc.flows_mw[idx];
  });
  return out;
}

const baselineCache = new WeakMap();

export function stormBaselines(seed, data) {
  let bySeed = baselineCache.get(data);
  if (!bySeed) {
    bySeed = new Map();
    baselineCache.set(data, bySeed);
  }
  const key = Number(seed);
  if (bySeed.has(key)) return bySeed.get(key);
  const runFixed = (policy) => {
    const session = new StormSession(seed, data, { policy, skipBaseline: true });
    while (!session.isDone()) session.step();
    return session.result;
  };
  const cheap = runFixed("cheap");
  const secure = runFixed("secure");
  const out = { cheap, secure };
  bySeed.set(key, out);
  return out;
}

export function createStormSession(seed, data) {
  return new StormSession(seed, data);
}

export function stormReferenceActions(seed = 1, data = null) {
  if (!data) return [];
  return onlineStormActions(seed, data);
}

// Online reference player: it sees only the current view (outages, repair
// queue and repair times, crews, policy, day and the 24 h load forecast).
// The rule is two sentences: use the N-1 secure dispatch from the next day
// while a line is out, otherwise use the cheapest dispatch. Repair the
// shortest waiting job first and hire the second crew once two jobs wait.
export function onlineStormRule(view) {
  const waiting = view.queue.filter((job) => job.state === "waiting");
  const policy = view.outages.length > 0 ? "secure" : "cheap";
  const order = waiting
    .slice()
    .sort(
      (a, b) =>
        Number(a.repair_h) - Number(b.repair_h) ||
        Number(a.arrival_h) - Number(b.arrival_h) ||
        a.id - b.id,
    )
    .map((job) => job.branch_pos);
  const hire = !view.second_crew_hired && waiting.length >= 2;
  return { policy, order, hire };
}

export function onlineStormActions(seed, data) {
  const session = new StormSession(seed, data, { skipBaseline: true });
  const actions = [];
  let lastOrder = "";
  let hired = false;
  let guard = 0;
  while (!session.isDone() && guard < 200000) {
    guard += 1;
    const view = session.getView();
    const rule = onlineStormRule(view);
    const atDayBoundary =
      Math.abs(session.time / 24 - Math.round(session.time / 24)) < 1e-6;
    if ((session.time <= 1e-9 || atDayBoundary) && rule.policy !== session.policy) {
      const action = { t: session.time, type: "policy", value: rule.policy };
      actions.push(action);
      session.applyAction({ ...action });
    }
    const orderKey = rule.order.join(",");
    if (rule.order.length > 0 && orderKey !== lastOrder) {
      const action = { t: session.time, type: "priority", order: rule.order.slice() };
      actions.push(action);
      session.applyAction({ ...action });
      lastOrder = orderKey;
    }
    if (rule.hire && !hired) {
      const action = { t: session.time, type: "hire_crew" };
      actions.push(action);
      session.applyAction({ ...action });
      hired = true;
    }
    session.step();
  }
  return actions;
}

// Deterministic offline search kept for the "best plan found" line on the
// result screen. It is not the fair reference player.
export function searchStormActions(seed, data) {
  const candidates = data.network.level5.candidate_branches;
  const orders = [
    [20, 21, 22, 26, 27, 1],
    [22, 21, 20, 26, 27, 1],
    [21, 22, 20, 26, 27, 1],
    [22, 20, 21, 27, 26, 1],
    [26, 22, 21, 20, 27, 1],
    [20, 22, 21, 26, 27, 1],
    [27, 26, 22, 21, 20, 1],
    [1, 20, 21, 22, 26, 27],
    [20, 21, 22, 26, 27, 1].slice().reverse(),
  ];
  const policyPlans = [
    [],
    [{ t: 0, type: "policy", value: "secure" }],
    [0, 24, 48, 72, 96, 120, 144].map((t) => ({
      t,
      type: "policy",
      value: "secure",
    })),
    [0, 24, 48, 72, 96, 120, 144].map((t) => ({
      t,
      type: "policy",
      value: t >= 24 && t < 48 ? "cheap" : "secure",
    })),
  ];
  let bestActions = [];
  let bestObjective = Infinity;
  const evaluate = (actions) => {
    const session = new StormSession(seed, data, { skipBaseline: true });
    const sorted = actions
      .map((action, index) => ({ action, index }))
      .sort(
        (a, b) =>
          Number(a.action.t ?? 0) - Number(b.action.t ?? 0) ||
          a.index - b.index,
      );
    let idx = 0;
    let guard = 0;
    while (!session.isDone() && guard < 200000) {
      guard += 1;
      while (
        idx < sorted.length &&
        Number(sorted[idx].action.t ?? 0) <= session.time + 1e-9
      ) {
        session.applyAction({ ...sorted[idx].action });
        idx += 1;
      }
      session.step();
    }
    return session.result.objective_cost_usd;
  };
  for (const order of orders) {
    for (const plan of policyPlans) {
      for (const hire of [false, true]) {
        const actions = [
          ...plan,
          { t: 0, type: "priority", order },
          ...(hire ? [{ t: 0, type: "hire_crew" }] : []),
        ];
        const objective = evaluate(actions);
        if (objective < bestObjective - 1e-6) {
          bestObjective = objective;
          bestActions = actions;
        }
      }
    }
  }
  return bestActions;
}
