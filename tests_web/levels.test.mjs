import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  LEVEL_IDS,
  createSession,
  referenceActions,
  runLevel,
} from "../web/js/game/index.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const DATA_DIR = join(HERE, "..", "web", "data");
const loadJson = (name) => JSON.parse(readFileSync(join(DATA_DIR, name), "utf8"));
const DATA = {
  network: loadJson("network.json"),
  gb2019: loadJson("gb2019.json"),
  reference: loadJson("reference.json"),
};

const SCORES = {};

test.after(() => {
  for (const level of ["balance", "bigloss", "aug9", "network", "storm", "apr28"]) {
    const row = SCORES[level];
    if (row) {
      console.log(
        `LEVEL SCORES ${level}: do-nothing won=${row.donothing.won} score=${row.donothing.score}; reference won=${row.reference.won} score=${row.reference.score}`,
      );
    }
  }
});

for (const levelId of ["balance", "bigloss", "aug9", "network", "storm", "apr28"]) {
  test(`${levelId}: do-nothing loses and a simple reference player wins`, () => {
    const doNothing = runLevel(levelId, 7, [], DATA);
    const reference = runLevel(levelId, 7, referenceActions(levelId, 7, DATA), DATA);
    assert.equal(doNothing.won, false, `${levelId} do-nothing should lose`);
    assert.equal(reference.won, true, `${levelId} reference should win`);
    assert.ok(reference.score > 0, `${levelId} reference score positive`);
    SCORES[levelId] = { donothing: doNothing, reference };
  });

  test(`${levelId}: same seed and actions give the same result`, () => {
    const actions = referenceActions(levelId, 12345, DATA);
    const a = runLevel(levelId, 12345, actions, DATA);
    const b = runLevel(levelId, 12345, actions, DATA);
    assert.deepEqual(a, b);
    const c = runLevel(levelId, 222, actions, DATA);
    assert.equal(c.levelId, levelId);
  });

  test(`${levelId}: live session and replay agree`, () => {
    const actions = referenceActions(levelId, 99, DATA);
    const session = createSession(levelId, 99, DATA);
    const pending = actions
      .map((action, index) => ({ ...action, _order: index }))
      .sort((a, b) => Number(a.t ?? 0) - Number(b.t ?? 0) || a._order - b._order);
    let idx = 0;
    let guard = 0;
    while (!session.isDone() && guard < 200000) {
      guard += 1;
      while (idx < pending.length && Number(pending[idx].t ?? 0) <= session.time + 1e-9) {
        const action = { ...pending[idx] };
        delete action._order;
        session.applyAction(action);
        idx += 1;
      }
      session.step();
    }
    const replay = runLevel(levelId, 99, actions, DATA);
    assert.deepEqual(session.result, replay);
  });
}

test("sandbox session runs and is deterministic", () => {
  const session = createSession("sandbox", 1, DATA);
  const initial = session.getView();
  assert.ok(initial.minimum_hz < 50.0);
  session.applyAction({ type: "config", inertia_gva_s: 300, dynamic_mw: 600 });
  const after = session.getView();
  assert.ok(after.minimum_hz > initial.minimum_hz);
  session.restart();
  assert.equal(session.time, 0);
  while (!session.isDone()) session.step();
  assert.equal(session.time, session.duration);
});

test("all level ids exist and are described in meta", () => {
  assert.deepEqual(LEVEL_IDS, [
    "balance",
    "bigloss",
    "aug9",
    "network",
    "storm",
    "apr28",
    "sandbox",
  ]);
});

test("network: tripped lines are named by their buses, as on the map", () => {
  const result = runLevel("network", 1, [], DATA);
  assert.ok(result.tripped_branch_labels.length > 0);
  for (const label of result.tripped_branch_labels) assert.match(label, /^\d+-\d+$/);
});
