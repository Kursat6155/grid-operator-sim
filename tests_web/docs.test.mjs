import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  BALANCE_BASE_DEMAND_MW,
  BALANCE_DROOP_MW,
  BALANCE_DURATION_S,
  BALANCE_FORECAST_HORIZON_S,
  BALANCE_INERTIA_GVA_S,
  BALANCE_RAMP_MW_PER_S,
  BALANCE_STEP_MW,
  BALANCE_WIN_FRACTION,
} from "../web/js/game/balance.js";
import {
  BIGLOSS_DURATION_S,
  BIGLOSS_ROCOF_LIMIT_HZ_PER_S,
  BIGLOSS_TARGET_HZ,
} from "../web/js/game/bigloss.js";
import { AUG9_DURATION_S } from "../web/js/game/aug9.js";
import { SANDBOX_DURATION_S } from "../web/js/game/sandbox.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const read = (path) => readFileSync(join(ROOT, path), "utf8");
const loadJson = (name) => JSON.parse(read(`web/data/${name}`));

test("docs/05 mapping table numbers match the browser code and exported data", () => {
  const doc = read("docs/05_the_game.md");
  const compact = doc.replace(/\s+/g, " ");
  const balanceSource = read("web/js/game/balance.js");
  const network = loadJson("network.json");
  const level4 = network.level4;
  const level5 = network.level5;
  const outageBranch = network.case.branches[level4.outage_branch];
  const outageLine = `line ${outageBranch.fbus}-${outageBranch.tbus}`;
  const secondIds = level4.second_failure.candidates.map((item) => item.branch_id);

  assert.ok(!compact.includes("29 GW"), "base demand must not be 29 GW");
  assert.ok(compact.includes(`${BALANCE_BASE_DEMAND_MW.toLocaleString("en-US")} MW base demand`));
  assert.ok(compact.includes(`${BALANCE_INERTIA_GVA_S} GVA.s inertia`));
  assert.ok(compact.includes(`${BALANCE_DROOP_MW} MW auto droop`));
  assert.ok(compact.includes(`${BALANCE_DURATION_S} s shift`));
  assert.ok(compact.includes(`next-${BALANCE_FORECAST_HORIZON_S} s demand forecast band`));
  assert.ok(compact.includes("seed 101"));
  assert.ok(balanceSource.includes("makeRng(seed, 101, 7)"));
  assert.ok(compact.includes(`${BALANCE_RAMP_MW_PER_S} MW/s with ${BALANCE_STEP_MW} MW commands`));
  assert.ok(compact.includes(`${Math.round(BALANCE_WIN_FRACTION * 100)}% in-band wins`));

  assert.ok(compact.includes("1,000 MW loss at t = 0"));
  assert.ok(compact.includes(`${BIGLOSS_DURATION_S} s; limits ${BIGLOSS_TARGET_HZ} Hz`));
  assert.ok(compact.includes(`500 ms average speed of frequency change ${BIGLOSS_ROCOF_LIMIT_HZ_PER_S} Hz/s`));
  assert.ok(compact.includes("2,200-unit budget"));
  assert.ok(compact.includes("49.6 Hz / 1 s static block"));

  assert.ok(compact.includes(`0-${AUG9_DURATION_S} s`));
  assert.ok(compact.includes("210 GVA.s base inertia"));
  assert.ok(compact.includes("2.0 s dynamic, 0.5 s enhanced"));
  assert.ok(compact.includes("-430 MW RoCoF loss"));
  assert.ok(compact.includes("-100 MW drift"));
  assert.ok(compact.includes("-200 MW protection effect"));

  assert.ok(compact.includes("RTS-24 network"));
  assert.ok(compact.includes(`${outageLine} out at t = 0`), outageLine);
  assert.ok(
    compact.includes(
      `second failure on line ${secondIds[0]} or ${secondIds[1]} at ${level4.second_failure.window_s[0]}-${level4.second_failure.window_s[1]} s`,
    ),
  );
  assert.ok(compact.includes(`${level4.max_action_mw} MW actions`));
  assert.ok(compact.includes(`${level4.ramp_mw_per_s} MW/s generator ramp`));
  assert.ok(compact.includes("900 s / 60 s / 1 s overload timer tiers"));

  assert.ok(compact.includes("64 subsets of six candidate lines at five load levels"));
  assert.ok(compact.includes(`${level5.horizon_h} h week`));
  assert.ok(compact.includes("three seeded failures"));
  assert.ok(
    compact.includes(
      `${level5.repair_scale_range[0]}-${level5.repair_scale_range[1]} times the branch mean plus ${level5.crew_travel_h} h travel`,
    ),
  );
  assert.ok(
    compact.includes(`$${level5.second_crew_cost_usd.toLocaleString("en-US")} second crew`),
  );
  assert.ok(compact.includes("Only three of the six candidate lines fail in a week."));
  assert.deepEqual(level5.load_level_factors, [0.5, 0.625, 0.75, 0.875, 1.0]);
  assert.ok(compact.includes("(0.50, 0.625, 0.75, 0.875, 1.0)"));
  assert.ok(compact.includes("load lost stays lost for 1 h"));
  assert.ok(compact.includes("Policy changes are limited to once per day."));
  assert.ok(compact.includes("1% inside the continuous rating"));
  assert.ok(compact.includes(`10,000 USD/MWh`));
  assert.ok(compact.includes("three storm failure times are almost fixed at 41, 60 and 62 h"));
  assert.ok(compact.includes("±0.25 h"));
  assert.ok(compact.includes("only which candidate lines fail and their repair durations change"));

  assert.ok(compact.includes(`${SANDBOX_DURATION_S} s response`));
  assert.ok(compact.includes("Clock: 4x real time"));
  assert.ok(compact.includes("4x real time until the second line failure"));
  assert.ok(compact.includes("20x otherwise"));
  assert.ok(compact.includes("5 / 1.5 | 20/20 | 89.0"));
  assert.ok(compact.includes("0.5 / 0.3 | 18/20 | 95.6"));
  assert.ok(compact.includes("3 / 0 | 17/20 (85%) | 65.7"));
  assert.ok(compact.includes("1.5 / 0.5 | 5/20 | 82.2"));
  assert.ok(compact.includes("1.5 / 0.5 | 18/20 | 92.8"));
  assert.ok(compact.includes("act without delay"));
  assert.ok(compact.includes("170"));
  assert.ok(compact.includes("153 valid"));
  assert.ok(compact.includes("90"));
  assert.ok(compact.includes("41 valid"));
  assert.ok(compact.includes("bus 1 to bus 2 wins 20/20"));
  assert.ok(compact.includes("tools/export_game_vectors.py --check"));
  assert.ok(compact.includes("changing one stored frequency value makes the check"));
});

test("interface requirements are present in the static page, styles and scripts", () => {
  const html = read("web/index.html");
  const css = read("web/styles.css");
  const main = read("web/js/ui/main.js");
  const map = read("web/js/ui/networkMap.js");

  assert.ok(html.includes("Scenario 1"));
  assert.ok(html.includes("New scenario"));
  assert.ok(html.includes('id="clock-label"'));
  assert.ok(main.includes("scenarioNaming"));
  assert.ok(main.includes("window.scrollTo"));
  assert.ok(main.includes("Pause when a line fails"));
  assert.ok(main.includes('text: "Continue"'));
  assert.ok(main.includes("autoPauseOnFailure"));
  assert.ok(main.includes("stormFailureSentence"));
  assert.ok(!main.includes("Line near limit (red)"));
  assert.ok(!main.includes("Line near its limit"));
  assert.ok(main.includes("Line loaded above 70% (amber, % label shown)"));
  assert.ok(css.includes(".control-dock"));
  assert.ok(css.includes("position: fixed"));
  assert.ok(css.includes(".pause-notice"));
  assert.ok(css.includes(".check-row"));
  assert.ok(map.includes("labelNodes"));
  assert.ok(
    map.lastIndexOf("for (const node of labelNodes) svg.appendChild(node);") >
      map.indexOf("svg.appendChild(line);"),
    "labels are appended after lines",
  );
  assert.ok(map.indexOf("for (const node of labelNodes) svg.appendChild(node);") < map.indexOf("// Buses."));
});
