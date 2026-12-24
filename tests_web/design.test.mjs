import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  createSession,
  referenceActions,
  runLevel,
  LEVEL_META,
} from "../web/js/game/index.js";
import {
  balanceDemandSchedule,
  BalanceSession,
  BALANCE_WIN_FRACTION,
} from "../web/js/game/balance.js";
import {
  evaluateBigLoss,
  BIGLOSS_LIMITS,
  BIGLOSS_BUDGET,
  BIGLOSS_TARGET_HZ,
  BIGLOSS_ROCOF_LIMIT_HZ_PER_S,
} from "../web/js/game/bigloss.js";
import {
  evaluateAug9,
  AUG9_LIMITS,
  AUG9_BUDGET,
  AUG9_TARGET_HZ,
  Aug9Session,
} from "../web/js/game/aug9.js";
import {
  NetworkLevelSession,
  networkReferenceActions,
  NETWORK_LEVEL_DURATION_S,
} from "../web/js/game/networkLevel.js";
import { buildMapLayout } from "../web/js/ui/networkMap.js";
import {
  StormSession,
  stormBaselines,
  stormSchedule,
  onlineStormRule,
} from "../web/js/game/storm.js";
import { makeRng } from "../web/js/physics/random.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const DATA_DIR = join(HERE, "..", "web", "data");
const loadJson = (name) => JSON.parse(readFileSync(join(DATA_DIR, name), "utf8"));
const DATA = {
  network: loadJson("network.json"),
  gb2019: loadJson("gb2019.json"),
  reference: loadJson("reference.json"),
};
const SEEDS = Array.from({ length: 20 }, (_, i) => i + 1);

function runStormWithActions(seed, actions) {
  const session = new StormSession(seed, DATA, { skipBaseline: true });
  const sorted = actions
    .map((action, index) => ({ action, index }))
    .sort(
      (a, b) =>
        Number(a.action.t ?? 0) - Number(b.action.t ?? 0) || a.index - b.index,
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
  return session.result;
}

test("level 1: seeded demand, forecast with uncertainty, reaction timing and no future trace", () => {
  const schedules = new Set();
  let refSum = 0;
  let late3Sum = 0;
  for (const seed of SEEDS) {
    schedules.add(JSON.stringify(balanceDemandSchedule(seed)));
    const nothing = runLevel("balance", seed, [], DATA);
    assert.equal(nothing.won, false, `balance do-nothing seed ${seed}`);
    const ref = runLevel("balance", seed, referenceActions("balance", seed, DATA), DATA);
    assert.equal(ref.won, true, `balance reference seed ${seed}`);
    assert.ok(ref.score >= 95, `balance perfect score about 100 on seed ${seed}: ${ref.score}`);
    refSum += ref.score;
    const late3 = runLevel(
      "balance",
      seed,
      referenceActions("balance", seed, DATA).map((a) => ({ ...a, t: a.t + 3 })),
      DATA,
    );
    assert.ok(late3.score < ref.score, `balance 3 s late lower seed ${seed}`);
    late3Sum += late3.score;
    const late8 = runLevel(
      "balance",
      seed,
      referenceActions("balance", seed, DATA).map((a) => ({ ...a, t: a.t + 8 })),
      DATA,
    );
    assert.equal(late8.won, false, `balance 8 s late loses seed ${seed}`);
    const session = createSession("balance", seed, DATA);
    const view = session.getView();
    assert.ok(view.trace.times.length === 1 && view.trace.times[0] <= view.time + 1e-9);
    assert.ok(view.forecast.points.length > 1);
    for (const pt of view.forecast.points) {
      assert.ok(pt.low_mw <= pt.nominal_mw && pt.nominal_mw <= pt.high_mw);
    }
    assert.ok(
      view.forecast.points[view.forecast.points.length - 1].high_mw -
        view.forecast.points[view.forecast.points.length - 1].low_mw >
        view.forecast.points[0].high_mw - view.forecast.points[0].low_mw,
    );
    for (let i = 0; i < 100; i += 1) session.step();
    const mid = session.getView();
    assert.ok(mid.trace.times.every((t) => t <= mid.time + 1e-9));
    assert.ok(mid.demand_events.every((e) => e.time_s <= mid.time + 1e-9));
  }
  assert.ok(schedules.size >= 18, "demand events change with seed");
  const refAvg = refSum / SEEDS.length;
  const late3Avg = late3Sum / SEEDS.length;
  assert.ok(refAvg >= 98, `perfect average ${refAvg}`);
  assert.ok(refAvg - late3Avg >= 5, `3 s late clearly lower: ${refAvg} vs ${late3Avg}`);
  console.log(
    `DESIGN balance: refAvg=${refAvg.toFixed(1)} late3Avg=${late3Avg.toFixed(1)} doNothingWins=0/20`,
  );
});

test("level 2: 5 to 25% of affordable choices win and cheapest winner uses >=3 resources", () => {
  const keys = ["inertia_gva_s", "dynamic_mw", "enhanced_mw", "static_mw"];
  let affordable = 0;
  let winners = 0;
  const winningList = [];
  const limits = BIGLOSS_LIMITS;
  for (let I = limits.inertia_gva_s.min; I <= limits.inertia_gva_s.max; I += limits.inertia_gva_s.step) {
    for (let d = limits.dynamic_mw.min; d <= limits.dynamic_mw.max; d += limits.dynamic_mw.step) {
      for (let e = limits.enhanced_mw.min; e <= limits.enhanced_mw.max; e += limits.enhanced_mw.step) {
        for (let s = limits.static_mw.min; s <= limits.static_mw.max; s += limits.static_mw.step) {
          const cost = I * 5 + d * 2 + e * 2 + s * 2;
          if (cost > BIGLOSS_BUDGET + 1e-9) continue;
          affordable += 1;
          const cfg = { inertia_gva_s: I, dynamic_mw: d, enhanced_mw: e, static_mw: s };
          const ev = evaluateBigLoss(cfg);
          if (ev.won) {
            winners += 1;
            winningList.push({
              ...cfg,
              cost,
              resources: keys.filter((k) => cfg[k] > 0).length,
            });
          }
        }
      }
    }
  }
  const share = winners / affordable;
  assert.ok(share >= 0.05 && share <= 0.25, `winning share ${share}`);
  winningList.sort((a, b) => a.cost - b.cost || b.resources - a.resources);
  assert.ok(winningList[0].resources >= 3, "cheapest winner uses at least three resources");
  assert.equal(BIGLOSS_TARGET_HZ, 49.2);
  assert.equal(BIGLOSS_ROCOF_LIMIT_HZ_PER_S, 0.125);
  for (const seed of SEEDS) {
    const nothing = runLevel("bigloss", seed, [], DATA);
    assert.equal(nothing.won, false);
    const ref = runLevel("bigloss", seed, referenceActions("bigloss", seed, DATA), DATA);
    assert.equal(ref.won, true);
    const session = createSession("bigloss", seed, DATA);
    const view = session.getView();
    assert.ok(view.trace.times.length === 1 && view.trace.times[0] <= 1e-9);
    assert.ok(view.result === null && view.minimum_hz === 50);
  }
  console.log(
    `DESIGN bigloss: affordable=${affordable} winners=${winners} share=${(share * 100).toFixed(1)}% cheapest=${JSON.stringify(winningList[0])} refWins=20/20 doNothingWins=0/20`,
  );
});

test("level 3: 180 s, revealed-only view, meaningful budget and timed pumped storage", () => {
  assert.equal(AUG9_TARGET_HZ, 48.8);
  assert.equal(AUG9_BUDGET, 1200);
  const refCfg = {
    extra_inertia_gva_s: 0,
    extra_fast_mw: 0,
    pumped_mw: 300,
    pumped_start_s: 40,
  };
  const refEval = evaluateAug9(refCfg, DATA.gb2019);
  assert.equal(refEval.won, true);
  assert.equal(refEval.cost, 600);
  const latePump = evaluateAug9({ ...refCfg, pumped_start_s: 120 }, DATA.gb2019);
  assert.equal(latePump.won, false, "pumped storage timing matters");
  const base = evaluateAug9({}, DATA.gb2019);
  assert.equal(base.won, false);
  // Sample affordable choices.
  let sampled = 0;
  let sampleWins = 0;
  for (let I = 0; I <= 120; I += 40) {
    for (let F = 0; F <= 320; F += 80) {
      for (let P = 0; P <= 300; P += 100) {
        for (let t = 0; t <= 120; t += 30) {
          const cfg = {
            extra_inertia_gva_s: I,
            extra_fast_mw: F,
            pumped_mw: P,
            pumped_start_s: t,
          };
          const cost = I * 3 + F * 4 + P * 2;
          if (cost > AUG9_BUDGET + 1e-9) continue;
          sampled += 1;
          if (evaluateAug9(cfg, DATA.gb2019).won) sampleWins += 1;
        }
      }
    }
  }
  assert.ok(sampleWins > 0 && sampleWins < sampled);

  for (const seed of SEEDS) {
    const nothing = runLevel("aug9", seed, [], DATA);
    assert.equal(nothing.won, false);
    const ref = runLevel("aug9", seed, referenceActions("aug9", seed, DATA), DATA);
    assert.equal(ref.won, true);
    const session = new Aug9Session(seed, DATA);
    const initial = session.getView();
    assert.equal(initial.result, null);
    assert.ok(initial.trace.times.every((t) => t <= initial.time + 1e-9));
    assert.ok(initial.observed.times.every((t) => t <= initial.time + 1e-9));
    assert.ok(initial.observed.times.length < 5, "recorded curve hidden before it happens");
    assert.ok(initial.minimum_hz > 49.9, "minimum so far is not the final 48.8 nadir");
    assert.equal(initial.lfdd_triggered_so_far, false);
    for (let i = 0; i < 600; i += 1) session.step(); // 60 s
    const mid = session.getView();
    assert.ok(mid.trace.times.every((t) => t <= mid.time + 1e-9));
    assert.ok(mid.observed.times.every((t) => t <= mid.time + 1e-9));
    assert.ok(mid.observed.times.length <= 61);
    const minRevealed = Math.min(...mid.observed.frequency_hz);
    assert.ok(Math.abs(mid.recorded_minimum_hz - minRevealed) < 1e-9);
    assert.ok(mid.minimum_hz >= minRevealed - 1e-9);
  }
  console.log(
    `DESIGN aug9: sampled=${sampled} winners=${sampleWins} share=${((100 * sampleWins) / sampled).toFixed(1)}% refWins=20/20 doNothingWins=0/20`,
  );
});

test("level 4: sequence, seeded second failure, 60 s tier, ramp limit and >=3 reference actions", () => {
  const baseRefActions = networkReferenceActions();
  assert.ok(baseRefActions.length >= 3);
  const secondLines = new Set();
  const secondTimes = new Set();
  let sawSixty = false;
  for (const seed of SEEDS) {
    const nothingSession = new NetworkLevelSession(seed, DATA);
    while (!nothingSession.isDone()) nothingSession.step();
    assert.equal(nothingSession.result.won, false, `network do-nothing seed ${seed}`);

    const refActions = networkReferenceActions(seed, DATA);
    assert.ok(refActions.length >= 3);
    assert.deepEqual(
      refActions.map((a) => a.type),
      ["shed", "shed", "shed"],
    );
    const ref = runLevel("network", seed, refActions, DATA);
    assert.equal(ref.won, true, `network reference seed ${seed}`);
    secondLines.add(ref.second_failure.branch_id);
    secondTimes.add(ref.second_failure.time_s);

    const two = runLevel("network", seed, refActions.slice(0, 2), DATA);
    assert.equal(two.won, false, `two actions fail seed ${seed}`);

    const session = new NetworkLevelSession(seed, DATA);
    const t0 = session.getView();
    assert.equal(t0.result, null);
    assert.ok(t0.events.length === 0);
    assert.ok(t0.outaged.length === 1 && t0.outaged[0] === 9);
    assert.ok(!("second_failure" in t0), "future second failure hidden from getView");
    assert.ok(t0.trace === undefined);
    // Walk until second failure appears; before it no failure event.
    let failureTime = null;
    let tier60Seen = false;
    let guard = 0;
    while (!session.isDone() && guard < 120) {
      guard += 1;
      session.step();
      const v = session.getView();
      const failure = v.events.find((e) => e.kind === "line_failure");
      if (failure && failureTime === null) failureTime = failure.time_s;
      if (!failureTime) {
        assert.ok(!v.events.some((e) => e.kind === "line_failure"));
      }
      if (v.overloads.some((o) => Math.abs(o.duration_s - 60) < 1e-9)) tier60Seen = true;
      if (tier60Seen && failureTime) break;
    }
    assert.ok(failureTime !== null && failureTime >= 10 && failureTime <= 16);
    assert.ok(tier60Seen, "60 s overload tier appears");
    if (tier60Seen) sawSixty = true;

    const rampSession = new NetworkLevelSession(seed, DATA);
    assert.throws(() =>
      rampSession.applyAction({ type: "transfer", from_bus: 1, to_bus: 13, mw: 25 }),
    );
    const before = rampSession.getView();
    const record = rampSession.applyAction({
      type: "transfer",
      from_bus: 1,
      to_bus: 13,
      mw: 10,
    });
    assert.equal(record.mw, 10);
    const after = rampSession.getView();
    assert.equal(after.gen[1], before.gen[1], "generation does not jump immediately");
    assert.equal(after.gen_target[1], before.gen[1] - 10, "target changes immediately");
    assert.ok(after.pending_ramp_mw === 10);
    rampSession.step();
    const ramped = rampSession.getView();
    assert.ok(ramped.gen[1] > before.gen[1] - 10 && ramped.gen[1] < before.gen[1], "output ramps at 5 MW/s");
    assert.ok(ramped.gen[1] === before.gen[1] - 5);
    assert.equal(ramped.pending_ramp_mw, 5);
  }
  assert.ok(sawSixty);
  assert.ok(secondLines.size >= 2, "second failure line depends on seed");
  assert.ok(secondTimes.size >= 2, "second failure time depends on seed");
  console.log(
    `DESIGN network: secondLines=${[...secondLines].join("/")} secondTimes=${[...secondTimes].sort((a, b) => a - b).join(",")} refWins=20/20 doNothingWins=0/20 twoActionsWins=0/20`,
  );
});

test("level 5: real cascades, exported dispatch, online reference and fair storm", () => {
  const level = DATA.network.level5;
  assert.ok(level.candidate_branches.length <= 6);
  assert.equal(level.candidate_branches.length, 6);
  assert.equal(level.dispatch.O1.length, 64 * 5);
  assert.equal(level.dispatch.O2.length, 64 * 5);
  for (const policy of ["O1", "O2"]) {
    const masks = new Set();
    const pairs = new Set();
    for (const entry of level.dispatch[policy]) {
      masks.add(entry.mask);
      pairs.add(`${entry.mask}|${entry.load_idx}`);
      const genSum = entry.gen_by_bus_mw.reduce((a, b) => a + b, 0);
      const loadSum = entry.load_by_bus_mw.reduce((a, b) => a + b, 0);
      assert.ok(Math.abs(genSum - loadSum) < 0.05, "dispatch balanced");
      assert.ok(entry.linear_generation_cost > 0);
    }
    assert.equal(masks.size, 64);
    assert.equal(pairs.size, 320);
  }
  assert.ok(
    level.dispatch.O2.some(
      (entry, index) =>
        entry.linear_generation_cost >= level.dispatch.O1[index].linear_generation_cost,
    ),
  );
  const s1 = stormSchedule(1, DATA);
  const s2 = stormSchedule(2, DATA);
  assert.notDeepEqual(
    s1.map((f) => [f.branch_id, f.time_h, f.repair_h]),
    s2.map((f) => [f.branch_id, f.time_h, f.repair_h]),
    "failure times and repairs depend on the storm number",
  );
  assert.equal(s1.length, 3);
  for (const failure of s1) {
    assert.ok(failure.time_h >= 0.25 && failure.time_h <= 167);
    assert.ok(failure.repair_h >= 1);
  }
  assert.ok(level.second_crew_cost_usd > 0);
  const sampleRule = onlineStormRule({
    outages: [27],
    queue: [
      { id: 1, branch_pos: 22, state: "waiting", repair_h: 20, arrival_h: 60 },
      { id: 0, branch_pos: 21, state: "waiting", repair_h: 12, arrival_h: 59 },
    ],
    second_crew_hired: false,
    load_forecast: [],
  });
  assert.equal(sampleRule.policy, "secure");
  assert.deepEqual(sampleRule.order, [21, 22]);
  assert.equal(sampleRule.hire, true);

  const STORM_SEEDS = Array.from({ length: 40 }, (_, index) => index + 1);
  let cheapBest = 0;
  let secureBest = 0;
  let dnWins = 0;
  let refWins = 0;
  let orderDiff = 0;
  const forward = [1, 20, 21, 22, 26, 27];
  const reverse = forward.slice().reverse();
  let randomSample = 0;
  let randomWins = 0;
  const randomRng = makeRng(20261224, 77, 19);
  const refScores = [];
  const refObjectives = [];
  for (const seed of STORM_SEEDS) {
    const baselines = stormBaselines(seed, DATA);
    if (baselines.cheap.objective_cost_usd < baselines.secure.objective_cost_usd - 1e-3) {
      cheapBest += 1;
    } else if (
      baselines.secure.objective_cost_usd <
      baselines.cheap.objective_cost_usd - 1e-3
    ) {
      secureBest += 1;
    }
    const doNothing = runLevel("storm", seed, [], DATA);
    if (doNothing.won) dnWins += 1;
    assert.equal(doNothing.won, false, `storm do-nothing seed ${seed}`);

    const refActions = referenceActions("storm", seed, DATA);
    const ref = runLevel("storm", seed, refActions, DATA);
    if (ref.won) {
      refWins += 1;
      refScores.push(ref.score);
      refObjectives.push(ref.objective_cost_usd);
    }
    assert.equal(ref.objective_cost_usd, runStormWithActions(seed, refActions).objective_cost_usd);

    const rF = runStormWithActions(seed, [{ t: 0, type: "priority", order: forward }]);
    const rR = runStormWithActions(seed, [{ t: 0, type: "priority", order: reverse }]);
    if (Math.abs(rF.objective_cost_usd - rR.objective_cost_usd) > 1e-3) orderDiff += 1;

    const bestBaseline = Math.min(
      baselines.cheap.objective_cost_usd,
      baselines.secure.objective_cost_usd,
    );
    for (let k = 0; k < 5; k += 1) {
      const actions = [];
      if (randomRng.next() < 0.5) {
        actions.push({ t: 0, type: "policy", value: randomRng.next() < 0.5 ? "cheap" : "secure" });
      }
      const order = randomRng.shuffle(forward);
      actions.push({ t: 0, type: "priority", order });
      if (randomRng.next() < 0.5) actions.push({ t: 0, type: "hire_crew" });
      randomSample += 1;
      if (
        runStormWithActions(seed, actions).objective_cost_usd <
        bestBaseline - 1e-4
      ) {
        randomWins += 1;
      }
    }

    // No future view: failures and queue only up to current time.
    const session = createSession("storm", seed, DATA);
    const t0 = session.getView();
    assert.equal(t0.result, null);
    assert.equal(t0.failures.length, 0);
    assert.equal(t0.failure_log.length, 0);
    assert.ok(!("schedule" in t0));
    assert.ok(!("outlook" in t0));
    assert.equal(t0.queue.length, 0);
    assert.ok(!("failures" in t0) || t0.failures.length === 0);
    for (let i = 0; i < 200; i += 1) session.step(); // 50 h
    const early = session.getView();
    assert.equal(early.failures.length, 1, `storm 50 h reveal seed ${seed}`);
    assert.ok(early.failures.every((f) => f.time_h <= early.time + 1e-9));
    assert.ok(early.queue.every((j) => j.arrival_h <= early.time + 1e-9));
  }
  assert.ok(cheapBest > 0 && secureBest > 0, `neither baseline best for all seeds: cheap=${cheapBest} secure=${secureBest}`);
  assert.ok(orderDiff > 10, `repair order changes result on many seeds: ${orderDiff}/40`);
  assert.equal(dnWins, 0);
  const refShare = refWins / STORM_SEEDS.length;
  assert.ok(refShare >= 0.6 && refShare <= 0.9, `online reference wins 60-90%: ${refWins}/40`);
  const randomShare = randomWins / randomSample;
  assert.ok(randomShare <= 0.25, `random plans win at most 25%: ${randomWins}/${randomSample}`);
  const meanRefScore = refScores.reduce((a, b) => a + b, 0) / refScores.length;
  const meanRefObj = refObjectives.reduce((a, b) => a + b, 0) / refObjectives.length;
  console.log(
    `DESIGN storm: cheapBest=${cheapBest}/40 secureBest=${secureBest}/40 orderDiff=${orderDiff}/40 refWins=${refWins}/40 random=${randomWins}/${randomSample} (${(randomShare * 100).toFixed(1)}%) doNothingWins=${dnWins}/40 refMeanScore=${meanRefScore.toFixed(1)} refMeanObj=$${(meanRefObj / 1e6).toFixed(2)}M`,
  );
});

test("map labels avoid buses and each other and show only key loading labels", () => {
  const boxOverlaps = (a, b) =>
    !(a.x + a.w < b.x || b.x + b.w < a.x || a.y + a.h < b.y || b.y + b.h < a.y);
  const boxHitsBus = (box, bus) => {
    const nx = Math.max(box.x, Math.min(bus.x, box.x + box.w));
    const ny = Math.max(box.y, Math.min(bus.y, box.y + box.h));
    const dx = nx - bus.x;
    const dy = ny - bus.y;
    return dx * dx + dy * dy < (bus.r + 3) * (bus.r + 3);
  };
  const views = [];
  for (const seed of [1, 2, 3]) {
    const session = new NetworkLevelSession(seed, DATA);
    for (const t of [0, 30, 120]) {
      while (session.time < t) session.step();
      const view = session.getView();
      views.push({
        view,
        options: { selectedBus: null, showAllLabels: false },
      });
      views.push({
        view,
        options: { selectedBus: null, showAllLabels: true },
      });
      views.push({ view, options: { selectedBus: 12, showAllLabels: false } });
    }
    const storm = new StormSession(seed, DATA, { skipBaseline: true });
    for (const t of [0, 42, 62]) {
      while (storm.time < t) storm.step();
      views.push({
        view: storm.getView(),
        options: { selectedBus: null, showAllLabels: false },
      });
    }
  }
  for (const compact of [false, true]) {
    for (const item of views) {
      const layout = buildMapLayout(DATA.network, item.view, {
        ...item.options,
        compact,
      });
      const labels = [];
      for (const line of layout.lines) {
        if (line.label) labels.push(line.label.box);
        if (line.loadingLabel) {
          labels.push(line.loadingLabel.box);
          const selected = item.options.selectedBus !== null;
          const onSelected =
            selected &&
            (Number(line.branch.fbus) === item.options.selectedBus ||
              Number(line.branch.tbus) === item.options.selectedBus);
          assert.ok(
            item.options.showAllLabels ||
              line.isOverload ||
              line.ratio > 0.70 ||
              onSelected,
            `unexpected loading label on branch ${line.branch.position}`,
          );
        }
        if (line.overloadTag) labels.push(line.overloadTag.box);
      }
      assert.ok(labels.length > 0, "map has labels");
      for (let i = 0; i < labels.length; i += 1) {
        const box = labels[i];
        assert.ok(
          box.x >= 0 &&
            box.y >= 0 &&
            box.x + box.w <= layout.width + 1e-6 &&
            box.y + box.h <= layout.height + 1e-6,
          "label stays inside the map",
        );
        for (const bus of layout.buses) {
          assert.equal(boxHitsBus(box, bus), false, "label overlaps a bus");
        }
        for (let j = i + 1; j < labels.length; j += 1) {
          assert.equal(boxOverlaps(box, labels[j]), false, "labels overlap");
        }
      }
      for (const line of layout.lines) {
        if (line.kind !== "active") continue;
        assert.ok(/line \d+-\d+/.test(line.title), line.title);
      }
    }
  }
  const initial = new NetworkLevelSession(1, DATA).getView();
  const selected = buildMapLayout(DATA.network, initial, {
    selectedBus: 12,
    showAllLabels: false,
    compact: false,
  });
  const selectedLines = selected.lines.filter(
    (line) =>
      line.kind === "active" &&
      (Number(line.branch.fbus) === 12 || Number(line.branch.tbus) === 12),
  );
  assert.ok(selectedLines.length >= 2);
  assert.ok(selectedLines.every((line) => line.loadingLabel), "selected bus lines labelled");
  const hidden = buildMapLayout(DATA.network, initial, {
    selectedBus: null,
    showAllLabels: false,
    compact: false,
  });
  assert.ok(
    hidden.lines.some(
      (line) => line.kind === "active" && line.ratio <= 0.70 && !line.loadingLabel,
    ),
    "low-loading lines are unlabelled by default",
  );
  const all = buildMapLayout(DATA.network, initial, {
    selectedBus: null,
    showAllLabels: true,
    compact: false,
  });
  assert.ok(
    all.lines.filter((line) => line.kind === "active" && line.loadingLabel).length >
      hidden.lines.filter((line) => line.kind === "active" && line.loadingLabel).length,
    "the toggle shows more labels",
  );
});

test("design presentation checks: mobile header, chart text, legend match, no filler, hints and explanation", () => {
  const html = readFileSync(join(HERE, "..", "web", "index.html"), "utf8");
  const css = readFileSync(join(HERE, "..", "web", "styles.css"), "utf8");
  const main = readFileSync(join(HERE, "..", "web", "js", "ui", "main.js"), "utf8");
  const map = readFileSync(join(HERE, "..", "web", "js", "ui", "networkMap.js"), "utf8");
  const charts = readFileSync(join(HERE, "..", "web", "js", "ui", "charts.js"), "utf8");
  assert.ok(!html.includes("Grid operator lab"));
  assert.ok(!html.includes("Short sentences, one goal, at most three new ideas."));
  assert.ok(!html.includes("five-minute"));
  assert.ok(html.includes("two-minute"));
  assert.ok(html.includes("Scenario 1"));
  assert.ok(html.includes("New scenario"));
  assert.ok(html.includes('id="clock-label"'));
  assert.ok(!html.includes("Seed 1"));
  assert.ok(!html.includes("seeded"));
  for (const banned of ["EENS", "LFDD", "RoCoF", "fixed reference", "operator inputs account", "rate A", "rate B"]) {
    assert.ok(!html.includes(banned), `HTML main screen contains ${banned}`);
  }
  for (const meta of Object.values(LEVEL_META)) {
    const words = meta.goal.trim().split(/\s+/);
    assert.ok(words.length <= 16, `${meta.id} goal has ${words.length} words`);
    for (const banned of ["seeded", "Seed", "EENS", "LFDD", "RoCoF", "fixed reference", "operator inputs", "rate A", "rate B"]) {
      assert.ok(!meta.goal.includes(banned), `${meta.id} goal contains ${banned}`);
    }
  }
  assert.ok(css.includes(".swatch-overloaded"));
  assert.ok(css.includes("font-size: 12px"));
  assert.ok(css.includes("grid-template-areas"));
  assert.ok(css.includes("flex-wrap: nowrap"));
  assert.ok(css.includes("map-line-repairing"));
  assert.ok(css.includes("repeat(2, minmax(0, 1fr))"));
  assert.ok(charts.includes("Next 30 s demand forecast (MW)"));
  assert.ok(!charts.includes("Next 30 s demand forecast (MW), uncertainty band"));
  assert.ok(map.includes("PARALLEL_OFFSET") && map.includes("map-flow-label"));
  assert.ok(map.includes("placeLabel") && map.includes("boxOverlapsBus"));
  assert.ok(main.includes("https://github.com/Kursat6155/grid-operator-sim/blob/main/docs/"));
  assert.ok(main.includes("Line 6-10"));
  assert.ok(!main.includes("line 6-10"));
  assert.ok(!main.includes("Line ${job.branch_id}"));
  assert.ok(!map.includes("Line ${branch.id}"));
  for (const level of ["balance", "bigloss", "aug9", "network", "storm"]) {
    assert.ok(main.includes(`${level}: [`), `hint list for ${level}`);
  }
  assert.ok(main.includes("The published report timeline"));
  assert.ok(main.includes("The operator's later figures add a 430 MW"));
  const sentences = readFileSync(join(HERE, "..", "web", "js", "game", "sentences.js"), "utf8");
  for (const banned of ["seeded", "EENS", "RoCoF", "LFDD", "fixed reference", "operator inputs"]) {
    assert.ok(!sentences.includes(banned), `result sentence contains ${banned}`);
  }
  const explanationBlock = main.slice(main.indexOf("function aug9AccountExplanation"), main.indexOf("function renderResultChart"));
  for (const banned of ["seeded", "EENS", "RoCoF", "LFDD", "fixed reference", "operator inputs"]) {
    assert.ok(!explanationBlock.includes(banned), `account explanation contains ${banned}`);
  }
  const hintsBlock = main.slice(main.indexOf("const HINTS"), main.indexOf("const PROGRESS_KEY"));
  for (const banned of ["seeded", "Seed", "EENS", "LFDD", "RoCoF", "fixed reference", "operator inputs", "rate A", "rate B"]) {
    assert.ok(!hintsBlock.includes(banned), `hints contain ${banned}`);
  }
  const perLevel = hintsBlock.split(/\n  [a-z0-9]+: \[/).slice(1);
  assert.equal(perLevel.length, 5);
  for (const block of perLevel) {
    const body = block.slice(0, block.indexOf("]"));
    const count = (body.match(/"/g) || []).length / 2;
    assert.ok(count >= 1 && count <= 3, `at most three hint steps, got ${count}`);
  }
});
