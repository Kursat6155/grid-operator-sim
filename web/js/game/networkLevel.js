// Level 4: RTS-24 network with ramp-limited redispatch and a seeded second failure.

import { dcPowerFlow, connectedComponents, busIndexMap } from "../physics/dcflow.js";
import { overloadDurationS, overloadTier, DEFAULT_CASCADE_CONFIG } from "../physics/overload.js";
import { makeRng } from "../physics/random.js";
import { clamp } from "./util.js";

export const NETWORK_LEVEL_DURATION_S = 1000.0;
export const NETWORK_LEVEL_DT_S = 1.0;
export const NETWORK_OVERLOAD_TOL_MW = 1e-6;

function allBusIds(network) {
  return network.case.buses.map((bus) => bus.id);
}

function normalizeBusMap(mapping, busIds) {
  const out = {};
  for (const busId of busIds) out[busId] = 0.0;
  for (const [key, value] of Object.entries(mapping)) {
    out[Number(key)] = Number(value);
  }
  return out;
}

function makeGeneratorCapacity(network) {
  const pmax = {};
  const pmin = {};
  for (const gen of network.case.generators) {
    if (gen.status !== 1) continue;
    pmax[gen.bus] = (pmax[gen.bus] ?? 0.0) + Number(gen.pmax);
    pmin[gen.bus] = (pmin[gen.bus] ?? 0.0) + Number(gen.pmin);
  }
  return { pmax, pmin };
}

export class NetworkLevelSession {
  constructor(seed = 1, data) {
    this.levelId = "network";
    this.seed = Number(seed);
    this.data = data;
    this.network = data.network;
    this.config = data.network.cascade_config || DEFAULT_CASCADE_CONFIG;
    this.scenario = data.network.level4;
    this.busIds = allBusIds(this.network);
    this.busIdx = busIndexMap(this.network);
    this.fixedDt = NETWORK_LEVEL_DT_S;
    this.duration = NETWORK_LEVEL_DURATION_S;
    this.time = 0.0;
    this.actions = [];
    this.result = null;
    this.rampMwPerS = Number(this.scenario.ramp_mw_per_s ?? 5.0);
    this.maxActionMw = Number(this.scenario.max_action_mw ?? 10.0);
    this.balanceBus = Number(this.scenario.balance_bus ?? 13);

    const initialOutage = Number(this.scenario.outage_branch);
    this.active = [];
    this.network.case.branches.forEach((branch, index) => {
      if (branch.status === 1 && index !== initialOutage) this.active.push(index);
    });
    this.outagedBranches = [initialOutage];
    this.gen = normalizeBusMap(this.scenario.generation_by_bus_mw, this.busIds);
    this.load = normalizeBusMap(this.scenario.load_by_bus_mw, this.busIds);
    const capacities = makeGeneratorCapacity(this.network);
    this.pmax = capacities.pmax;
    this.pmin = capacities.pmin;
    this.genTarget = { ...this.gen };
    this.loadTarget = { ...this.load };
    this.initialLoad = this.sumLoad();
    this.pending = [];
    this.trippedExtra = [];
    this.events = [];
    this.overloadElapsed = new Map();
    this.overloads = new Map();
    this.flowsByPos = {};
    this.components = [];
    this.lastBalanceLog = [];

    const rng = makeRng(this.seed, 404, 11);
    const candidates = this.scenario.second_failure?.candidates || [];
    const pick = candidates[Math.floor(rng.next() * candidates.length)] || {
      branch_pos: 13,
      branch_id: "14",
    };
    const window = this.scenario.second_failure?.window_s || [10, 16];
    const low = Number(window[0]);
    const high = Number(window[1]);
    const span = Math.max(0, Math.round(high - low));
    this.secondFailure = {
      branch_pos: Number(pick.branch_pos),
      branch_id: String(pick.branch_id),
      time_s: low + Math.floor(rng.next() * (span + 1)),
      applied: false,
    };
    this.recomputeState();
  }

  sumLoad() {
    let total = 0.0;
    for (const busId of this.busIds) total += this.load[busId] || 0.0;
    return total;
  }

  injections() {
    return this.busIds.map((busId) => (this.gen[busId] || 0.0) - (this.load[busId] || 0.0));
  }

  recomputeState() {
    const dc = dcPowerFlow(this.network, this.injections(), this.active, 1e-4);
    this.components = dc.components;
    this.flowsByPos = {};
    dc.active_branches.forEach((pos, index) => {
      this.flowsByPos[pos] = dc.flows_mw[index];
    });
    const nextOverloads = new Map();
    for (const pos of this.active) {
      const flow = this.flowsByPos[pos];
      const branch = this.network.case.branches[pos];
      const absFlow = Math.abs(flow);
      const duration = overloadDurationS(absFlow, {
        rate_a: branch.rate_a,
        rate_b: branch.rate_b,
        rate_c: branch.rate_c,
        config: this.config,
      });
      if (duration !== null && absFlow > branch.rate_a + NETWORK_OVERLOAD_TOL_MW) {
        const previous = this.overloads.get(pos);
        const elapsed = previous ? previous.elapsed_s : 0.0;
        if (!this.overloads.has(pos) && !this.overloadElapsed.has(pos)) {
          this.overloadElapsed.set(pos, elapsed);
        }
        if (!this.overloadElapsed.has(pos)) this.overloadElapsed.set(pos, elapsed);
        const tier = overloadTier(absFlow, {
          rate_a: branch.rate_a,
          rate_b: branch.rate_b,
          rate_c: branch.rate_c,
          config: this.config,
        });
        nextOverloads.set(pos, {
          pos,
          label: this.network.branch_labels[String(pos)] ?? String(pos),
          flow_mw: flow,
          abs_flow_mw: absFlow,
          rate_a: branch.rate_a,
          rate_b: branch.rate_b,
          rate_c: branch.rate_c,
          duration_s: duration,
          elapsed_s: elapsed,
          remaining_s: Math.max(0.0, duration - elapsed),
          tier: tier ? tier.tier : "continuous",
          tier_label: tier ? tier.label : "continuous rating",
        });
      } else {
        this.overloadElapsed.delete(pos);
      }
    }
    this.overloads = nextOverloads;
  }

  balanceIslands() {
    const edges = this.active.map((pos) => [
      this.busIdx.get(this.network.case.branches[pos].fbus),
      this.busIdx.get(this.network.case.branches[pos].tbus),
    ]);
    const components = connectedComponents(this.busIds.length, edges);
    const log = [];
    for (const comp of components) {
      const ids = comp.map((index) => this.busIds[index]);
      let totalGen = 0.0;
      let totalLoad = 0.0;
      for (const id of ids) {
        totalGen += this.gen[id] || 0.0;
        totalLoad += this.load[id] || 0.0;
      }
      if (totalLoad <= 0.0 && totalGen <= 0.0) continue;
      if (totalLoad > totalGen + 1e-6) {
        const shed = totalLoad - totalGen;
        const factor = totalLoad > 0.0 ? totalGen / totalLoad : 0.0;
        for (const id of ids) this.load[id] *= factor;
        log.push({ kind: "load_shed", buses: ids, mw: shed, factor });
      } else if (totalGen > totalLoad + 1e-6) {
        const tripped = totalGen - totalLoad;
        const factor = totalGen > 0.0 ? totalLoad / totalGen : 0.0;
        for (const id of ids) this.gen[id] *= factor;
        log.push({ kind: "generation_tripped", buses: ids, mw: tripped, factor });
      } else if (Math.abs(totalLoad - totalGen) > 1e-9 && totalLoad > 0.0) {
        const factor = totalGen / totalLoad;
        for (const id of ids) this.load[id] *= factor;
      }
    }
    this.genTarget = { ...this.gen };
    this.loadTarget = { ...this.load };
    this.pending = [];
    this.lastBalanceLog = log;
    if (log.length > 0) {
      this.events.push({ kind: "balance", time_s: this.time, items: log });
    }
  }

  applyAction(action) {
    if (this.result) throw new Error("the scenario is over");
    const t = action.t === undefined ? this.time : Number(action.t);
    if (action.type === "transfer") {
      const fromBus = Number(action.from_bus);
      const toBus = Number(action.to_bus);
      const mw = Number(action.mw);
      if (!(mw > 0)) throw new Error("transfer MW must be positive");
      if (mw > this.maxActionMw + 1e-9) {
        throw new Error(`one control action may change at most ${this.maxActionMw} MW`);
      }
      if (fromBus === toBus) throw new Error("choose two different buses");
      if ((this.pmax[fromBus] ?? 0.0) <= 0.0) throw new Error(`bus ${fromBus} has no generator`);
      if ((this.pmax[toBus] ?? 0.0) <= 0.0) throw new Error(`bus ${toBus} has no generator capacity`);
      if ((this.genTarget[fromBus] || 0.0) + 1e-9 < mw) {
        throw new Error(`bus ${fromBus} has less than ${mw} MW of available generation`);
      }
      const maxTo = this.pmax[toBus] ?? 0.0;
      if ((this.genTarget[toBus] || 0.0) + mw > maxTo + 1e-6) {
        throw new Error(`bus ${toBus} cannot accept ${mw} MW (limit ${maxTo} MW)`);
      }
      this.genTarget[fromBus] -= mw;
      this.genTarget[toBus] = (this.genTarget[toBus] || 0.0) + mw;
      this.pending.push({
        kind: "transfer",
        from_bus: fromBus,
        to_bus: toBus,
        mw,
        remaining_mw: mw,
      });
      const record = { t, type: "transfer", from_bus: fromBus, to_bus: toBus, mw };
      this.actions.push(record);
      return record;
    }
    if (action.type === "shed") {
      const bus = Number(action.bus);
      const mw = Number(action.mw);
      const reduceGenBus = Number(action.reduce_gen_bus);
      if (!(mw > 0)) throw new Error("shed MW must be positive");
      if (mw > this.maxActionMw + 1e-9) {
        throw new Error(`one control action may change at most ${this.maxActionMw} MW`);
      }
      if ((this.loadTarget[bus] || 0.0) + 1e-9 < mw) {
        throw new Error(`bus ${bus} has less than ${mw} MW of load`);
      }
      if ((this.genTarget[reduceGenBus] || 0.0) + 1e-9 < mw) {
        throw new Error(`bus ${reduceGenBus} has less than ${mw} MW of generation`);
      }
      this.loadTarget[bus] -= mw;
      this.genTarget[reduceGenBus] -= mw;
      this.pending.push({
        kind: "shed",
        bus,
        reduce_gen_bus: reduceGenBus,
        mw,
        remaining_mw: mw,
      });
      const record = {
        t,
        type: "shed",
        bus,
        mw,
        reduce_gen_bus: reduceGenBus,
      };
      this.actions.push(record);
      return record;
    }
    throw new Error(`unknown network action ${action.type}`);
  }

  advanceRamps() {
    const budget = this.rampMwPerS * this.fixedDt;
    let remainingBudget = budget;
    let changed = false;
    while (remainingBudget > 1e-9 && this.pending.length > 0) {
      const op = this.pending[0];
      const step = Math.min(remainingBudget, op.remaining_mw);
      if (op.kind === "transfer") {
        this.gen[op.from_bus] -= step;
        this.gen[op.to_bus] = (this.gen[op.to_bus] || 0.0) + step;
      } else {
        this.load[op.bus] -= step;
        this.gen[op.reduce_gen_bus] -= step;
      }
      op.remaining_mw -= step;
      remainingBudget -= step;
      changed = true;
      if (op.remaining_mw <= 1e-9) this.pending.shift();
    }
    return changed;
  }

  applySecondFailureIfDue() {
    if (this.secondFailure.applied) return false;
    if (this.time + 1e-9 < this.secondFailure.time_s) return false;
    this.secondFailure.applied = true;
    const pos = this.secondFailure.branch_pos;
    const idx = this.active.indexOf(pos);
    if (idx >= 0) this.active.splice(idx, 1);
    if (!this.outagedBranches.includes(pos)) this.outagedBranches.push(pos);
    this.overloadElapsed.delete(pos);
    this.events.push({
      kind: "line_failure",
      time_s: this.time,
      branch_pos: pos,
      branch_id: this.secondFailure.branch_id,
    });
    return true;
  }

  step() {
    if (this.result) return;
    if (this.time >= this.duration - 1e-9) {
      this.finalize();
      return;
    }
    this.time = Math.round((this.time + this.fixedDt) * 1e6) / 1e6;
    let changed = this.advanceRamps();
    if (this.applySecondFailureIfDue()) changed = true;
    if (changed) this.recomputeState();

    const tripping = [];
    for (const [pos, overload] of this.overloads.entries()) {
      overload.elapsed_s += this.fixedDt;
      this.overloadElapsed.set(pos, overload.elapsed_s);
      overload.remaining_s = Math.max(0.0, overload.duration_s - overload.elapsed_s);
      if (overload.elapsed_s >= overload.duration_s - 1e-9) tripping.push(pos);
    }
    if (tripping.length > 0) {
      tripping.sort((a, b) => a - b);
      for (const pos of tripping) {
        const idx = this.active.indexOf(pos);
        if (idx >= 0) this.active.splice(idx, 1);
        this.overloadElapsed.delete(pos);
        this.overloads.delete(pos);
        this.trippedExtra.push(pos);
        if (!this.outagedBranches.includes(pos)) this.outagedBranches.push(pos);
      }
      this.events.push({ kind: "line_trip", time_s: this.time, branches: tripping.slice() });
      this.balanceIslands();
      this.recomputeState();
    }
    if (this.time >= this.duration - 1e-9) this.finalize();
  }

  finalize() {
    if (this.result) return;
    const servedLoad = this.sumLoad();
    const loadShedMw = Math.max(0.0, this.initialLoad - servedLoad);
    const shedFraction = this.initialLoad > 0 ? loadShedMw / this.initialLoad : 0.0;
    const won = this.trippedExtra.length === 0 && shedFraction <= 0.05 + 1e-12;
    let score = 0;
    if (won) {
      score = Math.round(clamp(100 - 50 * (shedFraction / 0.05), 50, 100));
    }
    this.result = {
      levelId: "network",
      won,
      score,
      load_shed_mw: loadShedMw,
      load_shed_fraction: shedFraction,
      tripped_branches: this.trippedExtra.slice(),
      tripped_branch_labels: this.trippedExtra.map(
        (pos) => {
          const branch = this.network.case.branches.find((b) => Number(b.position) === Number(pos));
          return branch ? `${branch.fbus}-${branch.tbus}` : String(pos);
        },
      ),
      action_count: this.actions.length,
      final_overloads: this.overloads.size,
      events: this.events.slice(),
      second_failure: {
        branch_pos: this.secondFailure.branch_pos,
        branch_id: this.secondFailure.branch_id,
        time_s: this.secondFailure.applied ? this.secondFailure.time_s : null,
      },
      time_s: this.time,
    };
  }

  isDone() {
    return this.result !== null;
  }

  getView() {
    const overloadList = [...this.overloads.values()].sort(
      (a, b) => a.remaining_s - b.remaining_s,
    );
    return {
      levelId: "network",
      seed: this.seed,
      time: this.time,
      duration: this.duration,
      network: this.network,
      active: this.active.slice(),
      outaged: this.outagedBranches.slice(),
      flowsByPos: { ...this.flowsByPos },
      overloads: overloadList,
      overloadedPositions: [...this.overloads.keys()],
      gen: { ...this.gen },
      load: { ...this.load },
      gen_target: { ...this.genTarget },
      load_target: { ...this.loadTarget },
      pmax: { ...this.pmax },
      pmin: { ...this.pmin },
      components: this.components,
      trippedExtra: this.trippedExtra.slice(),
      events: this.events.slice(),
      load_shed_mw: Math.max(0.0, this.initialLoad - this.sumLoad()),
      ramp_mw_per_s: this.rampMwPerS,
      max_action_mw: this.maxActionMw,
      balance_bus: this.balanceBus,
      pending_ramp_mw:
        this.pending.reduce((sum, op) => sum + op.remaining_mw, 0) || 0.0,
      result: this.result,
      actions: this.actions.slice(),
    };
  }
}

export function createNetworkSession(seed, data) {
  return new NetworkLevelSession(seed, data);
}

export function networkOnlineRule(view) {
  if (!view || view.result) return null;
  const overloaded = (view.overloads || []).some(
    (overload) => Number(overload.abs_flow_mw) > Number(overload.rate_a) + 1e-6,
  );
  if (!overloaded) return null;
  const now = Number(view.time);
  const last = Number(view.last_action_time ?? -Infinity);
  if (Number.isFinite(last) && now - last < 1 - 1e-9) return null;
  return { type: "shed", bus: 6, reduce_gen_bus: 1, mw: 10 };
}

export function networkReferenceActions(seed = 1, data = null) {
  if (!data) {
    return [
      { t: 20.0, type: "shed", bus: 6, reduce_gen_bus: 1, mw: 10 },
      { t: 21.0, type: "shed", bus: 6, reduce_gen_bus: 1, mw: 10 },
      { t: 22.0, type: "shed", bus: 6, reduce_gen_bus: 1, mw: 10 },
    ];
  }
  const session = createNetworkSession(seed, data);
  const actions = [];
  let lastActionTime = -Infinity;
  let guard = 0;
  while (!session.isDone() && guard < 3000) {
    guard += 1;
    const view = session.getView();
    if (actions.length < 3) {
      const proposed = networkOnlineRule({ ...view, last_action_time: lastActionTime });
      if (proposed) {
        const action = { t: session.time, ...proposed };
        session.applyAction(action);
        actions.push(action);
        lastActionTime = session.time;
      }
    }
    session.step();
  }
  return actions;
}
