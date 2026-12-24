import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { humanWinRate } from "./humanPlayer.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const DATA_DIR = join(HERE, "..", "web", "data");
const loadJson = (name) => JSON.parse(readFileSync(join(DATA_DIR, name), "utf8"));
const DATA = {
  network: loadJson("network.json"),
  gb2019: loadJson("gb2019.json"),
  reference: loadJson("reference.json"),
};
const SEEDS = 20;

test("real-time human reference players reach the measured reaction and gap targets", () => {
  const level4 = humanWinRate("network", DATA, { reactionS: 5, gapS: 1.5 }, SEEDS);
  const level1 = humanWinRate("balance", DATA, { reactionS: 0.5, gapS: 0.3 }, SEEDS);
  const level5 = humanWinRate("storm", DATA, { reactionS: 3, gapS: 0 }, SEEDS);
  const level1Normal = humanWinRate(
    "balance",
    DATA,
    { reactionS: 1.5, gapS: 0.5, speed: 1 },
    SEEDS,
  );
  const level1Slow = humanWinRate(
    "balance",
    DATA,
    { reactionS: 1.5, gapS: 0.5, speed: 0.5 },
    SEEDS,
  );

  assert.ok(
    level4.wins >= 18,
    `level 4 with 5 s reaction and 1.5 s gap won ${level4.wins}/${level4.seeds}`,
  );
  assert.ok(
    level1.wins >= 16,
    `level 1 with 0.5 s reaction and 0.3 s gap won ${level1.wins}/${level1.seeds}`,
  );
  assert.ok(
    level5.wins / level5.seeds >= 0.6,
    `level 5 with 3 s reaction won ${level5.wins}/${level5.seeds}`,
  );
  assert.ok(
    level1Slow.wins > level1Normal.wins,
    `level 1 Slow ${level1Slow.wins}/${level1Slow.seeds} should beat Normal ${level1Normal.wins}/${level1Normal.seeds}`,
  );

  console.log(
    `HUMAN LIMITS: L4(5s,1.5s)=${level4.wins}/${level4.seeds} score ${level4.meanScore.toFixed(1)}; ` +
      `L1(0.5s,0.3s)=${level1.wins}/${level1.seeds} score ${level1.meanScore.toFixed(1)}; ` +
      `L5(3s)=${level5.wins}/${level5.seeds} (${((100 * level5.wins) / level5.seeds).toFixed(0)}%) score ${level5.meanScore.toFixed(1)}; ` +
      `L1(1.5s) Normal=${level1Normal.wins}/${level1Normal.seeds} score ${level1Normal.meanScore.toFixed(1)} Slow=${level1Slow.wins}/${level1Slow.seeds} score ${level1Slow.meanScore.toFixed(1)}`,
  );
});
