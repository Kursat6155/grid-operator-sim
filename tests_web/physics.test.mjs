import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { simulateFrequency, minFrequency } from "../web/js/physics/frequency.js";
import { dcPowerFlow, connectedComponents, busIndexMap } from "../web/js/physics/dcflow.js";
import { simulateCascade } from "../web/js/physics/cascade.js";
import { overloadDurationS } from "../web/js/physics/overload.js";
import { simulateVoltage } from "../web/js/physics/voltage.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const DATA = join(HERE, "..", "web", "data");
const loadJson = (name) => JSON.parse(readFileSync(join(DATA, name), "utf8"));

const network = loadJson("network.json");

function stormDispatchMaps(entry, busIds) {
  const generation = {};
  const load = {};
  busIds.forEach((id, idx) => {
    generation[id] = Number(entry.gen_by_bus_mw[idx] ?? 0.0);
    load[id] = Number(entry.load_by_bus_mw[idx] ?? 0.0);
  });
  return { generation, load };
}

test("frequency vectors agree with Python at every stored second", () => {
  const payload = loadJson("vectors_frequency.json");
  assert.ok(payload.cases.length >= 5);
  let sawStatic = false;
  let sawLfdd = false;
  for (const vector of payload.cases) {
    const trace = simulateFrequency(vector.duration_s, vector);
    const expected = vector.expected;
    assert.equal(trace.times.length, expected.times.length, vector.name);
    assert.equal(trace.frequency_hz.length, expected.frequency_hz.length, vector.name);
    let maxDiff = 0;
    for (let i = 0; i < expected.times.length; i += 1) {
      assert.ok(
        Math.abs(trace.times[i] - expected.times[i]) < 1e-9,
        `${vector.name} time ${i}`,
      );
      const diff = Math.abs(trace.frequency_hz[i] - expected.frequency_hz[i]);
      if (diff > maxDiff) maxDiff = diff;
      assert.ok(
        diff < 1e-6,
        `${vector.name} t=${expected.times[i]} diff=${diff} js=${trace.frequency_hz[i]} py=${expected.frequency_hz[i]}`,
      );
    }
    assert.ok(maxDiff < 1e-6, `${vector.name} max diff ${maxDiff}`);
    if (expected.static_trigger_time_s !== null) {
      sawStatic = true;
      assert.ok(
        Math.abs((trace.static_trigger_time_s ?? NaN) - expected.static_trigger_time_s) <
          1e-9,
        `${vector.name} static trigger time`,
      );
    }
    if (expected.lfdd_trigger_time_s !== null) {
      sawLfdd = true;
      assert.ok(
        Math.abs((trace.lfdd_trigger_time_s ?? NaN) - expected.lfdd_trigger_time_s) < 1e-9,
        `${vector.name} lfdd trigger time`,
      );
    }
  }
  assert.ok(sawStatic, "at least one vector triggers a static block");
  assert.ok(sawLfdd, "at least one vector trips low frequency demand disconnection");
});

test("voltage vectors agree with Python within 1e-6 kV and trips exactly", () => {
  const payload = loadJson("vectors_voltage.json");
  assert.equal(payload.measures.length, 12);
  assert.equal(payload.parameters.groups_gw.length, 8);
  assert.equal(payload.parameters.thresholds_kv.length, 8);
  let sawTrip = false;
  let sawCascade = false;
  let maxDiff = 0;
  for (const measure of payload.measures) {
    const trace = simulateVoltage(measure.config);
    assert.equal(trace.times_s.length, 901, measure.name);
    assert.equal(measure.times_s.length, 91, measure.name);
    assert.equal(measure.voltages_kv.length, 91, measure.name);
    assert.equal(trace.trip_times_s.length, measure.trip_times_s.length, measure.name);
    for (let idx = 0; idx < measure.trip_times_s.length; idx += 1) {
      assert.equal(
        trace.trip_times_s[idx],
        measure.trip_times_s[idx],
        `${measure.name} trip time group ${idx}`,
      );
    }
    assert.equal(trace.first_trip_s, measure.first_trip_s, `${measure.name} first trip`);
    assert.ok(
      Math.abs(trace.lost_mw - measure.lost_mw) < 1e-6,
      `${measure.name} lost MW`,
    );
    assert.equal(trace.reactors_connected, measure.reactors_connected, `${measure.name} reactors`);
    for (let i = 0; i < measure.times_s.length; i += 1) {
      const index = Math.round(measure.times_s[i] / 0.1);
      const diff = Math.abs(trace.voltages_kv[index] - measure.voltages_kv[i]);
      if (diff > maxDiff) maxDiff = diff;
      assert.ok(
        diff < 1e-6,
        `${measure.name} t=${measure.times_s[i]} diff=${diff} js=${trace.voltages_kv[index]} py=${measure.voltages_kv[i]}`,
      );
    }
    if (measure.lost_mw > 0) sawTrip = true;
    if (measure.lost_mw > 355 + 1e-9) sawCascade = true;
  }
  assert.ok(sawTrip && sawCascade);
  assert.ok(maxDiff < 1e-6);
  console.log(`DESIGN voltage: 12 measures maxDiff=${maxDiff} kV trips exact`);
});

test("network vectors agree with Python and include islands", () => {
  const payload = loadJson("vectors_network.json");
  assert.ok(payload.cases.length >= 20);
  let islandCases = 0;
  let maxDiffAll = 0;
  for (const vector of payload.cases) {
    const result = dcPowerFlow(network, vector.injections_mw, vector.active_branches);
    assert.equal(result.flows_mw.length, vector.expected.flows_mw.length, vector.name);
    if (result.components.length > 1) islandCases += 1;
    assert.deepEqual(result.components, vector.expected.components, `${vector.name} components`);
    for (let i = 0; i < result.flows_mw.length; i += 1) {
      const diff = Math.abs(result.flows_mw[i] - vector.expected.flows_mw[i]);
      if (diff > maxDiffAll) maxDiffAll = diff;
      assert.ok(
        diff < 1e-6,
        `${vector.name} branch ${vector.active_branches[i]} diff=${diff} js=${result.flows_mw[i]} py=${vector.expected.flows_mw[i]}`,
      );
    }
  }
  assert.ok(islandCases >= 1, "at least one island case");
  assert.ok(maxDiffAll < 1e-6);
});

test("overload timer tiers match the documented rule", () => {
  const args = { rate_a: 175, rate_b: 193, rate_c: 200 };
  assert.equal(overloadDurationS(174.9, args), null);
  assert.equal(overloadDurationS(175.0, args), null);
  assert.equal(overloadDurationS(180.0, args), 900);
  assert.equal(overloadDurationS(193.0, args), 900);
  assert.equal(overloadDurationS(196.0, args), 60);
  assert.equal(overloadDurationS(200.0, args), 60);
  assert.equal(overloadDurationS(201.0, args), 1);
});

test("at least 50 N-2 cascade outcomes agree with Python", () => {
  const payload = loadJson("vectors_cascade.json");
  assert.ok(payload.cases.length >= 50);
  let cascadesWithExtraTrips = 0;
  let cascadesWithShed = 0;
  for (const vector of payload.cases) {
    const result = simulateCascade(network, {
      generation_by_bus_mw: payload.generation_by_bus_mw,
      load_by_bus_mw: payload.load_by_bus_mw,
      outaged_branches: vector.outaged_branches,
      config: network.cascade_config,
    });
    const expected = vector.expected;
    assert.equal(result.stable, expected.stable, `${vector.labels} stable`);
    assert.ok(
      Math.abs(result.load_shed_mw - expected.load_shed_mw) < 1e-6,
      `${vector.labels} load shed js=${result.load_shed_mw} py=${expected.load_shed_mw}`,
    );
    assert.ok(
      Math.abs(result.generation_tripped_mw - expected.generation_tripped_mw) < 1e-6,
      `${vector.labels} generation tripped`,
    );
    assert.ok(
      Math.abs(result.served_load_mw - expected.served_load_mw) < 1e-6,
      `${vector.labels} served load`,
    );
    assert.ok(
      Math.abs(result.cascade_time_s - expected.cascade_time_s) < 1e-6,
      `${vector.labels} cascade time js=${result.cascade_time_s} py=${expected.cascade_time_s}`,
    );
    assert.equal(result.n_islands, expected.n_islands, `${vector.labels} islands`);
    assert.deepEqual(
      result.tripped_branches,
      expected.tripped_branches,
      `${vector.labels} tripped branches`,
    );
    const lineEvents = result.events
      .filter((e) => e.kind === "line_trip")
      .map((e) => ({ time_s: e.time_s, tripped_branches: e.tripped_branches }));
    assert.equal(lineEvents.length, expected.line_events.length, `${vector.labels} event count`);
    for (let i = 0; i < lineEvents.length; i += 1) {
      assert.ok(
        Math.abs(lineEvents[i].time_s - expected.line_events[i].time_s) < 1e-6,
        `${vector.labels} event ${i} time`,
      );
      assert.deepEqual(
        lineEvents[i].tripped_branches,
        expected.line_events[i].tripped_branches,
        `${vector.labels} event ${i} branches`,
      );
    }
    if (result.tripped_branches.length > 0) cascadesWithExtraTrips += 1;
    if (result.load_shed_mw > 0) cascadesWithShed += 1;
  }
  assert.ok(cascadesWithExtraTrips >= 1);
  assert.ok(cascadesWithShed >= 1);
});

test("storm failure cascades agree with Python on at least 20 exported dispatches", () => {
  const payload = loadJson("vectors_storm_cascade.json");
  assert.ok(payload.cases.length >= 20);
  const level = network.level5;
  const busIds = level.dispatch_bus_ids;
  const lookup = {};
  for (const policy of ["O1", "O2"]) {
    lookup[policy] = new Map(
      level.dispatch[policy].map((entry) => [`${entry.mask}|${entry.load_idx}`, entry]),
    );
  }
  let o1ShedCases = 0;
  let noShedCases = 0;
  let sawO2 = 0;
  for (const vector of payload.cases) {
    const entry = lookup[vector.policy].get(`${vector.mask}|${vector.load_idx}`);
    assert.ok(entry, `${vector.name} dispatch exists`);
    const maps = stormDispatchMaps(entry, busIds);
    const result = simulateCascade(network, {
      generation_by_bus_mw: maps.generation,
      load_by_bus_mw: maps.load,
      outaged_branches: vector.outaged_branches,
      config: network.cascade_config,
    });
    const expected = vector.expected;
    assert.equal(result.stable, expected.stable, `${vector.name} stable`);
    assert.ok(
      Math.abs(result.load_shed_mw - expected.load_shed_mw) < 1e-6,
      `${vector.name} load shed js=${result.load_shed_mw} py=${expected.load_shed_mw}`,
    );
    assert.ok(
      Math.abs(result.initial_load_mw - expected.initial_load_mw) < 1e-6,
      `${vector.name} initial load`,
    );
    assert.ok(
      Math.abs(result.served_load_mw - expected.served_load_mw) < 1e-6,
      `${vector.name} served load`,
    );
    assert.ok(
      Math.abs(result.generation_tripped_mw - expected.generation_tripped_mw) < 1e-6,
      `${vector.name} generation tripped`,
    );
    assert.ok(
      Math.abs(result.cascade_time_s - expected.cascade_time_s) < 1e-6,
      `${vector.name} cascade time`,
    );
    assert.equal(result.n_islands, expected.n_islands, `${vector.name} islands`);
    assert.deepEqual(
      result.tripped_branches,
      expected.tripped_branches,
      `${vector.name} tripped branches`,
    );
    const lineEvents = result.events
      .filter((event) => event.kind === "line_trip")
      .map((event) => ({ time_s: event.time_s, tripped_branches: event.tripped_branches }));
    assert.equal(lineEvents.length, expected.line_events.length, `${vector.name} events`);
    for (let i = 0; i < lineEvents.length; i += 1) {
      assert.ok(
        Math.abs(lineEvents[i].time_s - expected.line_events[i].time_s) < 1e-6,
        `${vector.name} event ${i} time`,
      );
      assert.deepEqual(
        lineEvents[i].tripped_branches,
        expected.line_events[i].tripped_branches,
        `${vector.name} event ${i} branches`,
      );
    }
    if (vector.policy === "O1" && result.load_shed_mw > 1e-6) o1ShedCases += 1;
    if (result.load_shed_mw <= 1e-6) noShedCases += 1;
    if (vector.policy === "O2") sawO2 += 1;
  }
  assert.ok(o1ShedCases >= 1, "includes cheapest-policy cascade losses");
  assert.ok(noShedCases >= 1, "includes stable no-shed failure cases");
  assert.ok(sawO2 >= 1, "includes secure-policy cases");
});

test("O2 never sheds load after one non-islanding failure from a secure dispatch", () => {
  const level = network.level5;
  const candidates = level.candidate_branches.map((branch) => Number(branch.position));
  const busIds = level.dispatch_bus_ids;
  const busIdx = busIndexMap(network);
  const nBus = network.case.buses.length;
  const branchByPos = new Map(
    network.case.branches.map((branch, pos) => [pos, branch]),
  );
  const allActive = [];
  network.case.branches.forEach((branch, pos) => {
    if (branch.status === 1) allActive.push(pos);
  });
  const componentCount = (outages) => {
    const active = new Set(allActive);
    for (const pos of outages) active.delete(pos);
    const edges = [];
    for (const pos of active) {
      const branch = branchByPos.get(pos);
      edges.push([busIdx.get(branch.fbus), busIdx.get(branch.tbus)]);
    }
    return connectedComponents(nBus, edges).length;
  };
  const lookup = new Map(
    level.dispatch.O2.map((entry) => [`${entry.mask}|${entry.load_idx}`, entry]),
  );
  let checked = 0;
  for (let mask = 0; mask < 64; mask += 1) {
    const outagedBase = candidates.filter((_, bit) => (mask >> bit) & 1);
    const baseComponents = componentCount(outagedBase);
    for (let loadIdx = 0; loadIdx < level.load_level_factors.length; loadIdx += 1) {
      const entry = lookup.get(`${mask}|${loadIdx}`);
      assert.ok(entry, `O2 dispatch mask=${mask} load=${loadIdx}`);
      const maps = stormDispatchMaps(entry, busIds);
      for (const failed of candidates) {
        if (outagedBase.includes(failed)) continue;
        const outaged = [...outagedBase, failed];
        if (componentCount(outaged) !== baseComponents) continue;
        checked += 1;
        const result = simulateCascade(network, {
          generation_by_bus_mw: maps.generation,
          load_by_bus_mw: maps.load,
          outaged_branches: outaged,
          config: network.cascade_config,
        });
        assert.ok(
          result.load_shed_mw < 1e-6,
          `mask=${mask} load=${loadIdx} fail=${failed} shed=${result.load_shed_mw}`,
        );
        assert.deepEqual(
          result.tripped_branches,
          [],
          `mask=${mask} load=${loadIdx} fail=${failed} tripped`,
        );
      }
    }
  }
  assert.ok(checked >= 500, `checked non-islanding O2 failures: ${checked}`);
});

test("frequency helper gives finite minima on exported vectors", () => {
  const payload = loadJson("vectors_frequency.json");
  for (const vector of payload.cases) {
    const trace = simulateFrequency(vector.duration_s, vector);
    const m = minFrequency(trace);
    assert.ok(Number.isFinite(m.minimum_hz));
    assert.ok(m.minimum_hz > 40);
    assert.ok(m.minimum_hz < 50.1);
  }
});
