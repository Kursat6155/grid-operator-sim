import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  LEVEL_IDS,
  LEVEL_META,
  createSession,
  referenceActions,
  runLevel,
} from "../web/js/game/index.js";
import {
  APR28_BUDGET,
  APR28_BRIEFING_URL,
  APR28_DISCLAIMER,
  APR28_DURATION_S,
  APR28_LATEST_COMMAND_S,
  APR28_MAX_COMMANDS,
  APR28_MAX_LOST_MW,
  APR28_REPORTED_TRIPS,
  apr28CommandActions,
  apr28Cost,
  createApr28Session,
  evaluateApr28,
} from "../web/js/game/apr28.js";
import { resultSentence, apr28Explanation } from "../web/js/game/sentences.js";
import { baseClockRate, clockRate } from "../web/js/game/pacing.js";
import { formatVoltageClock } from "../web/js/ui/charts.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const read = (path) => readFileSync(join(ROOT, path), "utf8");
const DATA = {};

test("level 6 is placed after storm and before the sandbox with existing numbers unchanged", () => {
  assert.deepEqual(LEVEL_IDS, [
    "balance",
    "bigloss",
    "aug9",
    "network",
    "storm",
    "apr28",
    "sandbox",
  ]);
  for (const [id, number] of [
    ["balance", 1],
    ["bigloss", 2],
    ["aug9", 3],
    ["network", 4],
    ["storm", 5],
  ]) {
    assert.equal(LEVEL_META[id].number, number, id);
  }
  assert.equal(LEVEL_META.apr28.number, 6);
  assert.equal(LEVEL_META.apr28.id, "apr28");
  assert.equal(
    LEVEL_META.apr28.goal,
    "Keep the voltage from pushing power plants off the grid: lose no more than one group.",
  );
  assert.ok(LEVEL_META.apr28.goal.trim().split(/\s+/).length <= 16);
  assert.equal(formatVoltageClock(0), "12:32:00");
  assert.equal(formatVoltageClock(57), "12:32:57");
  assert.equal(formatVoltageClock(90), "12:33:30");
  assert.equal(baseClockRate("apr28", {}), 1);
  assert.equal(clockRate("apr28", {}, 1), 1);
  assert.equal(APR28_DURATION_S, 90);
  assert.equal(APR28_REPORTED_TRIPS.length, 3);
  assert.deepEqual(
    APR28_REPORTED_TRIPS.map((trip) => trip.time_s),
    [57, 76, 77],
  );
});

test("level 6 rules: default loses, reference wins, scores and budget behave as specified", () => {
  const doNothing = runLevel("apr28", 1, [], DATA);
  assert.equal(doNothing.won, false);
  assert.equal(doNothing.lost_mw, 5010);
  assert.equal(doNothing.score, 0);
  assert.equal(doNothing.cost, 0);
  assert.equal(doNothing.within_budget, true);

  const reference = runLevel("apr28", 1, referenceActions("apr28", 1, DATA), DATA);
  assert.equal(reference.won, true);
  assert.equal(reference.lost_mw, 0);
  assert.equal(reference.cost, 400);
  assert.equal(reference.score, 90);

  const control50 = runLevel(
    "apr28",
    1,
    [{ t: 0, type: "config", control_pct: 50, protection_review: false, auto_reactors: 0 }],
    DATA,
  );
  assert.equal(control50.won, true);
  assert.equal(control50.lost_mw, 0);
  assert.equal(control50.cost, 500);
  assert.equal(control50.score, 88);

  const command15 = runLevel("apr28", 1, apr28CommandActions(15, 4), DATA);
  assert.equal(command15.won, true);
  assert.equal(command15.lost_mw, 355);
  assert.equal(command15.cost, 0);
  assert.equal(command15.score, 75);
  assert.equal(command15.command_count, 4);

  const command20 = runLevel("apr28", 1, apr28CommandActions(20, 4), DATA);
  assert.equal(command20.won, false);
  assert.equal(command20.lost_mw, 5010);
  assert.equal(command20.score, 0);

  const overBudget = runLevel(
    "apr28",
    1,
    [{ t: 0, type: "config", control_pct: 30, protection_review: true, auto_reactors: 0 }],
    DATA,
  );
  assert.equal(overBudget.cost, 700);
  assert.equal(overBudget.within_budget, false);
  assert.equal(overBudget.lost_mw, 0);
  assert.equal(overBudget.won, false);
  assert.equal(overBudget.score, 0);

  const control30 = runLevel(
    "apr28",
    1,
    [{ t: 0, type: "config", control_pct: 30, protection_review: false, auto_reactors: 0 }],
    DATA,
  );
  assert.equal(control30.won, true);
  assert.equal(control30.lost_mw, 355);
  assert.equal(control30.cost, 300);
  assert.equal(control30.score, 68);

  assert.equal(APR28_BUDGET, 600);
  assert.equal(APR28_MAX_LOST_MW, 355);
  assert.equal(APR28_MAX_COMMANDS, 4);
  assert.equal(APR28_LATEST_COMMAND_S, 16.1);
  assert.equal(apr28Cost({ control_pct: 10, protection_review: true, auto_reactors: 2 }), 800);
});

test("level 6 reactor commands are limited to four and show a 60 s countdown", () => {
  const session = createApr28Session(1, DATA);
  assert.equal(session.getView().command_count, 0);
  for (let i = 0; i < 150; i += 1) session.step();
  assert.ok(Math.abs(session.time - 15) < 1e-9);
  for (let i = 0; i < 4; i += 1) session.applyAction({ type: "reactor" });
  const view = session.getView();
  assert.equal(view.command_count, 4);
  assert.equal(view.commands.length, 4);
  for (const command of view.commands) {
    assert.ok(Math.abs(command.arrival_t - 75) < 1e-9);
    assert.ok(Math.abs(command.remaining_s - 60) < 1e-9);
    assert.equal(command.arrived, false);
  }
  assert.throws(() => session.applyAction({ type: "reactor" }), /at most 4/);
  for (let i = 0; i < 10; i += 1) session.step();
  const at16 = session.getView();
  assert.ok(Math.abs(at16.commands[0].remaining_s - 59) < 1e-9);
  while (session.time < 75 - 1e-9) session.step();
  const arrived = session.getView();
  assert.ok(arrived.commands.every((command) => command.arrived));
  assert.ok(arrived.commands.every((command) => command.remaining_s === 0));
  const main = read("web/js/ui/main.js");
  assert.ok(main.includes("Connect a reactor"));
  assert.ok(main.includes("remaining_s"));
  assert.ok(main.includes("max_commands"));
});

test("level 6 over-budget plans cannot start in the UI and lose if replayed", () => {
  const main = read("web/js/ui/main.js");
  assert.ok(main.includes("overBudget"));
  assert.ok(main.includes("Over budget"));
  assert.ok(main.includes("session.getView().cost > APR28_BUDGET + 1e-9"));
  const evaluation = evaluateApr28(
    { control_pct: 50, protection_review: false, auto_reactors: 1 },
    [],
  );
  assert.equal(evaluation.cost, 650);
  assert.equal(evaluation.withinBudget, false);
  assert.equal(evaluation.won, false);
  assert.equal(evaluation.score, 0);
});

test("all 36 pre-start plans without commands match docs/05 and the budget/win counts", () => {
  const doc = read("docs/05_the_game.md");
  const block = doc
    .split("<!-- table:level6_plans -->")[1]
    .split("<!-- table:level6_plans_end -->")[0];
  const lines = block
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.startsWith("|"));
  const rows = lines
    .slice(2)
    .map((line) => line.replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim()));
  assert.equal(rows.length, 36);
  let withinCount = 0;
  let winCount = 0;
  let affordableLosses = 0;
  let rowIndex = 0;
  for (let pct = 0; pct <= 50; pct += 10) {
    for (const review of [false, true]) {
      for (let auto = 0; auto <= 2; auto += 1) {
        const config = {
          control_pct: pct,
          protection_review: review,
          auto_reactors: auto,
        };
        const cost = apr28Cost(config);
        const result = runLevel("apr28", 1, [{ t: 0, type: "config", ...config }], DATA);
        const within = cost <= APR28_BUDGET + 1e-9;
        const win = within && result.lost_mw <= APR28_MAX_LOST_MW + 1e-9;
        assert.equal(result.cost, cost);
        assert.equal(result.within_budget, within);
        assert.equal(result.won, win);
        if (within) withinCount += 1;
        if (within && !win) affordableLosses += 1;
        if (win) winCount += 1;
        const expectedRow = [
          String(pct),
          review ? "on" : "off",
          String(auto),
          String(cost),
          within ? "yes" : "no",
          String(Math.round(result.lost_mw)),
          win ? "yes" : "no",
        ];
        assert.deepEqual(rows[rowIndex], expectedRow, `plan row ${rowIndex}`);
        rowIndex += 1;
      }
    }
  }
  assert.equal(withinCount, 19);
  assert.equal(winCount, 18);
  assert.equal(affordableLosses, 1, "only the all-zero default loses within budget");
  assert.ok(block.includes("| 0 | off | 0 | 0 | yes | 5010 | no |"));
  assert.ok(block.includes("| 20 | on | 0 | 600 | yes | 0 | yes |"));
});

test("level 6 replay is deterministic and live sessions agree with replay", () => {
  const actions = [
    { t: 0, type: "config", control_pct: 10, protection_review: false, auto_reactors: 0 },
    { t: 15, type: "reactor" },
    { t: 20, type: "reactor" },
  ];
  const a = runLevel("apr28", 7, actions, DATA);
  const b = runLevel("apr28", 7, actions, DATA);
  assert.deepEqual(a, b);
  assert.equal(a.won, true);
  assert.equal(a.lost_mw, 355);

  const session = createApr28Session(7, DATA);
  const pending = actions
    .map((action, index) => ({ ...action, _order: index }))
    .sort((x, y) => x.t - y.t || x._order - y._order);
  let idx = 0;
  let guard = 0;
  while (!session.isDone() && guard < 200000) {
    guard += 1;
    while (idx < pending.length && pending[idx].t <= session.time + 1e-9) {
      const action = { ...pending[idx] };
      delete action._order;
      session.applyAction(action);
      idx += 1;
    }
    session.step();
  }
  assert.deepEqual(session.result, a);
  const view = session.getView();
  assert.equal(view.time, 90);
  assert.equal(view.trace.times_s.length, 901);
  assert.equal(view.trace.voltages_kv.length, 901);
});

test("level 6 sentences and explanations are true, distinct and mention the deadline", () => {
  const win = runLevel("apr28", 1, referenceActions("apr28", 1, DATA), DATA);
  const loss = runLevel("apr28", 1, [], DATA);
  const lateLoss = runLevel("apr28", 1, apr28CommandActions(20, 4), DATA);
  const oneGroupWin = runLevel("apr28", 1, apr28CommandActions(15, 4), DATA);
  const winText = resultSentence("apr28", win);
  const lossText = resultSentence("apr28", loss);
  const tieText = resultSentence("apr28", { ...win, tie: true });
  const lateText = resultSentence("apr28", lateLoss);
  const oneText = resultSentence("apr28", oneGroupWin);
  assert.ok(winText.includes("No plant group tripped"));
  assert.ok(winText.includes("400 of 600"));
  assert.ok(oneText.includes("355 MW"));
  assert.ok(lossText.includes("5,010 MW"));
  assert.ok(lossText.includes("355 MW limit"));
  assert.ok(lateText.includes("5,010 MW"));
  assert.ok(!lossText.includes("beat"));
  assert.equal(new Set([winText, lossText, tieText]).size, 3);
  const budgetLoss = resultSentence("apr28", {
    ...win,
    won: false,
    cost: 700,
    within_budget: false,
  });
  assert.ok(budgetLoss.includes("cost 700 exceeded the 600-unit budget"));

  const winExplanation = apr28Explanation(win);
  assert.ok(winExplanation.length >= 3);
  assert.ok(winExplanation[0].includes("no plant group"));
  assert.ok(winExplanation.some((line) => line.includes("Losing a plant raises the voltage")));
  assert.ok(winExplanation.some((line) => line.includes("Try ")));
  assert.ok(!winExplanation.some((line) => line.includes("voltage still looked normal")));

  const defaultExplanation = apr28Explanation(loss);
  assert.ok(defaultExplanation[0].includes("57.1 s"));
  assert.ok(defaultExplanation[0].includes("5,010 MW"));
  assert.ok(defaultExplanation.some((line) => line.includes("Try ")));

  const lateExplanation = apr28Explanation(lateLoss);
  assert.ok(
    lateExplanation.some(
      (line) => line.includes("voltage still looked normal") && line.includes("16.1 s"),
    ),
  );
  const earlyLoss = apr28Explanation({
    ...lateLoss,
    latest_command_s: 15,
  });
  assert.ok(!earlyLoss.some((line) => line.includes("voltage still looked normal")));

  assert.equal(
    APR28_DISCLAIMER,
    "A teaching model with chosen numbers. The operators did not know what was coming; the official report names several factors and assigns no liability.",
  );
  assert.ok(APR28_BRIEFING_URL.includes("eepublicdownloads.blob.core.windows.net"));
});

test("level 6 screen, docs, home page and progress texts describe the new level", () => {
  const html = read("web/index.html");
  const css = read("web/styles.css");
  const main = read("web/js/ui/main.js");
  const charts = read("web/js/ui/charts.js");
  const equations = read("web/js/ui/equations.js");
  const doc05 = read("docs/05_the_game.md");
  const doc06 = read("docs/06_voltage_and_28_april.md");
  const readme = read("README.md");
  const changelog = read("CHANGELOG.md");
  assert.ok(html.includes("Six short levels"));
  assert.ok(html.includes("28 April 2025"));
  assert.ok(main.includes('hintList("apr28")'));
  assert.ok(main.includes('"420 kV upper limit (Portugal) and 435 kV (Spain)"'));
  assert.ok(main.includes(APR28_DISCLAIMER));
  assert.ok(main.includes("ENTSO-E briefing"));
  assert.ok(main.includes("docs/06_voltage_and_28_april.md"));
  assert.ok(main.includes("apr28DisclaimerNode"));
  assert.ok(main.includes("apr28Explanation"));
  assert.ok(main.includes("renderVoltageChart"));
  assert.ok(main.includes("formatVoltageClock"));
  assert.ok(main.includes("Generation connected"));
  assert.ok(main.includes("MW lost"));
  assert.ok(charts.includes("formatVoltageClock"));
  assert.ok(charts.includes("12:32:00"));
  assert.ok(charts.includes("yBounds = [400, 450]"));
  assert.ok(charts.includes("420 kV Portugal"));
  assert.ok(charts.includes("435 kV Spain"));
  assert.ok(charts.includes("reported"));
  assert.ok(charts.includes("chart-marker-trip"));
  assert.ok(equations.includes("Level 6"));
  assert.ok(equations.includes("gridops.voltage"));
  assert.ok(css.includes(".chart-marker-trip"));
  assert.ok(css.includes(".chart-reported-tick"));
  assert.ok(css.includes(".apr28-disclaimer"));
  assert.ok(css.includes("prefers-reduced-motion: reduce"));
  assert.ok(doc05.includes("| 6 28 April 2025 |"));
  assert.ok(doc05.includes("### Level 6 pre-start plans"));
  assert.ok(doc05.includes("- **Level 6 voltage choices.**"));
  assert.ok(doc05.includes("cannot start"));
  assert.ok(doc06.includes("## The browser level"));
  assert.ok(doc06.includes("Level 6"));
  assert.ok(readme.includes("28 April 2025 overvoltage cascade"));
  assert.ok(readme.includes("six scored levels"));
  assert.ok(changelog.includes('Browser game level 6 "28 April 2025"'));
});
