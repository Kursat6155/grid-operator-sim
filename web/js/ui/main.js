import { el, clear, formatNum, formatInt, formatCurrency } from "./dom.js";
import {
  renderFrequencyChart,
  renderFrequencyGauge,
  renderDemandForecastChart,
  renderSparkbars,
  renderVoltageChart,
  formatVoltageClock,
} from "./charts.js";
import { renderNetworkMap, lineName } from "./networkMap.js";
import { equationsNode } from "./equations.js";
import { LEVEL_IDS, LEVEL_META, createSession } from "../game/index.js";
import { advanceClock, clockLabel, clockRate } from "../game/pacing.js";
import { progressSummary } from "../game/progress.js";
import { scenarioNaming } from "../game/scenario.js";
import { resultSentence, stormFailureSentence, apr28Explanation } from "../game/sentences.js";
import { APR28_BUDGET } from "../game/apr28.js";

const APR28_DISCLAIMER_TEXT =
  "A teaching model with chosen numbers. The operators did not know what was coming; the official report names several factors and assigns no liability.";
const APR28_BRIEFING_LINK =
  "https://eepublicdownloads.blob.core.windows.net/public-cdn-container/clean-documents/Publications/2025/iberian-blackout/260318_Final%20report_press%20%62riefing%20PPT_Final.pdf";

const DOCS_BASE = "https://github.com/Kursat6155/grid-operator-sim/blob/main/docs/";
const DOCS_URL = {
  balance: `${DOCS_BASE}00_basics.md`,
  bigloss: `${DOCS_BASE}01_frequency.md`,
  aug9: `${DOCS_BASE}01_frequency.md`,
  network: `${DOCS_BASE}03_network_and_cascades.md`,
  storm: `${DOCS_BASE}04_operating_the_grid.md`,
  apr28: `${DOCS_BASE}06_voltage_and_28_april.md`,
  sandbox: `${DOCS_BASE}00_basics.md`,
};
const DOCS_LABEL = {
  balance: "docs/00_basics.md",
  bigloss: "docs/01_frequency.md",
  aug9: "docs/01_frequency.md",
  network: "docs/03_network_and_cascades.md",
  storm: "docs/04_operating_the_grid.md",
  apr28: "docs/06_voltage_and_28_april.md",
  sandbox: "docs/00_basics.md",
};

const HINTS = {
  balance: [
    "Watch the next 30 s demand band and the 49.8–50.2 Hz safe zone.",
    "After each demand change press Raise +100 MW or Lower −100 MW.",
    "The plant ramps at 100 MW/s; act when the change lands.",
  ],
  bigloss: [
    "Set inertia and dynamic, fast and static reserves before starting.",
    "Stay within 2,200 teaching units; choices above the budget cannot win.",
    "Meet both limits: minimum 49.2 Hz and 500 ms speed of frequency change 0.125 Hz/s.",
  ],
  aug9: [
    "Set extra fast response, inertia and pumped-storage start delay within 1,200 units.",
    "The recorded curve and your minimum appear only as the clock reaches them.",
    "Aim for minimum 48.8 Hz without automatic demand cut; storage timing matters.",
  ],
  network: [
    "Tap a bus on the map, then use − / + in 10 MW steps; at a load bus, − sheds load.",
    "Line 6-10 is out, so bus 6 is a radial leaf behind bus 2. Bus 1 sits at the sending end of overloaded line 1-2, so shedding at bus 6 or bus 2 with bus 1 balancing cuts that flow.",
    "Output ramps at 5 MW/s, so act several times before the timers trip.",
  ],
  storm: [
    "Use ↑ / ↓ on waiting jobs to choose which line is repaired next.",
    "Each day choose cheapest or safe-after-one-failure dispatch; hire a second crew if repairs queue.",
    "Win by beating both comparison operators on the same storm.",
  ],
  apr28: [
    "Before 12:32:00 choose voltage control, protection review and automatic reactors within 600 units.",
    "During the run press Connect a reactor at most four times; each command connects 60 s later.",
    "Keep losses to one group (355 MW) or less; can you do it without spending a unit?",
  ],
};

const PROGRESS_KEY = "grid-operator-sim-progress-v2";
const THEME_KEY = "grid-operator-sim-theme-v1";

const dom = {};
let data = null;
let progress = loadProgress();
let theme = loadTheme();
let session = null;
let currentLevelId = null;
let currentMeta = null;
let started = false;
let paused = false;
let speed = 1.0;
let completed = false;
let accumulator = 0.0;
let lastTs = 0.0;
let lastRenderTs = 0.0;
let forceRender = true;
let ui = {};
let resultFocused = false;
let selectedBus = null;
let showAllLineLabels = false;
let currentSeed = 1;
let autoPauseOnFailure = true;
let seenStormFailures = 0;

function $(id) {
  return document.getElementById(id);
}
function isCompact() {
  return window.matchMedia("(max-width: 680px)").matches;
}
function loadProgress() {
  try {
    const raw = localStorage.getItem(PROGRESS_KEY);
    if (!raw) return { best: {} };
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed === "object" && parsed.best) return parsed;
  } catch (error) {
    // storage unavailable
  }
  return { best: {} };
}
function saveProgress() {
  try {
    localStorage.setItem(PROGRESS_KEY, JSON.stringify(progress));
  } catch (error) {
    // ignore
  }
}
function loadTheme() {
  try {
    return localStorage.getItem(THEME_KEY) || "auto";
  } catch (error) {
    return "auto";
  }
}
function applyTheme() {
  if (!theme || theme === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", theme);
  const label = theme.charAt(0).toUpperCase() + theme.slice(1);
  if (dom.themeBtn) {
    dom.themeBtn.textContent = isCompact() ? label : `Theme: ${label}`;
    dom.themeBtn.setAttribute("aria-label", `Colour theme: ${label}. Change colour theme`);
  }
}
function cycleTheme() {
  theme = theme === "auto" ? "light" : theme === "light" ? "dark" : "auto";
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch (error) {
    // ignore
  }
  applyTheme();
}
function setLive(text) {
  if (dom.liveStatus) dom.liveStatus.textContent = text;
}

function showSelect() {
  session = null;
  currentLevelId = null;
  currentMeta = null;
  started = false;
  paused = false;
  completed = false;
  ui = {};
  dom.player.hidden = true;
  dom.levelSelect.hidden = false;
  delete document.body.dataset.level;
  if (dom.clockLabel) dom.clockLabel.textContent = "";
  dom.seedLabel.hidden = false;
  dom.newStormBtn.hidden = false;
  dom.pauseBtn.disabled = true;
  dom.pauseBtn.textContent = "Pause";
  dom.pauseBtn.setAttribute("aria-pressed", "false");
  renderLevelList();
  renderProgressPanel();
  setLive("Level menu shown.");
}

function renderLevelList() {
  clear(dom.levelList);
  for (const levelId of LEVEL_IDS) {
    const meta = LEVEL_META[levelId];
    const best = progress.best[levelId];
    const card = el("button", {
      class: "level-card",
      type: "button",
      "aria-label": `Open level ${meta.number}: ${meta.title}`,
      onclick: () => openLevel(levelId),
    });
    card.appendChild(
      el("div", { class: "card-top" }, [
        el("span", { class: "card-number", text: `LEVEL ${meta.number}` }),
        best
          ? el("span", {
              class: `badge ${best.won ? "badge-good" : "badge-bad"}`,
              text: best.won ? `Cleared · ${best.score}` : "Not cleared yet",
            })
          : el("span", { class: "badge", text: "Not played" }),
      ]),
    );
    card.appendChild(el("h3", { text: meta.title }));
    card.appendChild(el("p", { text: meta.goal }));
    dom.levelList.appendChild(card);
  }
}

function renderProgressPanel() {
  dom.progressSummary.textContent = progressSummary(progress.best);
}

function updateGlobalControls() {
  const canPause = Boolean(session) && started && !completed && currentLevelId !== null;
  dom.pauseBtn.disabled = !canPause;
  dom.pauseBtn.textContent = paused ? "Resume" : "Pause";
  if (ui.startBtn && started && !completed && currentLevelId !== "sandbox") {
    ui.startBtn.textContent = paused ? "Paused" : "Running";
  }
  dom.pauseBtn.setAttribute("aria-pressed", String(paused));
  dom.pauseBtn.setAttribute("aria-label", paused ? "Resume simulation" : "Pause simulation");
  for (const btn of dom.speedButtons) {
    const value = Number(btn.dataset.speed);
    btn.setAttribute("aria-pressed", String(Math.abs(value - speed) < 1e-9));
  }
}

function updateClockLabel(view = null) {
  if (!dom.clockLabel) return;
  if (!session || !currentLevelId) {
    dom.clockLabel.textContent = "";
    return;
  }
  dom.clockLabel.textContent = clockLabel(currentLevelId, view || session.getView(), speed);
}

function setSpeed(value) {
  speed = Number(value);
  updateGlobalControls();
  updateClockLabel();
  forceRender = true;
  setLive(`Simulation speed set to ${speed} times.`);
}
function togglePause() {
  if (!session || !started || completed) return;
  paused = !paused;
  updateGlobalControls();
  setLive(paused ? "Simulation paused." : "Simulation resumed.");
  forceRender = true;
}

function openLevel(levelId, seed = 1) {
  if (!data || !LEVEL_META[levelId]) return;
  window.scrollTo({ top: 0, left: 0, behavior: "auto" });
  currentLevelId = levelId;
  currentMeta = LEVEL_META[levelId];
  currentSeed = Number(seed);
  session = createSession(levelId, currentSeed, data);
  started = levelId === "sandbox";
  paused = false;
  speed = 1.0;
  completed = false;
  accumulator = 0;
  forceRender = true;
  resultFocused = false;
  selectedBus = null;
  showAllLineLabels = false;
  lastTs = 0;
  autoPauseOnFailure = true;
  seenStormFailures = 0;
  ui = {};
  dom.levelSelect.hidden = true;
  dom.player.hidden = false;
  document.body.dataset.level = levelId;
  dom.levelNumber.textContent = `Level ${currentMeta.number}`;
  dom.levelTitle.textContent = currentMeta.title;
  dom.levelGoal.textContent = currentMeta.goal;
  const naming = scenarioNaming(levelId, currentSeed);
  dom.seedLabel.hidden = !naming.show;
  dom.newStormBtn.hidden = !naming.show;
  if (naming.show) {
    dom.seedLabel.textContent = naming.badge;
    dom.newStormBtn.textContent = naming.button;
  }
  clear(dom.stageReadout);
  clear(dom.stageVisual);
  clear(dom.resultSlot);
  clear(dom.controlsSlot);
  clear(dom.ideasSlot);
  clear(dom.docsSlot);
  clear(dom.equationsSlot);
  clear(dom.briefingSlot);
  dom.stageVisual.hidden = false;
  dom.controlsSlot.hidden = false;
  dom.stageVisual.classList.remove("visual-panel");
  buildPlayerChrome();
  buildLevelUI();
  updateGlobalControls();
  const backButton = $("back-btn");
  if (backButton) backButton.focus({ preventScroll: true });
  renderLive(true);
  setLive(`Opened level ${currentMeta.number}: ${currentMeta.title}.`);
}
function startNewStorm() {
  if (!currentLevelId) return;
  openLevel(currentLevelId, currentSeed + 1);
  const naming = scenarioNaming(currentLevelId, currentSeed);
  setLive(`${naming.noun || "Scenario"} ${currentSeed} started.`);
}

function docsBlock() {
  const block = el("div");
  block.appendChild(
    el("p", { class: "small" }, [
      "Background page: ",
      el("a", {
        class: "docs-link",
        href: DOCS_URL[currentLevelId],
        target: "_blank",
        rel: "noopener",
        text: `${DOCS_LABEL[currentLevelId]} ↗`,
        "aria-label": `Open documentation page ${DOCS_LABEL[currentLevelId]} in a new tab`,
      }),
    ]),
  );
  return block;
}

function buildPlayerChrome() {
  const details = el("details", { class: "side-details panel" });
  details.appendChild(
    el("summary", { text: "Background, new ideas and docs" }),
  );
  const body = el("div", { class: "side-body" });
  body.appendChild(el("h3", { text: "New ideas" }));
  const list = el("ul", { class: "ideas-list" });
  for (const idea of currentMeta.newIdeas.slice(0, 3)) list.appendChild(el("li", { text: idea }));
  body.appendChild(list);
  body.appendChild(docsBlock());
  details.appendChild(body);
  clear(dom.ideasSlot);
  dom.ideasSlot.appendChild(details);
  clear(dom.docsSlot);
  dom.docsSlot.hidden = true;
  clear(dom.equationsSlot);
  dom.equationsSlot.appendChild(equationsNode(currentLevelId));
}

function makeReadout(label) {
  const valueEl = el("span", { class: "value", text: "—" });
  const node = el("div", { class: "readout" }, [
    el("span", { class: "label", text: label }),
    valueEl,
  ]);
  dom.stageReadout.appendChild(node);
  return valueEl;
}
function displayLineForPos(pos) {
  const branch = data?.network?.case?.branches?.[Number(pos)];
  if (branch) return lineName(branch);
  return `line ${pos}`;
}
function setReadout(node, text, status = "") {
  if (!node) return;
  node.textContent = text;
  node.classList.remove("status-good", "status-bad", "status-warn");
  if (status) node.classList.add(`status-${status}`);
}
function hintList(levelId) {
  const ol = el("ol", { class: "hint-list" });
  for (const text of HINTS[levelId] || []) ol.appendChild(el("li", { text }));
  return ol;
}
function appendBriefingDetails(title, nodes) {
  clear(dom.briefingSlot);
  const details = el("details", { class: "side-details panel" });
  details.appendChild(el("summary", { text: title }));
  const body = el("div", { class: "side-body" });
  for (const node of nodes) body.appendChild(node);
  details.appendChild(body);
  dom.briefingSlot.appendChild(details);
}
function startButton() {
  const btn = el("button", {
    class: "btn",
    type: "button",
    text: started ? "Running" : "Start",
    disabled: started || completed,
    onclick: () => {
      if (!session || completed) return;
      started = true;
      paused = false;
      accumulator = 0;
      updateGlobalControls();
      renderControlsState();
      forceRender = true;
      setLive("Simulation started.");
    },
  });
  return btn;
}
function historyButtons() {
  const wrap = el("div", { class: "result-actions" });
  wrap.appendChild(
    el("button", {
      class: "btn",
      type: "button",
      text: "Try again",
      onclick: () => openLevel(currentLevelId),
    }),
  );
  const idx = LEVEL_IDS.indexOf(currentLevelId);
  const nextIds = LEVEL_IDS.filter((id) => id !== "sandbox");
  const nextId = idx >= 0 && idx + 1 < LEVEL_IDS.length ? LEVEL_IDS[idx + 1] : null;
  if (nextId) {
    wrap.appendChild(
      el("button", {
        class: "btn btn-secondary",
        type: "button",
        text: `Next level: ${LEVEL_META[nextId].title}`,
        onclick: () => openLevel(nextId),
      }),
    );
  }
  wrap.appendChild(
    el("button", {
      class: "btn btn-secondary",
      type: "button",
      text: "All levels",
      onclick: () => showSelect(),
    }),
  );
  return wrap;
}
function formatSimTime(levelId, time) {
  if (levelId === "storm") return `${formatNum(time, 1)} h`;
  if (levelId === "apr28") return formatVoltageClock(time);
  return `${formatNum(time, 1)} s`;
}

// ---------------------------------------------------------------------------
// Level 1: Balance
// ---------------------------------------------------------------------------
function buildBalance() {
  ui.freq = makeReadout("Frequency");
  ui.bandStatus = makeReadout("Band 49.8–50.2 Hz");
  ui.demand = makeReadout("Demand");
  ui.plant = makeReadout("Plant output / target");
  ui.ramp = makeReadout("Ramp gap");
  ui.inBand = makeReadout("Time in band");
  ui.gauge = el("div", { class: "gauge-wrap" });
  ui.chart = el("div");
  ui.forecast = el("div", { class: "forecast-wrap" });
  dom.stageVisual.appendChild(ui.gauge);
  dom.stageVisual.appendChild(ui.chart);
  dom.stageVisual.appendChild(ui.forecast);
  dom.stageVisual.appendChild(
    el("div", { class: "legend" }, [
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch" }),
        "Simulated frequency",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-band" }),
        "Safe band 49.8–50.2 Hz",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-forecast" }),
        "Demand forecast band",
      ]),
    ]),
  );
  const controls = el("div", { class: "control-block" });
  controls.appendChild(el("h3", { text: "Plant output" }));
  controls.appendChild(hintList("balance"));
  const row = el("div", { class: "control-row" });
  ui.lowerBtn = el("button", {
    class: "btn btn-secondary",
    type: "button",
    text: "Lower −100 MW",
    onclick: () => applyBalanceDelta(-100),
  });
  ui.raiseBtn = el("button", {
    class: "btn",
    type: "button",
    text: "Raise +100 MW",
    onclick: () => applyBalanceDelta(100),
  });
  row.appendChild(ui.lowerBtn);
  row.appendChild(ui.raiseBtn);
  row.appendChild(startButton());
  ui.startBtn = row.querySelector("button:last-child");
  controls.appendChild(row);
  dom.controlsSlot.appendChild(controls);
  appendBriefingDetails("How level 1 works", [
    el("p", {
      class: "small",
      text: "The safe band is 49.8–50.2 Hz for at least 90% of the 120 s shift. Automatic droop limits the fall, but only a plant baseline correction removes the sustained offset. Reacting 3 s late scores lower; 8 s late loses.",
    }),
  ]);
}
function applyBalanceDelta(mw) {
  if (!session || completed || !started) return;
  try {
    session.applyAction({ type: "delta", mw });
    setLive(mw > 0 ? "Plant raised by 100 MW target." : "Plant lowered by 100 MW target.");
    forceRender = true;
  } catch (error) {
    setLive(error.message);
  }
}
function renderBalance() {
  const view = session.getView();
  const freq = view.frequency;
  const inBand = freq >= 49.8 && freq <= 50.2;
  setReadout(ui.freq, `${formatNum(freq, 3)} Hz`, started ? (inBand ? "good" : "bad") : "");
  setReadout(
    ui.bandStatus,
    !started && !view.result ? "Not started" : inBand ? "Inside band" : "Outside band",
    started ? (inBand ? "good" : "bad") : "",
  );
  setReadout(ui.demand, `${formatInt(view.demand_mw)} MW`);
  setReadout(ui.plant, `${formatInt(view.plant_output_mw)} / ${formatInt(view.plant_target_mw)} MW`);
  setReadout(ui.ramp, `${formatNum(view.ramp_gap_mw, 0)} MW`);
  setReadout(ui.inBand, `${formatNum(view.in_band_fraction * 100, 0)}%`, view.in_band_fraction >= 0.9 ? "good" : "warn");
  renderFrequencyGauge(ui.gauge, {
    value: started || view.result ? freq : null,
    min: 49.2,
    max: 50.5,
    low: 49.8,
    high: 50.2,
    label: "Frequency",
    status: started ? (inBand ? "Inside safe band." : "Outside safe band.") : "Not started.",
    compact: isCompact(),
  });
  const tMax = view.time;
  renderFrequencyChart(ui.chart, {
    duration: view.duration,
    series: [
      { times: view.trace.times, values: view.trace.frequency_hz, kind: "model", maxTime: tMax },
    ],
    band: { low: 49.8, high: 50.2, label: "Safe 49.8–50.2 Hz" },
    yBounds: [49.1, 50.3],
    currentTime: started || view.result ? tMax : null,
    compact: isCompact(),
    ariaLabel: `Frequency chart. Now ${formatNum(freq, 3)} hertz, ${inBand ? "inside" : "outside"} safe band. Time in band ${formatNum(view.in_band_fraction * 100, 0)} percent.`,
  });
  renderDemandForecastChart(ui.forecast, {
    points: view.forecast.points,
    compact: isCompact(),
    ariaLabel: `Next 30 second demand forecast around ${Math.round(view.forecast.nominal_mw)} megawatts, uncertainty band about ${Math.round(view.forecast.uncertainty_mw)} megawatts at the end.`,
  });
}

// ---------------------------------------------------------------------------
// Level 2: The big loss
// ---------------------------------------------------------------------------
function buildBigLoss() {
  ui.freq = makeReadout("Frequency");
  ui.minFreq = makeReadout("Minimum so far");
  ui.rocof = makeReadout("Speed of frequency change");
  ui.cost = makeReadout("Cost (teaching units)");
  ui.status = makeReadout("Limits 49.2 Hz / 0.125 Hz/s");
  ui.gauge = el("div", { class: "gauge-wrap" });
  ui.chart = el("div");
  dom.stageVisual.appendChild(ui.gauge);
  dom.stageVisual.appendChild(ui.chart);
  dom.stageVisual.appendChild(
    el("div", { class: "legend" }, [
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch" }),
        "Simulated frequency",
      ]),
      el("span", { class: "legend-item", text: "Dashed line: 49.2 Hz limit" }),
    ]),
  );
  ui.sliders = {};
  const controls = el("div", { class: "control-block" });
  controls.appendChild(el("h3", { text: "Choose before the loss" }));
  controls.appendChild(hintList("bigloss"));
  const grid = el("div", { class: "slider-grid" });
  const definitions = [
    ["inertia_gva_s", "Inertia (GVA·s)", (v) => `${formatNum(v, 0)} GVA·s`],
    ["dynamic_mw", "Dynamic reserve (MW)", (v) => `${formatNum(v, 0)} MW`],
    ["enhanced_mw", "Fast enhanced reserve (MW)", (v) => `${formatNum(v, 0)} MW`],
    ["static_mw", "Static reserve (MW)", (v) => `${formatNum(v, 0)} MW`],
  ];
  for (const [key, label, formatter] of definitions) {
    const limits = session.getView().limits[key];
    const input = el("input", {
      id: `slider-${key}`,
      type: "range",
      min: limits.min,
      max: limits.max,
      step: limits.step,
      value: session.config[key],
      "aria-label": `${label}, cost ${limits.cost} teaching units per unit`,
      oninput: () => updateBigLossConfigFromSliders(),
    });
    const valueSpan = el("span", { class: "slider-value" });
    const row = el("div", { class: "slider-row" }, [
      el("label", { for: `slider-${key}` }, [el("span", { text: label }), valueSpan]),
      input,
    ]);
    ui.sliders[key] = { input, valueSpan, formatter };
    grid.appendChild(row);
  }
  controls.appendChild(grid);
  ui.costLine = el("p", { class: "status-note" });
  controls.appendChild(ui.costLine);
  const row = el("div", { class: "control-row" });
  ui.startBtn = startButton();
  row.appendChild(ui.startBtn);
  controls.appendChild(row);
  dom.controlsSlot.appendChild(controls);
  appendBriefingDetails("Why the relay setting is 0.125 Hz/s", [
    el("p", {
      class: "small",
      text: "The speed of frequency change (RoCoF) limit is 0.125 Hz/s over a 500 ms window. A looser 0.5 Hz/s limit would pass a 60 GVA·s machine at about 0.38 Hz/s, so it would not force enough inertia. Inertia sets the early slope, while dynamic, enhanced and static reserves carry the sustained gap. All costs are teaching units, not market prices.",
    }),
  ]);
  syncBigLossSliders();
}
function updateBigLossConfigFromSliders() {
  if (!session || completed || started) return;
  const config = {};
  for (const [key, entry] of Object.entries(ui.sliders)) config[key] = Number(entry.input.value);
  session.applyAction({ type: "config", ...config });
  syncBigLossSliders();
  forceRender = true;
}
function syncBigLossSliders() {
  const view = session.getView();
  for (const [key, entry] of Object.entries(ui.sliders)) {
    entry.input.value = String(view.config[key]);
    entry.valueSpan.textContent = entry.formatter(Number(view.config[key]));
  }
  ui.costLine.textContent = `Cost: ${formatNum(view.cost, 0)} of budget ${formatNum(view.budget, 0)} teaching units.`;
}
function renderBigLoss() {
  const view = session.getView();
  const showing = started || Boolean(view.result);
  const minSoFar = showing ? view.minimum_hz : null;
  const rocof = showing ? view.rocof_500ms_hz_per_s : null;
  const freqOk = minSoFar !== null && minSoFar >= 49.2 - 1e-9;
  const rocofOk = rocof !== null && Math.abs(rocof) <= 0.125 + 1e-9;
  const costOk = view.cost <= view.budget + 1e-9;
  setReadout(ui.freq, showing ? `${formatNum(view.frequency, 3)} Hz` : "Not started");
  setReadout(ui.minFreq, minSoFar === null ? "—" : `${formatNum(minSoFar, 3)} Hz`, showing ? (freqOk ? "good" : "bad") : "");
  setReadout(
    ui.rocof,
    rocof === null ? "—" : `${formatNum(Math.abs(rocof), 3)} Hz/s`,
    rocof === null ? "" : rocofOk ? "good" : "bad",
  );
  setReadout(ui.cost, `${formatNum(view.cost, 0)} / ${formatNum(view.budget, 0)}`, costOk ? "good" : "bad");
  setReadout(
    ui.status,
    !showing ? "Not started" : freqOk && rocofOk ? "Both limits met" : "Limit missed",
    !showing ? "" : freqOk && rocofOk ? "good" : "bad",
  );
  renderFrequencyGauge(ui.gauge, {
    value: showing ? view.frequency : null,
    min: 48.4,
    max: 50.2,
    threshold: 49.2,
    label: "Frequency",
    status: showing ? (freqOk ? "Above the 49.2 hertz limit so far." : "Below the 49.2 hertz limit.") : "Not started.",
    compact: isCompact(),
  });
  renderFrequencyChart(ui.chart, {
    duration: view.duration,
    series: [
      { times: view.trace.times, values: view.trace.frequency_hz, kind: "model", maxTime: view.time },
    ],
    threshold: 49.2,
    thresholdLabel: "49.2 Hz limit",
    currentTime: showing ? view.time : null,
    markers:
      showing && view.trace.times.length > 0
        ? [{ time: view.time, value: view.frequency, kind: "model", label: "" }]
        : [],
    compact: isCompact(),
    ariaLabel: `Frequency after a 1000 megawatt loss. ${showing ? `Minimum so far ${formatNum(minSoFar, 3)} hertz` : "Not started"}.`,
  });
}

// ---------------------------------------------------------------------------
// Level 3: 9 August 2019
// ---------------------------------------------------------------------------
function buildAug9() {
  ui.freq = makeReadout("Frequency");
  ui.minFreq = makeReadout("Minimum so far");
  ui.cost = makeReadout("Cost (teaching units)");
  ui.status = makeReadout("48.8 Hz limit");
  ui.lfdd = makeReadout("Automatic demand cut");
  ui.gauge = el("div", { class: "gauge-wrap" });
  ui.chart = el("div");
  dom.stageVisual.appendChild(ui.gauge);
  dom.stageVisual.appendChild(ui.chart);
  dom.stageVisual.appendChild(
    el("div", { class: "legend" }, [
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-recorded" }),
        "Recorded 9 August 2019 (revealed with clock)",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch" }),
        "Your simulated curve",
      ]),
      el("span", { class: "legend-item", text: "Dashed line: 48.8 Hz demand cut" }),
    ]),
  );
  ui.sliders = {};
  const controls = el("div", { class: "control-block" });
  controls.appendChild(el("h3", { text: "Choose response and timed pumped storage" }));
  controls.appendChild(hintList("aug9"));
  const grid = el("div", { class: "slider-grid" });
  const definitions = [
    ["extra_inertia_gva_s", "Extra inertia (GVA·s)", (v) => `${formatNum(v, 0)} GVA·s`],
    ["extra_fast_mw", "Extra fast response (MW)", (v) => `${formatNum(v, 0)} MW`],
    ["pumped_mw", "Pumped storage start (MW)", (v) => `${formatNum(v, 0)} MW`],
    ["pumped_start_s", "Pumped storage delay (s)", (v) => `${formatNum(v, 0)} s`],
  ];
  for (const [key, label, formatter] of definitions) {
    const limits = session.getView().limits[key];
    const input = el("input", {
      id: `slider-${key}`,
      type: "range",
      min: limits.min,
      max: limits.max,
      step: limits.step,
      value: session.config[key],
      "aria-label": `${label}, cost ${limits.cost} teaching units per unit`,
      oninput: () => updateAug9ConfigFromSliders(),
    });
    const valueSpan = el("span", { class: "slider-value" });
    const row = el("div", { class: "slider-row" }, [
      el("label", { for: `slider-${key}` }, [el("span", { text: label }), valueSpan]),
      input,
    ]);
    ui.sliders[key] = { input, valueSpan, formatter };
    grid.appendChild(row);
  }
  controls.appendChild(grid);
  ui.costLine = el("p", { class: "status-note" });
  controls.appendChild(ui.costLine);
  const row = el("div", { class: "control-row" });
  ui.startBtn = startButton();
  row.appendChild(ui.startBtn);
  controls.appendChild(row);
  dom.controlsSlot.appendChild(controls);
  appendBriefingDetails("9 August 2019 accounts", [
    el("p", {
      class: "small",
      text: "The 180 s window uses the operator inputs account with as-delivered response; extra fast response costs 4 per MW, extra inertia 3 per GVA·s and pumped storage 2 per MW. The window includes the later 187 MW loss at 85 s. The operator model is partly circular: its -430 MW RoCoF loss, -100 MW output drift and -200 MW protection effect were inferred from the same frequency trace. Automatic demand cut (LFDD) at 48.8 Hz is modelled as one latched step.",
    }),
  ]);
  syncAug9Sliders();
}
function updateAug9ConfigFromSliders() {
  if (!session || completed || started) return;
  const config = {};
  for (const [key, entry] of Object.entries(ui.sliders)) config[key] = Number(entry.input.value);
  session.applyAction({ type: "config", ...config });
  syncAug9Sliders();
  forceRender = true;
}
function syncAug9Sliders() {
  const view = session.getView();
  for (const [key, entry] of Object.entries(ui.sliders)) {
    entry.input.value = String(view.config[key]);
    entry.valueSpan.textContent = entry.formatter(Number(view.config[key]));
  }
  ui.costLine.textContent = `Cost: ${formatNum(view.cost, 0)} of budget ${formatNum(view.budget, 0)} teaching units.`;
}
function renderAug9() {
  const view = session.getView();
  const showing = started || Boolean(view.result);
  const minSoFar = showing ? view.minimum_hz : null;
  const above = minSoFar !== null && minSoFar >= 48.8 - 1e-9;
  setReadout(ui.freq, showing ? `${formatNum(view.frequency, 3)} Hz` : "Not started");
  setReadout(ui.minFreq, minSoFar === null ? "—" : `${formatNum(minSoFar, 3)} Hz`, showing ? (above ? "good" : "bad") : "");
  setReadout(ui.cost, `${formatNum(view.cost, 0)} / ${formatNum(view.budget, 0)}`, view.cost <= view.budget + 1e-9 ? "good" : "bad");
  setReadout(ui.status, !showing ? "Not started" : above ? "Above 48.8 Hz" : "Below 48.8 Hz", showing ? (above ? "good" : "bad") : "");
  setReadout(
    ui.lfdd,
    view.lfdd_triggered_so_far
      ? `Triggered at ${formatNum(view.lfdd_trigger_time_s, 1)} s`
      : showing ? "Not triggered so far" : "Not started",
    view.lfdd_triggered_so_far ? "bad" : "",
  );
  renderFrequencyGauge(ui.gauge, {
    value: showing ? view.frequency : null,
    min: 48.4,
    max: 50.2,
    threshold: 48.8,
    label: "Frequency",
    status: showing ? (above ? "Above the 48.8 hertz limit so far." : "Below the 48.8 hertz limit.") : "Not started.",
    compact: isCompact(),
  });
  const observed = view.observed;
  renderFrequencyChart(ui.chart, {
    duration: view.duration,
    series: [
      { times: observed.times, values: observed.frequency_hz, kind: "recorded", maxTime: view.time },
      { times: view.trace.times, values: view.trace.frequency_hz, kind: "model", maxTime: view.time },
    ],
    threshold: 48.8,
    thresholdLabel: "48.8 Hz demand cut",
    yBounds: [48.55, 50.08],
    currentTime: showing ? view.time : null,
    compact: isCompact(),
    ariaLabel: `${showing ? "Frequency chart comparing recorded 9 August 2019 with your simulation" : "9 August 2019 chart, not started"}. ${showing ? `Minimum so far ${formatNum(minSoFar, 3)} hertz` : ""}.`,
  });
}

// ---------------------------------------------------------------------------
// Level 6: 28 April 2025 overvoltage cascade
// ---------------------------------------------------------------------------
function apr28DisclaimerNode() {
  return el("p", { class: "apr28-disclaimer" }, [
    `${APR28_DISCLAIMER_TEXT} `,
    el("a", {
      href: APR28_BRIEFING_LINK,
      target: "_blank",
      rel: "noopener",
      text: "ENTSO-E briefing",
    }),
    " · ",
    el("a", {
      href: DOCS_URL.apr28,
      target: "_blank",
      rel: "noopener",
      text: "docs/06_voltage_and_28_april.md",
    }),
  ]);
}
function buildApr28() {
  ui.voltage = makeReadout("Voltage");
  ui.generation = makeReadout("Generation connected");
  ui.lost = makeReadout("MW lost");
  ui.cost = makeReadout("Cost (teaching units)");
  ui.chart = el("div");
  dom.stageVisual.appendChild(ui.chart);
  dom.stageVisual.appendChild(
    el("div", { class: "legend", "aria-label": "Voltage chart legend" }, [
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch" }),
        "Voltage",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-threshold" }),
        "420 kV upper limit (Portugal) and 435 kV (Spain)",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-trip" }),
        "Trip marker with MW lost",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-reported" }),
        "Reported trips: ticks on the time axis",
      ]),
    ]),
  );
  const controls = el("div", { class: "control-block" });
  // Hidden during the run, so the reactor button is in view on a phone.
  ui.apr28Prep = el("div");
  controls.appendChild(ui.apr28Prep);
  ui.apr28Prep.appendChild(el("h3", { text: "Choose before 12:32:00" }));
  ui.apr28Prep.appendChild(hintList("apr28"));
  const grid = el("div", { class: "slider-grid" });
  const limits = session.getView().limits;
  ui.controlInput = el("input", {
    id: "apr28-control",
    type: "range",
    min: limits.control_pct.min,
    max: limits.control_pct.max,
    step: limits.control_pct.step,
    value: session.config.control_pct,
    "aria-label": "Plants on voltage control, 0 to 50 percent in steps of 10, 10 teaching units per percent",
    oninput: () => updateApr28ConfigFromInputs(),
  });
  ui.controlValue = el("span", { class: "slider-value" });
  grid.appendChild(
    el("div", { class: "slider-row" }, [
      el("label", { for: "apr28-control" }, [
        el("span", { text: "Plants on voltage control (10 units per %)" }),
        ui.controlValue,
      ]),
      ui.controlInput,
    ]),
  );
  ui.autoInput = el("input", {
    id: "apr28-auto",
    type: "range",
    min: limits.auto_reactors.min,
    max: limits.auto_reactors.max,
    step: limits.auto_reactors.step,
    value: session.config.auto_reactors,
    "aria-label": "Automatic reactors, 0 to 2, 150 teaching units each",
    oninput: () => updateApr28ConfigFromInputs(),
  });
  ui.autoValue = el("span", { class: "slider-value" });
  grid.appendChild(
    el("div", { class: "slider-row" }, [
      el("label", { for: "apr28-auto" }, [
        el("span", { text: "Automatic reactors (150 units each)" }),
        ui.autoValue,
      ]),
      ui.autoInput,
    ]),
  );
  ui.protectionInput = el("input", {
    id: "apr28-protection",
    type: "checkbox",
    checked: Boolean(session.config.protection_review),
    onchange: () => updateApr28ConfigFromInputs(),
  });
  grid.appendChild(
    el("div", { class: "slider-row" }, [
      el("label", { class: "check-row", for: "apr28-protection" }, [
        ui.protectionInput,
        "Protection review (thresholds 440 kV), 400 units",
      ]),
    ]),
  );
  ui.apr28Prep.appendChild(grid);
  ui.apr28Cost = el("p", { class: "status-note" });
  ui.apr28Prep.appendChild(ui.apr28Cost);
  const commandRow = el("div", { class: "control-row" });
  ui.reactorBtn = el("button", {
    class: "btn btn-secondary",
    type: "button",
    text: "Connect a reactor",
    onclick: () => connectApr28Reactor(),
  });
  commandRow.appendChild(ui.reactorBtn);
  ui.startBtn = startButton();
  commandRow.appendChild(ui.startBtn);
  controls.appendChild(commandRow);
  ui.commandsNote = el("p", { class: "status-note" });
  controls.appendChild(ui.commandsNote);
  ui.commandsList = el("ul", { class: "queue-list apr28-commands" });
  controls.appendChild(ui.commandsList);
  ui.apr28Message = el("p", { class: "form-message", role: "status" });
  controls.appendChild(ui.apr28Message);
  controls.appendChild(apr28DisclaimerNode());
  dom.controlsSlot.appendChild(controls);
  appendBriefingDetails("28 April 2025: reported facts and chosen model numbers", [
    el("p", {
      class: "small",
      text: "The three reported losses were 355 MW at 12:32:57, 727 MW at 12:33:16 and 928 MW at 12:33:17. The model chooses its first thresholds so its first three trips fall near 57, 76 and 77 s; that match is not validation. Upper limits in the briefing are 420 kV in Portugal and 435 kV in Spain.",
    }),
    el("p", {
      class: "small",
      text: "Win by losing no more than 355 MW at 12:33:30 within 600 units. Score is 0 if not won, otherwise round(60 + 25 if nothing is lost + 15 × (1 - cost / 600)).",
    }),
  ]);
  syncApr28Controls();
}
function updateApr28ConfigFromInputs() {
  if (!session || completed || started) return;
  const config = {
    control_pct: Number(ui.controlInput.value),
    protection_review: Boolean(ui.protectionInput.checked),
    auto_reactors: Number(ui.autoInput.value),
  };
  try {
    session.applyAction({ type: "config", ...config });
    syncApr28Controls();
    updateGlobalControls();
    renderControlsState();
    forceRender = true;
  } catch (error) {
    ui.apr28Message.textContent = error.message;
    setLive(`Error: ${error.message}`);
  }
}
function syncApr28Controls() {
  const view = session.getView();
  ui.controlInput.value = String(view.config.control_pct);
  ui.controlValue.textContent = `${view.config.control_pct}%`;
  ui.autoInput.value = String(view.config.auto_reactors);
  ui.autoValue.textContent = String(view.config.auto_reactors);
  ui.protectionInput.checked = Boolean(view.config.protection_review);
  const costOk = view.cost <= view.budget + 1e-9;
  ui.apr28Cost.textContent = costOk
    ? `Cost: ${formatNum(view.cost, 0)} of budget ${formatNum(view.budget, 0)} teaching units.`
    : `Cost: ${formatNum(view.cost, 0)} of budget ${formatNum(view.budget, 0)} teaching units. Over budget: lower the plan to start.`;
  ui.apr28Cost.classList.toggle("status-bad", !costOk);
}
function connectApr28Reactor() {
  if (!session || completed) return;
  if (!started) {
    setLive("Start the run first.");
    return;
  }
  try {
    const record = session.applyAction({ type: "reactor" });
    const view = session.getView();
    ui.apr28Message.textContent = `Reactor command ${view.command_count} sent; it arrives at ${formatVoltageClock(record.arrival_t)} after 60 s.`;
    ui.apr28Message.classList.add("ok");
    setLive(ui.apr28Message.textContent);
  } catch (error) {
    ui.apr28Message.textContent = error.message;
    ui.apr28Message.classList.remove("ok");
    setLive(`Error: ${error.message}`);
  }
  forceRender = true;
  renderLive(true);
}
function renderApr28(view) {
  const showing = started || Boolean(view.result);
  ui.apr28Prep.hidden = showing;
  const voltage = view.voltage_kv;
  const lost = view.lost_mw;
  const lostOk = lost <= view.max_lost_mw + 1e-9;
  const voltStatus = voltage > 435 ? "bad" : voltage > 420 ? "warn" : "good";
  setReadout(ui.voltage, `${formatNum(voltage, 1)} kV`, showing ? voltStatus : "");
  setReadout(ui.generation, `${formatInt(view.generation_mw)} MW`);
  setReadout(ui.lost, `${formatInt(lost)} MW`, showing ? (lostOk ? "good" : "bad") : "");
  setReadout(
    ui.cost,
    `${formatNum(view.cost, 0)} / ${formatNum(view.budget, 0)}`,
    view.cost <= view.budget + 1e-9 ? "good" : "bad",
  );
  renderVoltageChart(ui.chart, {
    duration: view.duration,
    series: [
      {
        times: view.trace.times_s,
        values: view.trace.voltages_kv,
        kind: "model",
        maxTime: showing || view.result ? view.time : 0,
      },
    ],
    trips: view.trips,
    reportedTrips: view.reported_trips,
    currentTime: showing && !view.result ? view.time : null,
    compact: isCompact(),
    ariaLabel: `${showing ? "Voltage chart from 12:32:00" : "Voltage chart, not started"}. Now ${formatNum(voltage, 1)} kilovolts, generation connected ${Math.round(view.generation_mw)} megawatts, ${Math.round(lost)} megawatts lost.`,
  });
  ui.commandsNote.textContent =
    view.command_count === 0
      ? `No reactor commands sent (at most ${view.max_commands}, free during the run).`
      : `${view.command_count} of ${view.max_commands} reactor commands sent.`;
  const signature = view.commands
    .map((cmd) => `${cmd.index}:${cmd.arrived}:${cmd.remaining_s.toFixed(1)}`)
    .join("|");
  if (signature !== ui.commandsSignature) {
    ui.commandsSignature = signature;
    clear(ui.commandsList);
    for (const command of view.commands) {
      const text = command.arrived
        ? `Command ${command.index}: reactor connected at ${formatVoltageClock(command.arrival_t)}.`
        : `Command ${command.index}: arrives in ${formatNum(command.remaining_s, 1)} s (${formatVoltageClock(command.arrival_t)}).`;
      ui.commandsList.appendChild(el("li", { class: "queue-item" }, [
        el("span", { class: "queue-main", text }),
      ]));
    }
  }
}

// ---------------------------------------------------------------------------
// Level 4: The network
// ---------------------------------------------------------------------------
function buildNetwork() {
  ui.overloads = makeReadout("Overload timers");
  ui.shed = makeReadout("Load shed");
  ui.tripped = makeReadout("Extra line trips");
  ui.outages = makeReadout("Lines out of service");
  ui.ramp = makeReadout("Pending ramp");
  ui.map = el("div", { class: "map-wrap" });
  ui.timers = el("div");
  dom.stageVisual.appendChild(ui.map);
  dom.stageVisual.appendChild(
    el("div", { class: "legend", "aria-label": "Map legend" }, [
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-overloaded" }),
        "Overloaded line (red dashed) with timer",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-loaded" }),
        "Line loaded above 70% (amber, % label shown)",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch" }),
        "Line within rating",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-outaged" }),
        "Line out of service",
      ]),
      el("span", { class: "legend-item", text: "Line thickness = rating; arrow = flow direction" }),
    ]),
  );
  const controls = el("div", { class: "control-block" });
  controls.appendChild(el("h3", { text: "Select a bus, then adjust" }));
  controls.appendChild(hintList("network"));
  const dock = el("div", { class: "control-dock network-dock" });
  ui.busInfo = el("p", { class: "status-note strong-note", text: "No bus selected." });
  dock.appendChild(ui.busInfo);
  const busRow = el("div", { class: "control-row" });
  ui.minusBtn = el("button", {
    class: "btn btn-secondary",
    type: "button",
    text: "− 10 MW",
    onclick: () => adjustSelectedBus(-1),
  });
  ui.plusBtn = el("button", {
    class: "btn btn-secondary",
    type: "button",
    text: "+ 10 MW",
    onclick: () => adjustSelectedBus(1),
  });
  busRow.appendChild(ui.minusBtn);
  busRow.appendChild(ui.plusBtn);
  dock.appendChild(busRow);
  ui.labelsBtn = el("button", {
    class: "btn btn-secondary",
    type: "button",
    text: "Show all line labels",
    "aria-pressed": "false",
    onclick: () => toggleMapLabels(),
  });
  const labelsRow = el("div", { class: "control-row" });
  labelsRow.appendChild(ui.labelsBtn);
  controls.appendChild(labelsRow);

  const keyboard = el("details", { class: "keyboard-alt" });
  keyboard.appendChild(el("summary", { text: "Keyboard alternative controls" }));
  const kbBody = el("div", { class: "keyboard-body" });
  const network = data.network;
  const generatorBusList = [];
  const pmax = {};
  for (const gen of network.case.generators) {
    if (gen.status !== 1) continue;
    pmax[gen.bus] = (pmax[gen.bus] || 0) + Number(gen.pmax);
  }
  for (const [bus, value] of Object.entries(pmax)) {
    if (value > 0) generatorBusList.push({ bus: Number(bus), pmax: value });
  }
  generatorBusList.sort((a, b) => a.bus - b.bus);
  const loadBusList = network.case.buses
    .filter((bus) => Number(bus.pd) > 0)
    .map((bus) => ({ bus: bus.id, pd: Number(bus.pd) }))
    .sort((a, b) => a.bus - b.bus);
  const genOptions = generatorBusList.map((g) => ({
    value: g.bus,
    label: `Bus ${g.bus} (max ${formatInt(g.pmax)} MW)`,
  }));
  const loadOptions = loadBusList.map((b) => ({
    value: b.bus,
    label: `Bus ${b.bus} (${formatInt(b.pd)} MW peak)`,
  }));
  const makeSelect = (id, options, value) => {
    const select = el("select", { id });
    for (const option of options) {
      select.appendChild(el("option", { value: String(option.value), text: option.label }));
    }
    select.value = String(value);
    return select;
  };
  const tRow = el("div", { class: "control-row" });
  ui.transferFrom = makeSelect("transfer-from", genOptions, 1);
  ui.transferTo = makeSelect("transfer-to", genOptions, 13);
  ui.transferMw = makeSelect("transfer-mw", [{ value: 10, label: "10 MW" }], 10);
  ui.transferBtn = el("button", {
    class: "btn btn-secondary btn-small",
    type: "button",
    text: "Redistribute 10 MW",
    onclick: () => applyNetworkTransfer(),
  });
  tRow.append(
    el("label", { for: "transfer-from", text: "From" }),
    ui.transferFrom,
    el("label", { for: "transfer-to", text: "To" }),
    ui.transferTo,
    ui.transferMw,
    ui.transferBtn,
  );
  kbBody.appendChild(tRow);
  const sRow = el("div", { class: "control-row" });
  ui.shedBus = makeSelect("shed-bus", loadOptions, 6);
  ui.shedGen = makeSelect("shed-gen", genOptions, 1);
  ui.shedMw = makeSelect("shed-mw", [{ value: 10, label: "10 MW" }], 10);
  ui.shedBtn = el("button", {
    class: "btn btn-secondary btn-small",
    type: "button",
    text: "Shed 10 MW",
    onclick: () => applyNetworkShed(),
  });
  sRow.append(
    el("label", { for: "shed-bus", text: "Load bus" }),
    ui.shedBus,
    el("label", { for: "shed-gen", text: "Reduce gen" }),
    ui.shedGen,
    ui.shedMw,
    ui.shedBtn,
  );
  kbBody.appendChild(sRow);
  keyboard.appendChild(kbBody);
  controls.appendChild(keyboard);

  ui.message = el("p", { class: "form-message", role: "status" });
  controls.appendChild(ui.message);
  const startRow = el("div", { class: "control-row dock-start-row" });
  ui.startBtn = startButton();
  startRow.appendChild(ui.startBtn);
  dock.appendChild(startRow);
  controls.appendChild(dock);
  dom.controlsSlot.appendChild(controls);
  appendBriefingDetails("Network rules and live timers", [
    el("ul", { class: "small-list" }, [
      el("li", { text: "DC power flow: P_ij = (100/x_ij)(θ_i − θ_j); each island has its own reference angle." }),
      el("li", { text: "Overload timers use the three ratings (rate A, rate B, rate C): 900 s above the continuous limit, 60 s above the long-time emergency limit, 1 s above the short-time emergency limit." }),
      el("li", { text: "Line 6-10 is out initially; line 1-2 starts overloaded. The second failure comes from the scenario number between 10 and 16 s." }),
      el("li", { text: "Goal: no extra line trips and at most 5% of load shed." }),
    ]),
    ui.timers,
  ]);
}
function toggleMapLabels() {
  showAllLineLabels = !showAllLineLabels;
  if (ui.labelsBtn) {
    ui.labelsBtn.setAttribute("aria-pressed", String(showAllLineLabels));
    ui.labelsBtn.textContent = showAllLineLabels ? "Show key line labels" : "Show all line labels";
  }
  setLive(showAllLineLabels ? "Showing all line labels." : "Showing key line labels.");
  forceRender = true;
  renderLive(true);
}
function selectNetworkBus(busId) {
  selectedBus = Number(busId);
  setLive(`Bus ${selectedBus} selected.`);
  forceRender = true;
  renderLive(true);
}
function adjustSelectedBus(direction) {
  if (!session || completed) return;
  if (selectedBus === null) {
    ui.message.textContent = "Tap a bus on the map first.";
    return;
  }
  const view = session.getView();
  const bus = selectedBus;
  const balanceBus = Number(view.balance_bus);
  const hasGen = (view.pmax[bus] ?? 0) > 0;
  const hasLoad = (view.load[bus] ?? 0) > 0.01;
  try {
    if (hasGen) {
      const other = bus === balanceBus ? (balanceBus === 13 ? 1 : 13) : balanceBus;
      if (direction > 0) {
        session.applyAction({ type: "transfer", from_bus: other, to_bus: bus, mw: 10 });
        ui.message.textContent = `Raised bus ${bus} target by 10 MW; bus ${other} balances.`;
      } else {
        session.applyAction({ type: "transfer", from_bus: bus, to_bus: other, mw: 10 });
        ui.message.textContent = `Lowered bus ${bus} target by 10 MW; bus ${other} balances.`;
      }
    } else if (hasLoad && direction < 0) {
      session.applyAction({ type: "shed", bus, reduce_gen_bus: balanceBus, mw: 10 });
      ui.message.textContent = `Shed 10 MW of load at bus ${bus}; generation at bus ${balanceBus} ramps down.`;
    } else {
      ui.message.textContent = `Bus ${bus} has no generator to raise; use − on a load bus to shed 10 MW.`;
      ui.message.classList.remove("ok");
      return;
    }
    ui.message.classList.add("ok");
    setLive(ui.message.textContent);
  } catch (error) {
    ui.message.textContent = error.message;
    ui.message.classList.remove("ok");
    setLive(`Error: ${error.message}`);
  }
  forceRender = true;
  renderLive(true);
}
function applyNetworkTransfer() {
  if (!session || completed) return;
  try {
    const action = {
      type: "transfer",
      from_bus: Number(ui.transferFrom.value),
      to_bus: Number(ui.transferTo.value),
      mw: Number(ui.transferMw.value),
    };
    session.applyAction(action);
    ui.message.textContent = `Queued ${action.mw} MW from bus ${action.from_bus} to bus ${action.to_bus}.`;
    ui.message.classList.add("ok");
    setLive(ui.message.textContent);
  } catch (error) {
    ui.message.textContent = error.message;
    ui.message.classList.remove("ok");
    setLive(`Error: ${error.message}`);
  }
  forceRender = true;
  renderLive(true);
}
function applyNetworkShed() {
  if (!session || completed) return;
  try {
    const action = {
      type: "shed",
      bus: Number(ui.shedBus.value),
      reduce_gen_bus: Number(ui.shedGen.value),
      mw: Number(ui.shedMw.value),
    };
    session.applyAction(action);
    ui.message.textContent = `Queued ${action.mw} MW load shed at bus ${action.bus}.`;
    ui.message.classList.add("ok");
    setLive(ui.message.textContent);
  } catch (error) {
    ui.message.textContent = error.message;
    ui.message.classList.remove("ok");
    setLive(`Error: ${error.message}`);
  }
  forceRender = true;
  renderLive(true);
}
function renderNetwork() {
  const view = session.getView();
  const totalBranches = data.network.case.branches.filter((b) => b.status === 1).length;
  const shedFraction = view.load_shed_mw / (data.network.level4 ? 2850 : 2850);
  setReadout(
    ui.overloads,
    view.overloads.length === 0 ? "None" : `${view.overloads.length} overloaded`,
    view.overloads.length === 0 ? "good" : "bad",
  );
  setReadout(
    ui.shed,
    `${formatNum(view.load_shed_mw, 0)} MW (${formatNum(shedFraction * 100, 1)}%)`,
    shedFraction <= 0.05 ? "good" : "bad",
  );
  setReadout(ui.tripped, view.trippedExtra.length === 0 ? "None" : String(view.trippedExtra.length), view.trippedExtra.length === 0 ? "good" : "bad");
  setReadout(ui.outages, `${view.outaged.length} of ${totalBranches}`, view.outaged.length > 1 ? "warn" : "");
  setReadout(ui.ramp, `${formatNum(view.pending_ramp_mw, 0)} MW`);
  renderNetworkMap(ui.map, view, {
    selectedBus,
    showAllLabels: showAllLineLabels,
    compact: isCompact(),
    onSelectBus: (busId) => selectNetworkBus(busId),
    ariaLabel: `RTS-24 network map. Selected bus ${selectedBus === null ? "none" : selectedBus}. ${view.overloads.length} overloaded line(s). ${formatNum(view.load_shed_mw, 0)} megawatts of load shed.`,
  });

  if (selectedBus !== null) {
    const hasGen = (view.pmax[selectedBus] ?? 0) > 0;
    const gen = view.gen[selectedBus] ?? 0;
    const target = view.gen_target[selectedBus] ?? gen;
    const load = view.load[selectedBus] ?? 0;
    ui.busInfo.textContent = `Bus ${selectedBus}: generation ${formatNum(gen, 0)} MW (target ${formatNum(target, 0)} MW${hasGen ? `, capacity ${formatNum(view.pmax[selectedBus], 0)} MW` : ""}), load ${formatNum(load, 0)} MW.`;
  } else {
    ui.busInfo.textContent = "No bus selected.";
  }
  clear(ui.timers);
  if (view.overloads.length > 0) {
    const heading = el("h3", { text: "Overload timers" });
    ui.timers.appendChild(heading);
    const table = el("table");
    table.appendChild(
      el("thead", {}, [
        el("tr", {}, [
          el("th", { text: "Line (buses)" }),
          el("th", { class: "num", text: "Flow MW" }),
          el("th", { class: "num", text: "Limit MW" }),
          el("th", { text: "Tier" }),
          el("th", { class: "num", text: "Left s" }),
        ]),
      ]),
    );
    const tbody = el("tbody");
    for (const overload of view.overloads) {
      tbody.appendChild(
        el("tr", {}, [
          el("td", { text: displayLineForPos(overload.pos) }),
          el("td", { class: "num", text: formatNum(overload.abs_flow_mw, 1) }),
          el("td", { class: "num", text: formatNum(overload.rate_a, 0) }),
          el("td", { text: overload.tier_label }),
          el("td", { class: "num", text: formatNum(overload.remaining_s, 0) }),
        ]),
      );
    }
    table.appendChild(tbody);
    const wrap = el("div", { class: "table-wrap" });
    wrap.appendChild(table);
    ui.timers.appendChild(wrap);
  } else {
    const lastFailure = view.events.filter((e) => e.kind === "line_failure").slice(-1)[0];
    const notes = [];
    if (lastFailure) notes.push(`Second failure: ${displayLineForPos(lastFailure.branch_pos)} at ${formatNum(lastFailure.time_s, 0)} s.`);
    notes.push("No line is overloaded. Timers are clear.");
    ui.timers.appendChild(el("p", { class: "status-note", text: notes.join(" ") }));
  }
}

// ---------------------------------------------------------------------------
// Level 5: Storm week
// ---------------------------------------------------------------------------
function renderStormTimeline(container, view) {
  clear(container);
  const compact = isCompact();
  const W = compact ? 340 : 760;
  const H = compact ? 176 : 190;
  const left = compact ? 28 : 34;
  const right = 14;
  const top = 26;
  const bottom = compact ? 46 : 48;
  const xOf = (h) => left + (h / view.duration) * (W - left - right);
  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "chart-svg",
    role: "img",
    "aria-label": `Storm week timeline at ${formatNum(view.time, 1)} hours of 168. ${view.failures.length} failures so far.`,
  });
  const tickStep = compact ? 48 : 24;
  for (let h = 0; h <= view.duration; h += tickStep) {
    if (compact && h > 144) break;
    const x = xOf(h);
    svg.appendChild(svgEl("line", { x1: x, x2: x, y1: top, y2: H - bottom, class: "chart-grid" }));
    svg.appendChild(
      svgEl("text", {
        x,
        y: H - bottom + 16,
        "text-anchor": h === 0 ? "start" : "middle",
        class: "chart-tick",
        text: `${h} h`,
      }),
    );
  }
  svg.appendChild(
    svgEl("line", {
      x1: left,
      x2: W - right,
      y1: H - bottom,
      y2: H - bottom,
      class: "chart-axis",
    }),
  );
  const baseY = top + 28;
  const rowHeight = 16;
  const minLabelSeparation = compact ? 62 : 74;
  const laneLastX = [];
  const markerRows = [];
  const sortedFailures = view.failures.slice().sort((a, b) => a.time_h - b.time_h);
  for (const failure of sortedFailures) {
    const x = xOf(failure.time_h);
    let lane = 0;
    while (
      lane < laneLastX.length &&
      x - laneLastX[lane] < minLabelSeparation
    ) {
      lane += 1;
    }
    laneLastX[lane] = x;
    markerRows.push({ failure, lane, x });
  }
  svg.appendChild(
    svgEl("text", {
      x: left,
      y: 14,
      class: "chart-axis-label",
      text: "Revealed line failures and repair queue",
    }),
  );
  svg.appendChild(
    svgEl("text", {
      x: W - right,
      y: 14,
      "text-anchor": "end",
      class: "chart-tick",
      text: `${formatNum(view.time, 1)} h`,
    }),
  );
  for (const { failure, lane, x } of markerRows) {
    const y = baseY + (lane % 3) * rowHeight;
    const branch = data?.network?.case?.branches?.[Number(failure.branch_pos)];
    const label = branch ? lineName(branch) : `line ${failure.branch_pos}`;
    const labelX = Math.min(W - 30, Math.max(32, x));
    svg.appendChild(
      svgEl("line", {
        x1: x,
        x2: x,
        y1: top + 4,
        y2: H - bottom,
        class: "chart-threshold",
      }),
    );
    svg.appendChild(
      svgEl("circle", {
        cx: x,
        cy: y,
        r: 4.5,
        class: "chart-marker chart-marker-recorded",
      }),
    );
    svg.appendChild(
      svgEl("text", {
        x: labelX,
        y: y - 9,
        "text-anchor": "middle",
        class: "chart-tick",
        text: label,
      }),
    );
  }
  const xNow = xOf(view.time);
  svg.appendChild(
    svgEl("line", {
      x1: xNow,
      x2: xNow,
      y1: top - 4,
      y2: H - bottom,
      class: "chart-cursor",
    }),
  );
  svg.appendChild(
    svgEl("text", {
      x: left,
      y: H - 7,
      class: "chart-axis-label",
      text: "Filled circle = failure so far",
    }),
  );
  container.appendChild(svg);
}

function svgEl(tag, attrs = {}, children = []) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "text") node.textContent = String(value);
    else node.setAttribute(key, String(value));
  }
  const list = Array.isArray(children) ? children : [children];
  for (const child of list) {
    if (child === null || child === undefined || child === false) continue;
    if (typeof child === "string" || typeof child === "number") node.appendChild(document.createTextNode(String(child)));
    else node.appendChild(child);
  }
  return node;
}

function buildStorm() {
  ui.day = makeReadout("Day");
  ui.policy = makeReadout("Policy");
  ui.eens = makeReadout("Unserved energy");
  ui.genCost = makeReadout("Generation cost");
  ui.objective = makeReadout("Total cost");
  ui.shedNow = makeReadout("Load shed now");
  ui.stormMap = el("div", { class: "map-wrap" });
  dom.stageVisual.appendChild(ui.stormMap);
  dom.stageVisual.appendChild(
    el("div", { class: "legend", "aria-label": "Storm map legend" }, [
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-failed" }),
        "Failed line",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-repairing" }),
        "Line under repair",
      ]),
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch swatch-loaded" }),
        "Line loaded above 70% (amber, % label shown)",
      ]),
    ]),
  );
  ui.timeline = el("div", { class: "timeline-wrap" });
  dom.stageVisual.appendChild(ui.timeline);
  ui.stormInfo = el("p", { class: "status-note" });
  dom.stageVisual.appendChild(ui.stormInfo);

  const controls = el("div", { class: "control-block" });
  controls.appendChild(el("h3", { text: "Daily dispatch and repairs" }));
  controls.appendChild(hintList("storm"));
  ui.autoPauseInput = el("input", {
    id: "auto-pause-failure",
    type: "checkbox",
    checked: true,
    onchange: (event) => {
      autoPauseOnFailure = Boolean(event.target.checked);
      setLive(autoPauseOnFailure ? "Automatic pause on a line failure is on." : "Automatic pause on a line failure is off.");
    },
  });
  ui.autoPauseLabel = el("label", { class: "check-row", for: "auto-pause-failure" }, [
    ui.autoPauseInput,
    "Pause when a line fails",
  ]);
  const policyWrap = el("div", { class: "policy-toggle", role: "group", "aria-label": "Dispatch policy" });
  ui.cheapBtn = el("button", {
    class: "policy-btn",
    type: "button",
    "aria-pressed": "true",
    onclick: () => applyStormPolicy("cheap"),
  }, [
    el("strong", { text: "Cheapest day" }),
    el("span", { text: "Lower generation cost; a new failure can overload lines past their emergency limit" }),
  ]);
  ui.secureBtn = el("button", {
    class: "policy-btn",
    type: "button",
    "aria-pressed": "false",
    onclick: () => applyStormPolicy("secure"),
  }, [
    el("strong", { text: "Safe after one failure" }),
    el("span", { text: "Costs more generation; protects one new single line failure" }),
  ]);
  policyWrap.append(ui.cheapBtn, ui.secureBtn);
  const dock = el("div", { class: "control-dock storm-dock" });
  ui.pauseNotice = el("div", { class: "pause-notice", role: "status", hidden: true });
  ui.pauseNoticeText = el("p", { class: "pause-notice-text" });
  ui.continueBtn = el("button", {
    class: "btn btn-small",
    type: "button",
    text: "Continue",
    onclick: () => continueStormAfterFailure(),
  });
  ui.pauseNotice.append(ui.pauseNoticeText, ui.continueBtn);
  ui.policyWrap = policyWrap;
  dock.appendChild(ui.pauseNotice);
  dock.appendChild(policyWrap);
  dock.appendChild(ui.autoPauseLabel);
  const startRow = el("div", { class: "control-row dock-start-row" });
  ui.startBtn = startButton();
  startRow.appendChild(ui.startBtn);
  dock.appendChild(startRow);
  controls.appendChild(dock);
  ui.hireBtn = el("button", {
    class: "btn btn-secondary",
    type: "button",
    text: `Hire second crew (${formatCurrency(session.getView().second_crew_cost_usd)})`,
    onclick: () => applyStormHire(),
  });
  controls.appendChild(ui.hireBtn);
  ui.crewsInfo = el("p", { class: "status-note" });
  controls.appendChild(ui.crewsInfo);
  controls.appendChild(el("h4", { text: "Repair queue" }));
  ui.queueSlot = el("div");
  controls.appendChild(ui.queueSlot);
  ui.message = el("p", { class: "form-message", role: "status" });
  controls.appendChild(ui.message);
  dom.controlsSlot.appendChild(controls);
  appendBriefingDetails("Storm week rules and references", [
    el("ul", { class: "small-list" }, [
      el("li", { text: "Three line failures come from six candidate branches; failure times stay near 41, 60 and 62 h (±0.25 h), while which lines fail and their repair durations depend on the storm number." }),
      el("li", { text: "Each failure runs the same cascade model as level 4. Load lost in a cascade stays lost for 1 h while overload-tripped lines return; then the exported O1 or O2 dispatch for the remaining outages applies." }),
      el("li", { text: "These dispatches are the real Python OperatorModel O1 (cheapest within continuous limits) and O2 (preventive one-failure-safe) results for every subset of the six lines at five load levels; repairs take 1 h travel plus the repair duration. A second crew costs $200,000." }),
      el("li", { text: "Comparison operators: always cheapest and always one-failure-safe, both first come first served with no second crew, on the same storm. Win by beating both total costs." }),
    ]),
  ]);
  ui.queueSignature = "";
}
function applyStormPolicy(value) {
  if (!session || completed) return;
  if (session.policy === value) return;
  try {
    session.applyAction({ type: "policy", value });
    ui.message.textContent = `Policy set to ${value === "secure" ? "safe after one failure" : "cheapest day"}.`;
    ui.message.classList.add("ok");
    setLive(ui.message.textContent);
  } catch (error) {
    ui.message.textContent = error.message;
    ui.message.classList.remove("ok");
    setLive(`Error: ${error.message}`);
  }
  forceRender = true;
  renderLive(true);
}
function continueStormAfterFailure() {
  if (!session || completed) return;
  paused = false;
  if (ui.pauseNotice) ui.pauseNotice.hidden = true;
  updateGlobalControls();
  forceRender = true;
  setLive("Simulation resumed.");
}
function showStormFailureNotice(failure, cascade) {
  if (!ui.pauseNotice) return;
  const sentence = stormFailureSentence(failure, cascade, displayLineForPos(failure.branch_pos));
  ui.pauseNoticeText.textContent = sentence;
  ui.pauseNotice.hidden = false;
  setLive(sentence);
}
function applyStormHire() {
  if (!session || completed) return;
  try {
    session.applyAction({ type: "hire_crew" });
    ui.message.textContent = "Second crew hired. It will take the next waiting job.";
    ui.message.classList.add("ok");
    setLive(ui.message.textContent);
  } catch (error) {
    ui.message.textContent = error.message;
    ui.message.classList.remove("ok");
  }
  forceRender = true;
  renderLive(true);
}
function applyStormPriority(order) {
  if (!session || completed) return;
  session.applyAction({ type: "priority", order });
  ui.message.textContent =
    order.length === 0 ? "Custom order cleared; waiting jobs use first come, first served." : "Repair order updated.";
  ui.message.classList.add("ok");
  setLive(ui.message.textContent);
  forceRender = true;
  renderLive(true);
}
function renderStormQueue(view) {
  const signature = view.queue
    .map((job) => `${job.id}:${job.state}:${job.branch_pos}:${job.crew_id ?? ""}:${job.finish_h ?? ""}`)
    .join("|") + `|${view.crews.length}`;
  if (signature === ui.queueSignature) return;
  ui.queueSignature = signature;
  clear(ui.queueSlot);
  if (view.queue.length === 0) {
    ui.queueSlot.appendChild(el("p", { class: "status-note", text: "No line is waiting for repair." }));
    return;
  }
  const waiting = view.queue.filter((job) => job.state === "waiting");
  const list = el("ul", { class: "queue-list" });
  for (const job of view.queue) {
    const main = el("div", { class: "queue-main" }, [
      el("strong", { text: `Repair ${displayLineForPos(job.branch_pos)}` }),
      el("span", {
        class: "status-note",
        text:
          job.state === "assigned"
            ? ` — crew ${job.crew_id}, finishes ${formatNum(job.finish_h, 2)} h`
            : ` — waiting since ${formatNum(job.arrival_h, 2)} h (repair ${formatNum(job.repair_h, 1)} h + 1 h travel)`,
      }),
    ]);
    const item = el("li", { class: `queue-item ${job.state === "assigned" ? "active" : ""}` }, [main]);
    if (job.state === "waiting") {
      const index = waiting.findIndex((w) => w.id === job.id);
      const actions = el("div", { class: "queue-actions" });
      actions.append(
        el("button", {
          class: "btn btn-secondary btn-small",
          type: "button",
          text: "↑",
          disabled: index === 0 || completed,
          "aria-label": `Move ${displayLineForPos(job.branch_pos)} earlier in the repair order`,
          onclick: () => moveStormJob(waiting, index, -1),
        }),
        el("button", {
          class: "btn btn-secondary btn-small",
          type: "button",
          text: "↓",
          disabled: index === waiting.length - 1 || completed,
          "aria-label": `Move ${displayLineForPos(job.branch_pos)} later in the repair order`,
          onclick: () => moveStormJob(waiting, index, 1),
        }),
      );
      item.appendChild(actions);
    }
    list.appendChild(item);
  }
  ui.queueSlot.appendChild(list);
}
function moveStormJob(waiting, index, delta) {
  const order = waiting.map((job) => job.branch_pos);
  const swap = index + delta;
  if (swap < 0 || swap >= order.length) return;
  [order[index], order[swap]] = [order[swap], order[index]];
  applyStormPriority(order);
}
function renderStorm() {
  const view = session.getView();
  setReadout(ui.day, `${view.day} / ${view.day_count}`);
  setReadout(ui.policy, view.policy === "secure" ? "Safe after one failure" : "Cheapest", view.policy === "secure" ? "warn" : "");
  setReadout(ui.eens, `${formatNum(view.eens_mwh, 0)} MWh`, view.eens_mwh === 0 ? "good" : "warn");
  setReadout(ui.genCost, `$${(view.generation_cost_usd / 1e6).toFixed(2)}M`);
  setReadout(ui.objective, `$${(view.objective_cost_usd / 1e6).toFixed(2)}M`);
  setReadout(ui.shedNow, `${formatNum(view.current_load_shed_mw, 0)} MW`, view.current_load_shed_mw > 0.5 ? "bad" : "good");
  renderNetworkMap(ui.stormMap, view, {
    selectedBus: null,
    showAllLabels: false,
    compact: isCompact(),
    ariaLabel: `RTS-24 storm map. ${view.outages.length} line(s) out, ${view.repairing_positions.length} under repair, ${view.waiting_positions.length} waiting for a crew.`,
  });
  renderStormTimeline(ui.timeline, view);
  const crewText = view.crews
    .map((crew) => {
      if (crew.busyJobId === null) return `Crew ${crew.id}: available`;
      const job = view.queue.find((item) => item.id === crew.busyJobId);
      return `Crew ${crew.id}: ${job ? `${displayLineForPos(job.branch_pos)} until ${formatNum(job.finish_h, 1)} h` : "busy"}`;
    })
    .join(" · ");
  ui.stormInfo.textContent = `${crewText}. Waiting jobs: ${view.queue.filter((j) => j.state === "waiting").length}. Load ${formatNum(view.load_factor * 100, 0)}% of peak (dispatch level ${formatNum(view.load_level_factor * 100, 0)}%). Total cost = generation + hire + 10,000 USD/MWh × unserved energy.`;
  ui.crewsInfo.textContent = `Crews: ${view.crews.length}. Hire cost ${formatCurrency(view.second_crew_cost_usd)}${view.second_crew_hired ? " (paid)" : ""}.`;
  ui.cheapBtn.setAttribute("aria-pressed", String(view.policy === "cheap"));
  ui.secureBtn.setAttribute("aria-pressed", String(view.policy === "secure"));
  ui.hireBtn.disabled = completed || view.second_crew_hired;
  ui.hireBtn.textContent = view.second_crew_hired
    ? "Second crew hired"
    : `Hire second crew (${formatCurrency(view.second_crew_cost_usd)})`;
  renderStormQueue(view);
}

// ---------------------------------------------------------------------------
// Level 6: Sandbox
// ---------------------------------------------------------------------------
function buildSandbox() {
  ui.freq = makeReadout("Frequency at cursor");
  ui.minFreq = makeReadout("Minimum frequency");
  ui.lfdd = makeReadout("Automatic demand cut");
  ui.time = makeReadout("Time");
  ui.gauge = el("div", { class: "gauge-wrap" });
  ui.chart = el("div");
  dom.stageVisual.appendChild(ui.gauge);
  dom.stageVisual.appendChild(ui.chart);
  dom.stageVisual.appendChild(
    el("div", { class: "legend" }, [
      el("span", { class: "legend-item" }, [
        el("span", { class: "swatch" }),
        "Simulated frequency (whole 120 s response)",
      ]),
      el("span", { class: "legend-item", text: "Dashed line: 48.8 Hz demand cut" }),
    ]),
  );
  ui.sliders = {};
  const controls = el("div", { class: "control-block" });
  controls.appendChild(el("h3", { text: "Experiment freely" }));
  controls.appendChild(
    el("p", {
      class: "small",
      text: "Change any parameter. Nothing is scored; the curve updates over the whole 120 s response.",
    }),
  );
  const presetRow = el("div", { class: "control-row" });
  for (const [label, config] of [
    ["No reserves (1,000 MW loss)", { inertia_gva_s: 210, demand_mw: 29000, loss_mw: 1000, dynamic_mw: 0, enhanced_mw: 0, static_mw: 0, lfdd_mw: 0 }],
    ["Low inertia + reserves", { inertia_gva_s: 80, demand_mw: 29000, loss_mw: 1000, dynamic_mw: 400, enhanced_mw: 150, static_mw: 200, lfdd_mw: 0 }],
    ["9 August-like stress", { inertia_gva_s: 210, demand_mw: 29000, loss_mw: 1560, dynamic_mw: 497, enhanced_mw: 165, static_mw: 430, lfdd_mw: 350 }],
  ]) {
    presetRow.appendChild(
      el("button", {
        class: "btn btn-secondary btn-small",
        type: "button",
        text: label,
        onclick: () => applySandboxPreset(config),
      }),
    );
  }
  controls.appendChild(presetRow);
  const grid = el("div", { class: "slider-grid" });
  const definitions = [
    ["inertia_gva_s", "Inertia (GVA·s)", (v) => `${formatNum(v, 0)} GVA·s`],
    ["demand_mw", "Demand (MW)", (v) => `${formatInt(v)} MW`],
    ["loss_mw", "Lost generation (MW)", (v) => `${formatInt(v)} MW`],
    ["dynamic_mw", "Dynamic reserve (MW)", (v) => `${formatInt(v)} MW`],
    ["enhanced_mw", "Fast enhanced reserve (MW)", (v) => `${formatInt(v)} MW`],
    ["static_mw", "Static reserve (MW)", (v) => `${formatInt(v)} MW`],
    ["lfdd_mw", "Automatic demand cut (MW at 48.8 Hz)", (v) => `${formatInt(v)} MW`],
  ];
  const limitsAll = session.getView().limits;
  for (const [key, label, formatter] of definitions) {
    const limits = limitsAll[key];
    const input = el("input", {
      id: `sandbox-${key}`,
      type: "range",
      min: limits.min,
      max: limits.max,
      step: limits.step,
      value: session.config[key],
      oninput: () => updateSandboxFromSliders(),
    });
    const valueSpan = el("span", { class: "slider-value" });
    const row = el("div", { class: "slider-row" }, [
      el("label", { for: `sandbox-${key}` }, [el("span", { text: label }), valueSpan]),
      input,
    ]);
    ui.sliders[key] = { input, valueSpan, formatter };
    grid.appendChild(row);
  }
  controls.appendChild(grid);
  const row = el("div", { class: "control-row" });
  ui.startBtn = el("button", {
    class: "btn",
    type: "button",
    text: "Replay cursor",
    onclick: () => {
      session.restart();
      started = true;
      paused = false;
      accumulator = 0;
      updateGlobalControls();
      forceRender = true;
    },
  });
  row.appendChild(ui.startBtn);
  row.appendChild(
    el("button", {
      class: "btn btn-secondary",
      type: "button",
      text: "Reset defaults",
      onclick: () => applySandboxPreset(null),
    }),
  );
  controls.appendChild(row);
  dom.controlsSlot.appendChild(controls);
  appendBriefingDetails("Things to try", [
    el("ul", { class: "small-list" }, [
      el("li", { text: "Set reserves to zero and run the 1,000 MW loss; demand damping alone balances the loss." }),
      el("li", { text: "Lower inertia to 60 GVA·s: the first seconds fall faster; steady state does not change." }),
      el("li", { text: "Add fast response or a static block and compare when the curve bends." }),
      el("li", { text: "Turn on the automatic demand cut at 48.8 Hz and see the latched demand block lift frequency after it triggers." }),
    ]),
  ]);
  syncSandboxSliders();
}
function syncSandboxSliders() {
  const view = session.getView();
  for (const [key, entry] of Object.entries(ui.sliders)) {
    entry.input.value = String(view.config[key]);
    entry.valueSpan.textContent = entry.formatter(Number(view.config[key]));
  }
}
function updateSandboxFromSliders() {
  if (!session) return;
  const config = {};
  for (const [key, entry] of Object.entries(ui.sliders)) config[key] = Number(entry.input.value);
  session.applyAction({ type: "config", ...config });
  session.time = 0;
  accumulator = 0;
  syncSandboxSliders();
  forceRender = true;
}
function applySandboxPreset(config) {
  if (!session) return;
  if (config === null) session.resetConfig();
  else {
    session.applyAction({ type: "config", ...config });
    session.time = 0;
  }
  accumulator = 0;
  started = true;
  syncSandboxSliders();
  forceRender = true;
  setLive("Sandbox parameters updated.");
}
function renderSandbox() {
  const view = session.getView();
  const minIndex = view.trace.frequency_hz.reduce((best, value, idx, arr) => (value < arr[best] ? idx : best), 0);
  const minTime = view.trace.times[minIndex];
  setReadout(ui.freq, `${formatNum(view.frequency, 3)} Hz`);
  setReadout(ui.minFreq, `${formatNum(view.minimum_hz, 3)} Hz at ${formatNum(view.minimum_time_s, 1)} s`, view.minimum_hz >= 48.8 ? "good" : "bad");
  setReadout(ui.lfdd, view.trace.lfdd_trigger_time_s === null ? "Not triggered" : `Triggered at ${formatNum(view.trace.lfdd_trigger_time_s, 1)} s`, view.trace.lfdd_trigger_time_s === null ? "good" : "warn");
  setReadout(ui.time, `${formatNum(view.time, 1)} s`);
  renderFrequencyGauge(ui.gauge, {
    value: view.frequency,
    min: 48.4,
    max: 50.2,
    threshold: 48.8,
    label: "Frequency",
    compact: isCompact(),
  });
  renderFrequencyChart(ui.chart, {
    duration: view.duration,
    series: [{ times: view.trace.times, values: view.trace.frequency_hz, kind: "model", maxTime: view.duration }],
    threshold: 48.8,
    thresholdLabel: "48.8 Hz demand cut",
    currentTime: Math.min(view.duration, view.time),
    compact: isCompact(),
    markers: [{ time: minTime, value: view.minimum_hz, kind: "model", label: `Min ${formatNum(view.minimum_hz, 3)} Hz`, dx: 8, dy: 16 }],
    ariaLabel: `Sandbox frequency curve. Minimum ${formatNum(view.minimum_hz, 3)} hertz at ${formatNum(view.minimum_time_s, 1)} seconds.`,
  });
  syncSandboxSliders();
}

// ---------------------------------------------------------------------------
// Result screens
// ---------------------------------------------------------------------------
function aug9AccountExplanation() {
  return [
    "The published report timeline lists the Hornsea, Little Barford and embedded-generation losses from measured event times, and its loss total is lower than the operator's later figures.",
    "The operator's later figures add a 430 MW fast frequency-change loss, a 100 MW output drift and a 200 MW protection effect at 49.0 Hz that were inferred from the same frequency trace, so this explains the recorded curve rather than predicting it independently.",
  ];
}
function renderResultChart(container, view) {
  const levelId = view.levelId;
  const compact = isCompact();
  if (levelId === "balance") {
    renderFrequencyChart(container, {
      duration: view.duration,
      series: [{ times: view.trace.times, values: view.trace.frequency_hz, kind: "model" }],
      band: { low: 49.8, high: 50.2, label: "Safe 49.8–50.2 Hz" },
      yBounds: [49.1, 50.3],
      compact,
      ariaLabel: "Final frequency chart for the 120 s shift.",
    });
  } else if (levelId === "bigloss") {
    renderFrequencyChart(container, {
      duration: view.duration,
      series: [{ times: view.trace.times, values: view.trace.frequency_hz, kind: "model" }],
      threshold: 49.2,
      thresholdLabel: "49.2 Hz limit",
      compact,
      ariaLabel: "Final frequency chart after the 1,000 megawatt loss.",
    });
  } else if (levelId === "aug9") {
    renderFrequencyChart(container, {
      duration: view.duration,
      series: [
        { times: view.observed.times, values: view.observed.frequency_hz, kind: "recorded" },
        { times: view.trace.times, values: view.trace.frequency_hz, kind: "model" },
      ],
      threshold: 48.8,
      thresholdLabel: "48.8 Hz demand cut",
      yBounds: [48.55, 50.08],
      compact,
      ariaLabel: "Final 180 second chart comparing recorded and simulated frequency.",
    });
  } else if (levelId === "network") {
    renderSparkbars(container, {
      values: [view.result.load_shed_fraction * 100, 5, view.result.tripped_branches.length],
      labels: ["Shed %", "Limit %", "Extra trips"],
      compact,
      formatValue: (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1)),
      ariaLabel: "Result chart: load shed percentage against 5% limit, and extra line trips.",
    });
  } else if (levelId === "storm") {
    const r = view.result;
    const values = [r.objective_cost_usd / 1e6];
    const labels = ["You"];
    if (r.baselines) {
      values.push(r.baselines.cheap.objective_cost_usd / 1e6, r.baselines.secure.objective_cost_usd / 1e6);
      labels.push("Cheapest ref", "Safe ref");
    }
    renderSparkbars(container, {
      values,
      labels,
      compact,
      formatValue: (v) => `$${v.toFixed(2)}M`,
      ariaLabel: "Result chart comparing your total cost with the always-cheapest and always-safe comparison operators.",
    });
  } else if (levelId === "apr28") {
    renderVoltageChart(container, {
      duration: view.duration,
      series: [
        { times: view.trace.times_s, values: view.trace.voltages_kv, kind: "model" },
      ],
      trips: view.trips,
      reportedTrips: view.reported_trips,
      compact,
      ariaLabel: `Final voltage chart from 12:32:00 to 12:33:30. ${formatNum(view.result.lost_mw, 0)} megawatts lost, cost ${formatNum(view.result.cost, 0)} of ${formatNum(view.result.budget, 0)} teaching units.`,
    });
  } else {
    renderFrequencyChart(container, {
      duration: view.duration,
      series: [{ times: view.trace.times, values: view.trace.frequency_hz, kind: "model" }],
      threshold: 48.8,
      thresholdLabel: "48.8 Hz demand cut",
      compact,
      ariaLabel: "Sandbox frequency chart.",
    });
  }
}
function renderResult(view) {
  const result = view.result;
  if (!result) return;
  const signature = `${currentLevelId}:${result.won}:${result.score}:${Math.round(result.objective_cost_usd ?? result.load_shed_mw ?? result.lost_mw ?? result.minimum_hz ?? 0)}:${Math.round(result.cost ?? 0)}`;
  if (ui.resultSignature === signature) return;
  ui.resultSignature = signature;
  clear(dom.resultSlot);
  const panel = el("section", {
    class: `result-panel ${result.won ? "win" : "lose"}`,
    "aria-labelledby": "result-heading",
  });
  const heading = el("h3", {
    id: "result-heading",
    tabindex: "-1",
    text: result.won ? "Goal met" : "Goal not met",
  });
  panel.appendChild(heading);
  panel.appendChild(
    el("p", {
      class: "score-line",
      text: `Score ${result.score} / 100 · ${result.won ? "Cleared" : "Not cleared"}`,
    }),
  );
  panel.appendChild(el("p", { class: "result-sentence", text: resultSentence(currentLevelId, result) }));
  if (currentLevelId === "aug9") {
    for (const sentence of aug9AccountExplanation()) {
      panel.appendChild(el("p", { class: "small", text: sentence }));
    }
  }
  if (currentLevelId === "apr28") {
    for (const sentence of apr28Explanation(result)) {
      panel.appendChild(el("p", { class: "small", text: sentence }));
    }
    panel.appendChild(apr28DisclaimerNode());
  }
  const chartWrap = el("div", { class: "result-chart" });
  panel.appendChild(chartWrap);
  panel.appendChild(historyButtons());
  panel.appendChild(
    el("p", { class: "small" }, [
      "Background: ",
      el("a", {
        href: DOCS_URL[currentLevelId],
        target: "_blank",
        rel: "noopener",
        text: `${DOCS_LABEL[currentLevelId]} ↗`,
      }),
    ]),
  );
  dom.resultSlot.appendChild(panel);
  renderResultChart(chartWrap, view);
  dom.stageVisual.hidden = true;
  dom.controlsSlot.hidden = true;
  if (!resultFocused && completed) {
    resultFocused = true;
    heading.focus({ preventScroll: false });
  }
}

// ---------------------------------------------------------------------------
// Controls state, render loop, init
// ---------------------------------------------------------------------------
function setControlEnabled(node, enabled) {
  if (node) node.disabled = !enabled;
}
function renderControlsState() {
  if (!session) return;
  if (currentLevelId === "bigloss" || currentLevelId === "aug9") {
    const locked = started || completed;
    for (const entry of Object.values(ui.sliders || {})) entry.input.disabled = locked;
  }
  if (currentLevelId === "balance") {
    const locked = !started || completed;
    if (ui.lowerBtn) ui.lowerBtn.disabled = locked;
    if (ui.raiseBtn) ui.raiseBtn.disabled = locked;
  }
  if (currentLevelId === "network") {
    const view = session.getView();
    const selected = selectedBus;
    const hasGen = selected !== null && (view.pmax[selected] ?? 0) > 0;
    const hasLoad = selected !== null && (view.load[selected] ?? 0) > 0.01;
    setControlEnabled(ui.minusBtn, !completed && selected !== null && (hasGen || hasLoad));
    setControlEnabled(ui.plusBtn, !completed && selected !== null && hasGen);
    for (const key of ["transferFrom", "transferTo", "transferMw", "transferBtn", "shedBus", "shedGen", "shedMw", "shedBtn"]) {
      setControlEnabled(ui[key], !completed);
    }
  }
  if (currentLevelId === "storm") {
    setControlEnabled(ui.cheapBtn, !completed);
    setControlEnabled(ui.secureBtn, !completed);
    if (ui.hireBtn) ui.hireBtn.disabled = completed || session.secondCrewHired;
    if (ui.queueSlot && !completed && ui.queueSlot.querySelectorAll) {
      // queue buttons are rebuilt when state changes
    }
  }
  if (currentLevelId === "apr28") {
    const locked = started || completed;
    const view = session.getView();
    setControlEnabled(ui.controlInput, !locked);
    setControlEnabled(ui.autoInput, !locked);
    setControlEnabled(ui.protectionInput, !locked);
    setControlEnabled(
      ui.reactorBtn,
      Boolean(started && !completed && view.command_count < view.max_commands),
    );
  }
  if (ui.startBtn && currentLevelId !== "sandbox") {
    const overBudget =
      currentLevelId === "apr28" &&
      !started &&
      session.getView().cost > APR28_BUDGET + 1e-9;
    ui.startBtn.disabled = started || completed || overBudget;
    ui.startBtn.textContent = !started
      ? overBudget
        ? "Over budget"
        : "Start"
      : paused
        ? "Paused"
        : "Running";
  }
  if (currentLevelId === "sandbox") {
    for (const entry of Object.values(ui.sliders || {})) entry.input.disabled = false;
  }
}
function renderLive(force = false) {
  if (!session) return;
  forceRender = false;
  const view = session.getView();
  dom.timeReadout.textContent = formatSimTime(currentLevelId, view.time);
  updateClockLabel(view);
  const fraction = view.duration > 0 ? Math.min(1, view.time / view.duration) : 0;
  dom.progressBar.style.width = `${fraction * 100}%`;
  renderControlsState();
  if (currentLevelId === "balance") renderBalance(view);
  else if (currentLevelId === "bigloss") renderBigLoss(view);
  else if (currentLevelId === "aug9") renderAug9(view);
  else if (currentLevelId === "network") renderNetwork(view);
  else if (currentLevelId === "storm") renderStorm(view);
  else if (currentLevelId === "apr28") renderApr28(view);
  else if (currentLevelId === "sandbox") renderSandbox(view);
  if (view.result) renderResult(view);
}
function buildLevelUI() {
  if (currentLevelId === "balance") buildBalance();
  else if (currentLevelId === "bigloss") buildBigLoss();
  else if (currentLevelId === "aug9") buildAug9();
  else if (currentLevelId === "network") buildNetwork();
  else if (currentLevelId === "storm") buildStorm();
  else if (currentLevelId === "apr28") buildApr28();
  else if (currentLevelId === "sandbox") buildSandbox();
}
function onCompleted(result) {
  completed = true;
  paused = false;
  updateGlobalControls();
  const existing = progress.best[currentLevelId];
  if (!existing || (result.won && !existing.won) || (result.won === existing.won && result.score > existing.score)) {
    progress.best[currentLevelId] = { won: Boolean(result.won), score: Number(result.score) };
    saveProgress();
  }
  renderProgressPanel();
  setLive(`${currentMeta.title}: ${result.won ? "goal met" : "goal not met"}. Score ${result.score} out of 100.`);
  forceRender = true;
  renderLive(true);
  renderControlsState();
}
function loop(timestamp) {
  if (!lastTs) lastTs = timestamp;
  const realDt = Math.min(0.2, Math.max(0, (timestamp - lastTs) / 1000));
  lastTs = timestamp;
  if (session && started && !paused && !completed) {
    const view = session.getView();
    const rate = clockRate(currentLevelId, view, speed);
    accumulator = advanceClock(accumulator, realDt, rate);
    const dtStep = session.fixedDt;
    let steps = 0;
    while (
      accumulator >= dtStep - 1e-9 &&
      steps < 4000 &&
      !completed &&
      !paused &&
      !(currentLevelId === "sandbox" && session.isDone())
    ) {
      const before = session.isDone();
      accumulator -= dtStep;
      session.step();
      steps += 1;
      if (!before && session.isDone()) {
        if (currentLevelId !== "sandbox" && session.result) onCompleted(session.result);
        else if (currentLevelId === "sandbox") {
          paused = true;
          updateGlobalControls();
        }
        break;
      }
      if (currentLevelId === "storm" && session.failureLog) {
        const failureCount = session.failureLog.length;
        if (failureCount > seenStormFailures) {
          seenStormFailures = failureCount;
          if (autoPauseOnFailure) {
            const failure = session.failureLog[failureCount - 1];
            const cascade = session.cascadeLog?.[failureCount - 1] || {};
            paused = true;
            showStormFailureNotice(failure, cascade);
            updateGlobalControls();
            break;
          }
        }
      }
    }
    if (steps > 0) forceRender = true;
  }
  if (session && (forceRender || timestamp - lastRenderTs > 66)) {
    lastRenderTs = timestamp;
    renderLive(forceRender);
  }
  requestAnimationFrame(loop);
}
async function loadData() {
  const files = ["network.json", "gb2019.json", "reference.json"];
  const responses = await Promise.all(files.map((name) => fetch(`./data/${name}`, { cache: "no-cache" })));
  for (const response of responses) {
    if (!response.ok) throw new Error(`Could not load data file (${response.status})`);
  }
  const [network, gb2019, reference] = await Promise.all(responses.map((r) => r.json()));
  return { network, gb2019, reference };
}
async function init() {
  dom.loading = $("loading");
  dom.levelSelect = $("level-select");
  dom.player = $("player");
  dom.levelList = $("level-list");
  dom.progressSummary = $("progress-summary");
  dom.backBtn = $("back-btn");
  dom.levelNumber = $("level-number");
  dom.levelTitle = $("level-title");
  dom.seedLabel = $("seed-label");
  dom.newStormBtn = $("new-storm-btn");
  dom.clockLabel = $("clock-label");
  dom.timeReadout = $("time-readout");
  dom.progressBar = $("progress-bar-inner");
  dom.levelGoal = $("level-goal");
  dom.stageReadout = $("stage-readout");
  dom.stageVisual = $("stage-visual");
  dom.resultSlot = $("result-slot");
  dom.controlsSlot = $("controls-slot");
  dom.ideasSlot = $("ideas-slot");
  dom.docsSlot = $("docs-slot");
  dom.equationsSlot = $("equations-slot");
  dom.briefingSlot = $("briefing-slot");
  dom.liveStatus = $("live-status");
  dom.pauseBtn = $("pause-btn");
  dom.themeBtn = $("theme-btn");
  dom.speedButtons = [...document.querySelectorAll(".seg-btn")];
  dom.loading.hidden = false;
  applyTheme();
  dom.themeBtn.textContent = isCompact() ? theme.charAt(0).toUpperCase() + theme.slice(1) : `Theme: ${theme.charAt(0).toUpperCase()}${theme.slice(1)}`;
  dom.themeBtn.addEventListener("click", cycleTheme);
  dom.pauseBtn.addEventListener("click", togglePause);
  dom.backBtn.addEventListener("click", showSelect);
  dom.newStormBtn.addEventListener("click", startNewStorm);
  for (const btn of dom.speedButtons) btn.addEventListener("click", () => setSpeed(btn.dataset.speed));
  $("reset-progress-btn").addEventListener("click", () => {
    progress = { best: {} };
    saveProgress();
    renderLevelList();
    renderProgressPanel();
    setLive("Saved progress was reset.");
  });
  document.addEventListener("keydown", (event) => {
    const target = event.target;
    const tag = (target && target.tagName) || "";
    const isForm = ["INPUT", "SELECT", "TEXTAREA"].includes(tag);
    if ((event.key === "p" || event.key === "P") && !isForm && !event.metaKey && !event.ctrlKey && !event.altKey) {
      if (session && started && !completed) {
        event.preventDefault();
        togglePause();
      }
    }
    if (
      currentLevelId === "balance" &&
      !isForm &&
      !event.metaKey &&
      !event.ctrlKey &&
      !event.altKey &&
      (event.key === "ArrowUp" || event.key === "ArrowDown")
    ) {
      if (session && !completed) {
        event.preventDefault();
        applyBalanceDelta(event.key === "ArrowUp" ? 100 : -100);
      }
    }
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && session && started && !paused && !completed) {
      paused = true;
      updateGlobalControls();
    }
  });
  window.addEventListener("resize", () => {
    applyTheme();
    forceRender = true;
    renderLive(true);
  });
  try {
    data = await loadData();
  } catch (error) {
    dom.loading.textContent = `Could not load the bundled data files. Serve this folder from a static web server. (${error.message})`;
    return;
  }
  dom.loading.hidden = true;
  dom.levelSelect.hidden = false;
  renderLevelList();
  renderProgressPanel();
  updateGlobalControls();
  requestAnimationFrame(loop);
}
init();
