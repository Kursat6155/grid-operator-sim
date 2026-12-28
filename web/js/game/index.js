// Entry point for level rules. Pure functions, no DOM or file access.

import {
  createBalanceSession,
  balanceReferenceActions,
  balanceLateActions,
  BALANCE_DURATION_S,
  BALANCE_DT_S,
  BALANCE_WIN_FRACTION,
} from "./balance.js";
import {
  createBigLossSession,
  bigLossReferenceActions,
  BIGLOSS_DURATION_S,
  BIGLOSS_BUDGET,
  BIGLOSS_TARGET_HZ,
} from "./bigloss.js";
import {
  createAug9Session,
  aug9ReferenceActions,
  AUG9_DURATION_S,
  AUG9_BUDGET,
  AUG9_TARGET_HZ,
} from "./aug9.js";
import {
  createNetworkSession,
  networkReferenceActions,
  NETWORK_LEVEL_DURATION_S,
} from "./networkLevel.js";
import {
  createStormSession,
  stormReferenceActions,
  stormBaselines,
  stormSchedule,
  searchStormActions,
  STORM_DURATION_H,
} from "./storm.js";
import {
  createApr28Session,
  apr28ReferenceActions,
  APR28_DURATION_S,
  APR28_BUDGET,
} from "./apr28.js";
import { createSandboxSession, SandboxSession } from "./sandbox.js";

export const LEVEL_IDS = [
  "balance",
  "bigloss",
  "aug9",
  "network",
  "storm",
  "apr28",
  "sandbox",
];

export const LEVEL_META = {
  balance: {
    id: "balance",
    number: 1,
    title: "Balance",
    shortTitle: "Follow demand",
    goal: "Follow changing demand with one plant and hold 49.8–50.2 Hz for 90% of the shift.",
    newIdeas: [
      "The plant output ramps at 100 MW/s, so a command takes time to arrive.",
      "The storm number changes demand; the next 30 s forecast has an uncertainty band, not an exact schedule.",
      "Automatic droop acts at once, but it settles at an offset until the plant baseline is corrected.",
    ],
    docs: "../docs/00_basics.md",
    docsLabel: "Basics: frequency in plain words",
    winText: "Keep in band for at least 90% of the 120 s shift.",
    durationLabel: "120 s shift",
  },
  bigloss: {
    id: "bigloss",
    number: 2,
    title: "The big loss",
    shortTitle: "1,000 MW loss",
    goal: "Choose inertia and reserves within 2,200 units; keep frequency ≥49.2 Hz and first drop ≤0.125 Hz/s.",
    newIdeas: [
      "Two limits apply: the minimum frequency (49.2 Hz) and the 500 ms speed of frequency change (0.125 Hz/s).",
      "A common loss-of-mains relay uses 0.125 Hz/s; 0.5 Hz/s would let a 60 GVA·s system pass at about 0.38 Hz/s.",
      "Inertia sets the first slope; inertia, dynamic, fast and static reserves all cost teaching units.",
    ],
    docs: "../docs/01_frequency.md",
    docsLabel: "Frequency: the 2019 events",
    winText: "Minimum 49.2 Hz or above, 500 ms speed of change 0.125 Hz/s or less, cost within 2,200 units.",
    durationLabel: "60 s after the loss",
  },
  aug9: {
    id: "aug9",
    number: 3,
    title: "9 August 2019",
    shortTitle: "Recorded event",
    goal: "Keep frequency at least 48.8 Hz without automatic demand cut, within 1,200 units.",
    newIdeas: [
      "The recorded curve is revealed second by second with the clock; nothing ahead is shown.",
      "Inertia shapes the early fall but not the 180 s energy balance; fast response and timed pumped storage carry the sustained losses.",
      "Automatic low frequency demand disconnection (LFDD) at 48.8 Hz is a last resort, not a free fix.",
    ],
    docs: "../docs/01_frequency.md",
    docsLabel: "Frequency: validation design",
    winText: "Minimum 48.8 Hz or above without automatic demand cut over 0–180 s, cost within 1,200 units.",
    durationLabel: "0–180 s from the fault",
  },
  network: {
    id: "network",
    number: 4,
    title: "The network",
    shortTitle: "RTS-24 redispatch",
    goal: "Relieve line 1-2 after two failures; tap a bus, use − / + (10 MW).",
    newIdeas: [
      "Power follows Kirchhoff's laws on the DC network; line thickness is rating, labels show loading per cent and flow direction.",
      "Timers: 900 s above the continuous limit, 60 s above the emergency limit, 1 s above the short-time limit.",
      "Each control action is limited to 10 MW and generator output ramps at 5 MW/s, so a plan needs several timed actions.",
    ],
    docs: "../docs/03_network_and_cascades.md",
    docsLabel: "Network flows and cascades",
    winText: "No extra line trips and at most 5% of load shed.",
    durationLabel: "1,000 s simulated",
  },
  storm: {
    id: "storm",
    number: 5,
    title: "Storm week",
    shortTitle: "Repairs and security",
    goal: "Win the storm week against two comparison operators by choosing dispatch, repairs and a second crew.",
    newIdeas: [
      "Failures and repair times depend on the storm number; the dispatch table is the real Python operator model for every subset of six lines at five load levels.",
      "A safe dispatch costs more generation but prevents a new single line failure from starting a cascade; cheapest can cascade if a line fails while another is out.",
      "Repair order and a second crew reduce how long risky outage sets last; the second crew costs $200,000.",
    ],
    docs: "../docs/04_operating_the_grid.md",
    docsLabel: "Operating the grid: crews and operators",
    winText: "Total cost (generation + 10,000 USD/MWh × unserved energy + hire cost) below both comparison operators on the same storm.",
    durationLabel: "168 h storm week",
  },
  apr28: {
    id: "apr28",
    number: 6,
    title: "28 April 2025",
    shortTitle: "Overvoltage cascade",
    goal: "Keep the voltage from pushing power plants off the grid: lose no more than one group.",
    newIdeas: [
      "Losing a plant stops its reactive absorption and unloads the line, so the voltage rises and can push more groups off the grid.",
      "Before the start, choose voltage control, protection review and automatic reactors within 600 teaching units.",
      "During the run, each “Connect a reactor” command takes 60 s to arrive, so the time to act may pass while the voltage still looks normal.",
    ],
    docs: "../docs/06_voltage_and_28_april.md",
    docsLabel: "Voltage: the 28 April 2025 cascade",
    winText: "Lose no more than 355 MW (one plant group) at 90 s and stay within 600 teaching units.",
    durationLabel: "90 s from 12:32:00",
  },
  sandbox: {
    id: "sandbox",
    number: 7,
    title: "Free sandbox",
    shortTitle: "Experiment freely",
    goal: "Change inertia, demand, loss and reserves freely in an unscored sandbox.",
    newIdeas: [
      "Try the 1,000 MW loss with no response, then add inertia, response, or a static block.",
      "Lower inertia makes the first seconds steeper; reserves need time to arrive.",
      "The show equations panel uses the same one-machine model as the Python package.",
    ],
    docs: "../docs/00_basics.md",
    docsLabel: "Basics: frequency in plain words",
    winText: "No score; explore the model.",
    durationLabel: "120 s response",
  },
};

export function createSession(levelId, seed = 1, data) {
  switch (levelId) {
    case "balance":
      return createBalanceSession(seed, data);
    case "bigloss":
      return createBigLossSession(seed, data);
    case "aug9":
      return createAug9Session(seed, data);
    case "network":
      return createNetworkSession(seed, data);
    case "storm":
      return createStormSession(seed, data);
    case "apr28":
      return createApr28Session(seed, data);
    case "sandbox":
      return createSandboxSession(seed, data);
    default:
      throw new Error(`unknown level ${levelId}`);
  }
}

export function referenceActions(levelId, seed = 1, data = null) {
  switch (levelId) {
    case "balance":
      return balanceReferenceActions(seed);
    case "bigloss":
      return bigLossReferenceActions();
    case "aug9":
      return aug9ReferenceActions();
    case "network":
      return networkReferenceActions(seed, data);
    case "storm":
      return stormReferenceActions(seed, data);
    case "apr28":
      return apr28ReferenceActions();
    default:
      return [];
  }
}

export function runLevel(levelId, seed, actions, data) {
  const session = createSession(levelId, seed, data);
  if (levelId === "sandbox") {
    while (!session.isDone()) session.step();
    return { result: null, view: session.getView() };
  }
  const pending = actions
    .map((action, index) => ({ ...action, _order: index }))
    .sort((a, b) => {
      const ta = Number(a.t ?? 0);
      const tb = Number(b.t ?? 0);
      if (ta !== tb) return ta - tb;
      return a._order - b._order;
    });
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
  return session.result;
}

export function fixedDuration(levelId) {
  switch (levelId) {
    case "balance":
      return BALANCE_DURATION_S;
    case "bigloss":
      return BIGLOSS_DURATION_S;
    case "aug9":
      return AUG9_DURATION_S;
    case "network":
      return NETWORK_LEVEL_DURATION_S;
    case "storm":
      return STORM_DURATION_H;
    case "apr28":
      return APR28_DURATION_S;
    default:
      return 120;
  }
}

export {
  BALANCE_DURATION_S,
  BALANCE_DT_S,
  BALANCE_WIN_FRACTION,
  balanceLateActions,
  BIGLOSS_DURATION_S,
  BIGLOSS_BUDGET,
  BIGLOSS_TARGET_HZ,
  AUG9_DURATION_S,
  AUG9_BUDGET,
  AUG9_TARGET_HZ,
  NETWORK_LEVEL_DURATION_S,
  STORM_DURATION_H,
  APR28_DURATION_S,
  APR28_BUDGET,
  stormBaselines,
  stormSchedule,
  searchStormActions,
  SandboxSession,
};
