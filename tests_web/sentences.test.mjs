import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { referenceActions, runLevel } from "../web/js/game/index.js";
import { resultSentence } from "../web/js/game/sentences.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const DATA_DIR = join(HERE, "..", "web", "data");
const loadJson = (name) => JSON.parse(readFileSync(join(DATA_DIR, name), "utf8"));
const DATA = {
  network: loadJson("network.json"),
  gb2019: loadJson("gb2019.json"),
  reference: loadJson("reference.json"),
};

test("result sentences are distinct and true for win, loss and tie on all six levels", () => {
  for (const levelId of ["balance", "bigloss", "aug9", "network", "storm", "apr28"]) {
    const win = runLevel(levelId, 7, referenceActions(levelId, 7, DATA), DATA);
    const loss = runLevel(levelId, 7, [], DATA);
    assert.equal(win.won, true, `${levelId} reference wins`);
    assert.equal(loss.won, false, `${levelId} do nothing loses`);
    const winText = resultSentence(levelId, win);
    const lossText = resultSentence(levelId, loss);
    const tieText = resultSentence(levelId, { ...win, tie: true });
    const tieOverride = resultSentence(levelId, win, "tie");
    assert.ok(winText.length > 20, `${levelId} win sentence`);
    assert.ok(lossText.length > 20, `${levelId} loss sentence`);
    assert.ok(tieText.length > 20, `${levelId} tie sentence`);
    assert.notEqual(winText, lossText, `${levelId} win/loss wording differs`);
    assert.notEqual(winText, tieText, `${levelId} win/tie wording differs`);
    assert.notEqual(lossText, tieText, `${levelId} loss/tie wording differs`);
    assert.equal(tieText, tieOverride, `${levelId} tie detection agrees`);
    assert.ok(!lossText.includes("beating"), `${levelId} loss sentence must not say beating`);
    assert.ok(!lossText.includes(" beat "), `${levelId} loss sentence must not claim a win`);
    assert.ok(!lossText.includes("0 plant commands"), `${levelId} avoids zero-command wording`);
    assert.ok(!lossText.includes("your 0"), `${levelId} avoids your 0 wording`);
  }

  const balanceWin = runLevel("balance", 7, referenceActions("balance", 7, DATA), DATA);
  assert.ok(
    resultSentence("balance", { ...balanceWin, action_count: 0 }).includes("no plant commands"),
  );
  assert.ok(resultSentence("balance", { ...balanceWin, action_count: 1 }).includes("1 plant command."));
  assert.ok(resultSentence("balance", balanceWin).includes("plant commands"));

  const bigLossWin = runLevel("bigloss", 7, referenceActions("bigloss", 7, DATA), DATA);
  const bigLossLoss = runLevel("bigloss", 7, [], DATA);
  const bigLossLossText = resultSentence("bigloss", bigLossLoss);
  assert.ok(bigLossLossText.includes("minimum"));
  assert.ok(bigLossLossText.includes("49.2 Hz"));
  assert.ok(bigLossLossText.includes("500 ms speed of frequency change"));
  assert.ok(bigLossLossText.includes("0.125 Hz/s"));
  assert.ok(resultSentence("bigloss", bigLossWin).includes("Met both limits"));
  const budgetLossText = resultSentence("bigloss", {
    ...bigLossWin,
    won: false,
    cost: 2300,
    budget: 2200,
    within_budget: false,
  });
  assert.ok(budgetLossText.includes("cost 2300 above the 2200 teaching-unit budget"));

  const aug9Win = runLevel("aug9", 7, referenceActions("aug9", 7, DATA), DATA);
  const aug9Loss = runLevel("aug9", 7, [], DATA);
  const aug9LossText = resultSentence("aug9", aug9Loss);
  assert.ok(aug9LossText.includes("automatic demand cut triggered"));
  assert.ok(aug9LossText.includes("48.8 Hz"));
  assert.ok(resultSentence("aug9", aug9Win).includes("without automatic demand cut"));
  const aug9BudgetLoss = resultSentence("aug9", {
    ...aug9Win,
    won: false,
    cost: 1300,
    budget: 1200,
    within_budget: false,
  });
  assert.ok(aug9BudgetLoss.includes("cost 1300 exceeded the 1200 teaching-unit budget"));

  const networkWin = runLevel("network", 7, referenceActions("network", 7, DATA), DATA);
  const networkLoss = runLevel("network", 7, [], DATA);
  assert.ok(resultSentence("network", networkWin).includes("No extra line tripped"));
  const networkLossText = resultSentence("network", networkLoss);
  assert.ok(networkLossText.includes("tripped"));
  assert.ok(networkLossText.includes("load shed was"));
  assert.ok(networkLossText.includes("above the 5% limit"));
  const shedOnlyLoss = resultSentence("network", {
    ...networkWin,
    won: false,
    load_shed_mw: 150,
    load_shed_fraction: 0.08,
    tripped_branches: [],
    tripped_branch_labels: [],
  });
  assert.ok(shedOnlyLoss.includes("no extra line tripped"));
  assert.ok(shedOnlyLoss.includes("150 MW"));
  assert.ok(shedOnlyLoss.includes("above the 5% limit"));
  const tripOnlyLoss = resultSentence("network", {
    ...networkWin,
    won: false,
    load_shed_mw: 10,
    load_shed_fraction: 0.005,
    tripped_branches: [0],
    tripped_branch_labels: ["1"],
  });
  assert.ok(tripOnlyLoss.includes("extra line 1 tripped"));
  assert.ok(tripOnlyLoss.includes("within the 5% limit"));

  const stormWin = runLevel("storm", 7, referenceActions("storm", 7, DATA), DATA);
  const stormLoss = runLevel("storm", 7, [], DATA);
  const stormWinText = resultSentence("storm", stormWin);
  const stormLossText = resultSentence("storm", stormLoss);
  const stormTieText = resultSentence("storm", { ...stormWin, tie: true });
  assert.ok(stormWinText.includes("beat both comparison operators"));
  assert.ok(stormLossText.includes("did not finish below both comparison operators"));
  assert.ok(stormLossText.includes("always-cheapest"));
  assert.ok(stormLossText.includes("always-safe"));
  assert.ok(!stormLossText.includes("beating"));
  assert.ok(stormTieText.includes("tied the lower comparison operator"));
});
