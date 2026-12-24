// Quasi-static cascading line outages on the DC network, ported from Python.

import { buildDcMatrices, connectedComponents, dcPowerFlow, busIndexMap } from "./dcflow.js";
import { DEFAULT_CASCADE_CONFIG, overloadDurationS } from "./overload.js";

function ensureBalanced(components, genBusMw, loadBusMw, tolerance) {
  let loadShedTotal = 0.0;
  let genTrippedTotal = 0.0;
  const log = [];
  for (const comp of components) {
    let totalGen = 0.0;
    let totalLoad = 0.0;
    for (const idx of comp) {
      totalGen += genBusMw[idx];
      totalLoad += loadBusMw[idx];
    }
    if (totalLoad <= 0.0 && totalGen <= 0.0) continue;
    if (totalLoad > totalGen + tolerance) {
      const shed = totalLoad - totalGen;
      const factor = totalLoad > 0.0 ? totalGen / totalLoad : 0.0;
      for (const idx of comp) loadBusMw[idx] *= factor;
      loadShedTotal += shed;
      log.push({ kind: "load_shed", buses: comp.slice(), mw: shed, factor });
    } else if (totalGen > totalLoad + tolerance) {
      const tripped = totalGen - totalLoad;
      const factor = totalGen > 0.0 ? totalLoad / totalGen : 0.0;
      for (const idx of comp) genBusMw[idx] *= factor;
      genTrippedTotal += tripped;
      log.push({ kind: "generation_tripped", buses: comp.slice(), mw: tripped, factor });
    } else if (Math.abs(totalLoad - totalGen) > 0.0 && totalLoad > 0.0) {
      const factor = totalGen / totalLoad;
      for (const idx of comp) loadBusMw[idx] *= factor;
    }
  }
  return { loadShedTotal, genTrippedTotal, log };
}

function getByBus(value, busId) {
  if (value instanceof Map) return Number(value.get(busId) ?? 0.0);
  return Number(value[busId] ?? value[String(busId)] ?? 0.0);
}

export function simulateCascade(network, params) {
  const {
    generation_by_bus_mw,
    load_by_bus_mw,
    outaged_branches = [],
    config = DEFAULT_CASCADE_CONFIG,
  } = params;
  const networkCase = network.case ? network.case : network;
  const busIdx = busIndexMap(network);
  const nBus = networkCase.buses.length;
  const genBus = networkCase.buses.map((bus) => getByBus(generation_by_bus_mw, bus.id));
  const loadBus = networkCase.buses.map((bus) => getByBus(load_by_bus_mw, bus.id));
  const initialLoad = loadBus.reduce((a, b) => a + b, 0.0);
  const active = [];
  networkCase.branches.forEach((branch, index) => {
    if (branch.status === 1) active.push(index);
  });
  const outages = [...new Set(outaged_branches.map(Number))].sort((a, b) => a - b);
  for (const outage of outages) {
    const idx = active.indexOf(outage);
    if (idx < 0) throw new Error(`branch ${outage} is not active in the base case`);
    active.splice(idx, 1);
  }
  const overloadStart = new Map();
  const events = [];
  let currentTime = 0.0;
  let totalLoadShed = 0.0;
  let totalGenTripped = 0.0;
  let conservationMax = 0.0;
  let finalFlows = {};
  let finalComponents = [];
  let steps = 0;
  let stable = false;
  const balanceLog = [];

  while (steps <= config.max_cascade_steps) {
    steps += 1;
    const edges = active.map((pos) => [
      busIdx.get(networkCase.branches[pos].fbus),
      busIdx.get(networkCase.branches[pos].tbus),
    ]);
    const components = connectedComponents(nBus, edges);
    const balanced = ensureBalanced(components, genBus, loadBus, config.balance_tol_mw);
    if (balanced.loadShedTotal > 0.0 || balanced.genTrippedTotal > 0.0) {
      totalLoadShed += balanced.loadShedTotal;
      totalGenTripped += balanced.genTrippedTotal;
      balanceLog.push(...balanced.log);
      events.push({
        kind: "balance",
        time_s: currentTime,
        tripped_branches: [],
        cumulative_load_shed_mw: totalLoadShed,
        cumulative_generation_tripped_mw: totalGenTripped,
        islands: components.length,
      });
    }
    for (const comp of components) {
      let gen = 0.0;
      let load = 0.0;
      for (const idx of comp) {
        gen += genBus[idx];
        load += loadBus[idx];
      }
      conservationMax = Math.max(conservationMax, Math.abs(gen - load));
    }
    const injections = genBus.map((value, idx) => value - loadBus[idx]);
    const balanceTol = Math.max(1e-4, 10.0 * config.balance_tol_mw);
    const dc = dcPowerFlow(network, injections, active, balanceTol);
    const matrices = buildDcMatrices(network, active);
    // Compute angles again in bus order from angles_by_bus.
    const thetaBus = networkCase.buses.map((bus) => dc.angles_by_bus[String(bus.id)]);
    for (let row = 0; row < nBus; row += 1) {
      let reconstructed = 0.0;
      for (let col = 0; col < nBus; col += 1) {
        reconstructed += matrices.b_bus[row][col] * thetaBus[col];
      }
      conservationMax = Math.max(conservationMax, Math.abs(reconstructed - injections[row]));
    }
    finalFlows = {};
    dc.active_branches.forEach((pos, k) => {
      finalFlows[pos] = dc.flows_mw[k];
    });
    finalComponents = components;
    const deadlines = new Map();
    for (const pos of active) {
      const branch = networkCase.branches[pos];
      const flow = Math.abs(finalFlows[pos]);
      const duration = overloadDurationS(flow, {
        rate_a: branch.rate_a,
        rate_b: branch.rate_b,
        rate_c: branch.rate_c,
        config,
      });
      if (duration === null) {
        overloadStart.delete(pos);
        continue;
      }
      if (!overloadStart.has(pos)) overloadStart.set(pos, currentTime);
      deadlines.set(pos, overloadStart.get(pos) + duration);
    }
    if (deadlines.size === 0) {
      stable = true;
      break;
    }
    let nextTime = Infinity;
    for (const deadline of deadlines.values()) {
      if (deadline < nextTime) nextTime = deadline;
    }
    // A timer that is already used up trips now; the clock never runs backwards.
    nextTime = Math.max(currentTime, nextTime);
    const tripping = [];
    for (const [pos, deadline] of deadlines.entries()) {
      if (deadline <= nextTime + 1e-9) tripping.push(pos);
    }
    tripping.sort((a, b) => a - b);
    currentTime = nextTime;
    for (const pos of tripping) {
      const idx = active.indexOf(pos);
      if (idx >= 0) active.splice(idx, 1);
      overloadStart.delete(pos);
    }
    events.push({
      kind: "line_trip",
      time_s: currentTime,
      tripped_branches: tripping.slice(),
      tripped_branch_ids: tripping.map((pos) => ({
        position: pos,
        from_bus: networkCase.branches[pos].fbus,
        to_bus: networkCase.branches[pos].tbus,
      })),
      cumulative_load_shed_mw: totalLoadShed,
      cumulative_generation_tripped_mw: totalGenTripped,
      islands: components.length,
    });
  }

  const servedLoad = loadBus.reduce((a, b) => a + b, 0.0);
  const islands = finalComponents.map((comp) => {
    let gen = 0.0;
    let load = 0.0;
    for (const idx of comp) {
      gen += genBus[idx];
      load += loadBus[idx];
    }
    return {
      bus_ids: comp.map((idx) => networkCase.buses[idx].id),
      generation_mw: gen,
      served_load_mw: load,
      balance_mw: gen - load,
    };
  });
  const trippedBranches = [];
  for (const event of events) {
    if (event.kind === "line_trip") trippedBranches.push(...event.tripped_branches);
  }
  return {
    outaged_branches: outages,
    stable,
    steps: steps - 1,
    cascade_time_s: currentTime,
    initial_load_mw: initialLoad,
    served_load_mw: servedLoad,
    load_shed_mw: initialLoad - servedLoad,
    load_shed_by_proportional_balancing_mw: totalLoadShed,
    generation_tripped_mw: totalGenTripped,
    tripped_branches: trippedBranches,
    events,
    islands,
    n_islands: islands.length,
    final_branch_flows_mw: finalFlows,
    conservation_max_mw: conservationMax,
    balance_log: balanceLog,
  };
}

export function allN1(network) {
  const networkCase = network.case ? network.case : network;
  const active = [];
  networkCase.branches.forEach((branch, index) => {
    if (branch.status === 1) active.push(index);
  });
  return active.map((pos) => [pos]);
}

export function allN2(network) {
  const networkCase = network.case ? network.case : network;
  const active = [];
  networkCase.branches.forEach((branch, index) => {
    if (branch.status === 1) active.push(index);
  });
  const pairs = [];
  for (let i = 0; i < active.length; i += 1) {
    for (let j = i + 1; j < active.length; j += 1) {
      pairs.push([active[i], active[j]]);
    }
  }
  return pairs;
}
