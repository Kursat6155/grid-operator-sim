import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  advanceClock,
  baseClockRate,
  clockLabel,
  clockRate,
  networkClockRate,
  takeClockSteps,
  NETWORK_CAREFUL_RATE,
  NETWORK_FAST_RATE,
} from "../web/js/game/pacing.js";
import { scenarioNaming } from "../web/js/game/scenario.js";
import { progressSummary, SCORED_LEVEL_IDS } from "../web/js/game/progress.js";
import { stormFailureSentence } from "../web/js/game/sentences.js";
import { stormSchedule } from "../web/js/game/storm.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const DATA = {
  network: JSON.parse(readFileSync(join(HERE, "..", "web", "data", "network.json"), "utf8")),
};

test("level 4 clock is 4x until the second failure and while a timer has 120 s or less", () => {
  assert.equal(NETWORK_CAREFUL_RATE, 4);
  assert.equal(NETWORK_FAST_RATE, 20);
  const noFailure = { events: [], overloads: [{ remaining_s: 900 }] };
  assert.equal(networkClockRate(noFailure), 4);
  const afterFailure = { events: [{ kind: "line_failure" }], overloads: [] };
  assert.equal(networkClockRate(afterFailure), 20);
  assert.equal(
    networkClockRate({ events: [{ kind: "line_failure" }], overloads: [{ remaining_s: 200 }] }),
    20,
  );
  assert.equal(
    networkClockRate({ events: [{ kind: "line_failure" }], overloads: [{ remaining_s: 120 }] }),
    4,
  );
  assert.equal(
    networkClockRate({ events: [{ kind: "line_failure" }], overloads: [{ remaining_s: 60 }] }),
    4,
  );
  assert.equal(
    clockRate("network", afterFailure, 1),
    20,
  );
  assert.equal(
    clockRate("network", noFailure, 0.5),
    2,
  );
  assert.equal(
    clockRate("network", noFailure, 2),
    8,
  );
  assert.equal(clockLabel("network", noFailure, 1), "Clock: 4x real time");
  assert.equal(clockLabel("network", afterFailure, 1), "Clock: 20x real time");
  assert.equal(clockLabel("network", noFailure, 2), "Clock: 8x real time");
  assert.equal(baseClockRate("balance", {}), 2);
  assert.equal(baseClockRate("apr28", {}), 1);
  assert.equal(clockRate("apr28", {}, 1), 1);
  assert.equal(clockRate("apr28", {}, 0.5), 0.5);
  assert.equal(clockRate("apr28", {}, 2), 2);
  assert.equal(clockLabel("apr28", {}, 1), "Clock: 1x real time");
  assert.equal(clockLabel("balance", {}, 0.5), "Clock: 1x real time");
  assert.equal(clockLabel("storm", {}, 1), "Clock: 4 h per second");
  assert.equal(
    advanceClock(0.1, 0.05, 4),
    0.30000000000000004,
  );
  const taken = takeClockSteps(0.3, 0.05);
  assert.equal(taken.steps, 6);
  assert.ok(Math.abs(taken.accumulator) < 1e-12);
  const main = readFileSync(join(HERE, "..", "web", "js", "ui", "main.js"), "utf8");
  assert.ok(main.includes("advanceClock"));
  assert.ok(main.includes("clockRate"));
  assert.ok(main.includes("clockLabel"));
  assert.ok(!main.includes("const BASE_RATE"));
});

test("scenario naming is used only by seeded scenario levels and the storm week", () => {
  assert.deepEqual(scenarioNaming("balance", 1), {
    show: true,
    badge: "Scenario 1",
    button: "New scenario",
    noun: "Scenario",
  });
  assert.deepEqual(scenarioNaming("network", 4), {
    show: true,
    badge: "Scenario 4",
    button: "New scenario",
    noun: "Scenario",
  });
  assert.deepEqual(scenarioNaming("storm", 2), {
    show: true,
    badge: "Storm number 2",
    button: "New storm",
    noun: "Storm number",
  });
  for (const levelId of ["bigloss", "aug9", "apr28", "sandbox"]) {
    const naming = scenarioNaming(levelId, 1);
    assert.equal(naming.show, false, levelId);
    assert.ok(!naming.badge.includes("Storm"));
    assert.ok(!naming.button.includes("storm"));
  }
  assert.ok(!scenarioNaming("balance", 1).badge.includes("Storm"));
  assert.ok(!scenarioNaming("network", 1).button.includes("storm"));
});

test("progress counts only the six scored levels and never clears the sandbox", () => {
  assert.deepEqual(
    [...SCORED_LEVEL_IDS],
    ["balance", "bigloss", "aug9", "network", "storm", "apr28"],
  );
  assert.equal(SCORED_LEVEL_IDS.length, 6);
  assert.equal(progressSummary({ sandbox: { won: true, score: 100 } }), "No levels completed yet.");
  assert.equal(
    progressSummary({ balance: { won: true, score: 99 }, sandbox: { won: true, score: 100 } }),
    "1 of 6 levels cleared. Best scores are saved for played levels (1).",
  );
  const all = Object.fromEntries(SCORED_LEVEL_IDS.map((id) => [id, { won: true, score: 100 }]));
  all.sandbox = { won: true, score: 100 };
  assert.equal(
    progressSummary(all),
    "6 of 6 levels cleared. Best scores are saved for played levels (6).",
  );
  const main = readFileSync(join(HERE, "..", "web", "js", "ui", "main.js"), "utf8");
  assert.ok(main.includes("progressSummary(progress.best)"));
  assert.ok(!main.includes("of ${LEVEL_IDS.length} levels cleared"));
});

test("storm failure notice is one sentence and failure times stay near 41, 60 and 62 h", () => {
  const sentence = stormFailureSentence(
    { time_h: 40.75, branch_id: "27" },
    { load_shed_mw: 0, tripped_branches: [] },
    "line 16-17",
  );
  assert.ok(sentence.startsWith("Line 16-17 failed at 40.75 h;"));
  assert.ok(sentence.includes("no extra line tripped"));
  assert.ok(sentence.includes("no load was shed"));
  assert.equal((sentence.match(/\.(?:\s|$)/g) || []).length, 1);
  assert.ok(!sentence.slice(0, -1).includes(". "));
  const shedSentence = stormFailureSentence(
    { time_h: 59.75, branch_id: "26" },
    { load_shed_mw: 686.25, tripped_branches: [23] },
    "line 15-24",
  );
  assert.ok(shedSentence.includes("686 MW of load was shed"));
  assert.ok(shedSentence.includes("1 overloaded line tripped"));

  const lineSets = new Set();
  const repairSets = new Set();
  for (let seed = 1; seed <= 40; seed += 1) {
    const schedule = stormSchedule(seed, DATA);
    assert.equal(schedule.length, 3);
    const expected = [41, 60, 62];
    schedule.forEach((failure, index) => {
      assert.ok(
        Math.abs(failure.time_h - expected[index]) <= 0.250001,
        `seed ${seed} failure ${index} time ${failure.time_h}`,
      );
    });
    lineSets.add(schedule.map((failure) => failure.branch_pos).join(","));
    repairSets.add(schedule.map((failure) => failure.repair_h).join(","));
  }
  assert.ok(lineSets.size >= 10, "which lines fail changes with the storm");
  assert.ok(repairSets.size >= 10, "repair durations change with the storm");
});
