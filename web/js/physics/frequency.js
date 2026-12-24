// One-machine system frequency response, ported from the Python package.
// Fixed-step classical RK4. Pure functions, no DOM or file access.

export const NOMINAL_FREQUENCY_HZ = 50.0;
export const DEMAND_EFFECT_MW_AT_49_5_HZ = 350.0;
export const REFERENCE_DEMAND_MW = 29000.0;
export const LFDD_TRIGGER_HZ = 48.8;
export const STATIC_TRIGGER_HZ = 49.7;
export const STATIC_DELIVERY_S = 30.0;
export const RESPONSE_FULL_AT_DEVIATION_HZ = 0.5;

export function demandDampingMwPerHz(demandMw) {
  return (
    (DEMAND_EFFECT_MW_AT_49_5_HZ / RESPONSE_FULL_AT_DEVIATION_HZ) *
    (demandMw / REFERENCE_DEMAND_MW)
  );
}

function forcingAt(losses, t) {
  let total = 0.0;
  for (const event of losses) {
    if (event.time_s <= t + 1e-9) total += event.loss_mw;
  }
  return total;
}

function clipDeviation(deviationHz, fullDeviationHz) {
  if (fullDeviationHz <= 0.0) {
    throw new Error("full_deviation_hz must be positive");
  }
  const ratio = deviationHz / fullDeviationHz;
  return Math.min(Math.max(ratio, 0.0), 1.0);
}

function normalizeResponse(response) {
  return {
    dynamic_mw: response.dynamic_mw ?? 0.0,
    enhanced_mw: response.enhanced_mw ?? 0.0,
    tau_dynamic_s: response.tau_dynamic_s ?? 2.0,
    tau_enhanced_s: response.tau_enhanced_s ?? 0.5,
    static_blocks: response.static_blocks ?? [],
    full_deviation_hz: response.full_deviation_hz ?? RESPONSE_FULL_AT_DEVIATION_HZ,
    delivery_scale: response.delivery_scale ?? 1.0,
  };
}

export function simulateFrequency(durationS, params) {
  const {
    inertia_gva_s,
    demand_mw,
    losses = [],
    response: rawResponse,
    lfdd_mw = 0.0,
    lfdd_trigger_hz = LFDD_TRIGGER_HZ,
    triggers = [],
    f_initial_hz = NOMINAL_FREQUENCY_HZ,
    f0_hz = NOMINAL_FREQUENCY_HZ,
    dt_s = 0.05,
    store_interval_s = null,
    extra_injection_fn = null,
  } = params;
  const response = normalizeResponse(rawResponse);
  if (dt_s <= 0.0) throw new Error("dt_s must be positive");
  if (inertia_gva_s <= 0.0) throw new Error("inertia_gva_s must be positive");
  const nSteps = Math.round(durationS / dt_s);
  if (Math.abs(nSteps * dt_s - durationS) > 1e-9 * Math.max(1.0, durationS)) {
    throw new Error("duration_s must be an integer multiple of dt_s");
  }
  const eMvaS = inertia_gva_s * 1000.0;
  const damping = demandDampingMwPerHz(demand_mw);
  const kInertia = f0_hz / (2.0 * eMvaS);
  const scale = response.delivery_scale;
  const dynCap = response.dynamic_mw * scale;
  const enhCap = response.enhanced_mw * scale;
  const tauDyn = response.tau_dynamic_s;
  const tauEnh = response.tau_enhanced_s;
  const blocks = response.static_blocks;
  const nBlocks = blocks.length;
  const blockCaps = blocks.map((block) => (block.mw ?? 0.0) * scale);
  const blockRates = blocks.map((block, index) =>
    block.delivery_s > 0 ? blockCaps[index] / block.delivery_s : 0.0,
  );
  const blockThresholds = blocks.map((block) => (block.trigger_hz ?? STATIC_TRIGGER_HZ) - f0_hz);
  const storeStride =
    store_interval_s === null ? 1 : Math.max(1, Math.round(store_interval_s / dt_s));

  let x = f_initial_hz - f0_hz;
  let pDyn = 0.0;
  let pEnh = 0.0;
  let pBlocks = new Array(nBlocks).fill(0.0);
  const blockOn = new Array(nBlocks).fill(false);
  const blockTrigger = new Array(nBlocks).fill(null);
  const triggerOn = new Array(triggers.length).fill(false);
  const triggerTrigger = new Array(triggers.length).fill(null);
  let lfddOn = false;
  let lfddTrigger = null;
  const lfddThreshold = lfdd_trigger_hz - f0_hz;

  const times = [];
  const freqs = [];
  const dynHist = [];
  const enhHist = [];
  const staticHist = [];
  const blockHist = blocks.map(() => []);
  const lfddHist = [];
  const lossHist = [];

  function record(t, lossMw) {
    times.push(t);
    freqs.push(f0_hz + x);
    dynHist.push(pDyn);
    enhHist.push(pEnh);
    let staticSum = 0.0;
    for (let j = 0; j < nBlocks; j += 1) {
      staticSum += pBlocks[j];
      blockHist[j].push(pBlocks[j]);
    }
    staticHist.push(staticSum);
    lfddHist.push(lfddOn ? lfdd_mw : 0.0);
    lossHist.push(lossMw);
  }

  function derivative(state, lossMw, injectionMw, activeBlocks, extraInjectionMw = 0.0) {
    const xv = state[0];
    const pd = state[1];
    const pe = state[2];
    const statics = state.slice(3);
    const deviation = -xv;
    const frac = clipDeviation(deviation, response.full_deviation_hz);
    const targetDyn = dynCap * frac;
    const targetEnh = enhCap * frac;
    let staticSum = 0.0;
    for (let j = 0; j < statics.length; j += 1) staticSum += statics[j];
    const dx = kInertia * (
      pd + pe + staticSum + injectionMw + extraInjectionMw - lossMw - damping * xv
    );
    const dpd = (targetDyn - pd) / tauDyn;
    const dpe = (targetEnh - pe) / tauEnh;
    const derivs = [dx, dpd, dpe];
    for (let j = 0; j < nBlocks; j += 1) {
      if (activeBlocks[j] && statics[j] < blockCaps[j] && blockRates[j] > 0.0) {
        derivs.push(blockRates[j]);
      } else {
        derivs.push(0.0);
      }
    }
    return derivs;
  }

  let lossMw = forcingAt(losses, 0.0);
  record(0.0, lossMw);
  let state = [x, pDyn, pEnh, ...pBlocks];

  for (let k = 1; k <= nSteps; k += 1) {
    const t = (k - 1) * dt_s;
    lossMw = forcingAt(losses, t);
    x = state[0];
    for (let j = 0; j < nBlocks; j += 1) {
      if (!blockOn[j] && x <= blockThresholds[j]) {
        blockOn[j] = true;
        blockTrigger[j] = t;
      }
    }
    let injectionMw = 0.0;
    if (!lfddOn && lfdd_mw !== 0.0 && x <= lfddThreshold) {
      lfddOn = true;
      lfddTrigger = t;
    }
    if (lfddOn) injectionMw += lfdd_mw;
    for (let idx = 0; idx < triggers.length; idx += 1) {
      const trigger = triggers[idx];
      if (!triggerOn[idx] && x <= trigger.trigger_hz - f0_hz) {
        triggerOn[idx] = true;
        triggerTrigger[idx] = t;
      }
      if (triggerOn[idx]) injectionMw += trigger.change_mw;
    }
    const current = state.slice();
    const extraInjectionMw = extra_injection_fn ? Number(extra_injection_fn(t)) || 0.0 : 0.0;
    const k1 = derivative(current, lossMw, injectionMw, blockOn, extraInjectionMw);
    const s2 = current.map((value, i) => value + 0.5 * dt_s * k1[i]);
    const k2 = derivative(s2, lossMw, injectionMw, blockOn, extraInjectionMw);
    const s3 = current.map((value, i) => value + 0.5 * dt_s * k2[i]);
    const k3 = derivative(s3, lossMw, injectionMw, blockOn, extraInjectionMw);
    const s4 = current.map((value, i) => value + dt_s * k3[i]);
    const k4 = derivative(s4, lossMw, injectionMw, blockOn, extraInjectionMw);
    state = current.map(
      (value, i) => value + (dt_s / 6.0) * (k1[i] + 2.0 * k2[i] + 2.0 * k3[i] + k4[i]),
    );
    state[1] = Math.min(Math.max(state[1], 0.0), Math.max(dynCap, 0.0));
    state[2] = Math.min(Math.max(state[2], 0.0), Math.max(enhCap, 0.0));
    for (let j = 0; j < nBlocks; j += 1) {
      state[3 + j] = Math.min(
        Math.max(state[3 + j], 0.0),
        Math.max(blockCaps[j], 0.0),
      );
    }
    x = state[0];
    pDyn = state[1];
    pEnh = state[2];
    pBlocks = state.slice(3);
    const tNext = k * dt_s;
    if (k % storeStride === 0 || k === nSteps) {
      record(tNext, forcingAt(losses, tNext));
    }
  }

  let earliestStatic = null;
  if (nBlocks > 0) {
    for (const value of blockTrigger) {
      if (value !== null && (earliestStatic === null || value < earliestStatic)) {
        earliestStatic = value;
      }
    }
  }
  return {
    times,
    frequency_hz: freqs,
    dynamic_mw: dynHist,
    enhanced_mw: enhHist,
    static_mw: staticHist,
    static_block_mw: blockHist,
    lfdd_mw: lfddHist,
    net_loss_mw: lossHist,
    static_trigger_time_s: earliestStatic,
    static_trigger_times_s: blockTrigger,
    lfdd_trigger_time_s: lfddTrigger,
    trigger_times_s: triggerTrigger,
    dt_s,
    inertia_gva_s,
    demand_mw,
  };
}

export function analyticNoResponse(times, params) {
  const {
    inertia_gva_s,
    demand_mw,
    loss_mw,
    f0_hz = NOMINAL_FREQUENCY_HZ,
    f_initial_hz = NOMINAL_FREQUENCY_HZ,
  } = params;
  const damping = demandDampingMwPerHz(demand_mw);
  const eMvaS = inertia_gva_s * 1000.0;
  const x0 = f_initial_hz - f0_hz;
  return times.map((t) => {
    if (damping === 0.0) {
      return f_initial_hz - (f0_hz * loss_mw) / (2.0 * eMvaS) * t;
    }
    const decay = (damping * f0_hz) / (2.0 * eMvaS);
    const xss = x0 - loss_mw / damping;
    return f0_hz + xss + (x0 - xss) * Math.exp(-decay * t);
  });
}

export function interpAt(times, values, t) {
  if (times.length === 0) return 0.0;
  if (t <= times[0]) return values[0];
  const last = times.length - 1;
  if (t >= times[last]) return values[last];
  let lo = 0;
  let hi = last;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (times[mid] <= t) lo = mid;
    else hi = mid;
  }
  const span = times[hi] - times[lo];
  if (span === 0) return values[lo];
  const frac = (t - times[lo]) / span;
  return values[lo] + frac * (values[hi] - values[lo]);
}

export function sliceTrace(trace, maxTime) {
  const times = [];
  const frequency_hz = [];
  const dynamic_mw = [];
  const enhanced_mw = [];
  const static_mw = [];
  const lfdd_mw = [];
  const net_loss_mw = [];
  for (let i = 0; i < trace.times.length; i += 1) {
    if (trace.times[i] > maxTime + 1e-9) break;
    times.push(trace.times[i]);
    frequency_hz.push(trace.frequency_hz[i]);
    if (trace.dynamic_mw) dynamic_mw.push(trace.dynamic_mw[i]);
    if (trace.enhanced_mw) enhanced_mw.push(trace.enhanced_mw[i]);
    if (trace.static_mw) static_mw.push(trace.static_mw[i]);
    if (trace.lfdd_mw) lfdd_mw.push(trace.lfdd_mw[i]);
    if (trace.net_loss_mw) net_loss_mw.push(trace.net_loss_mw[i]);
  }
  return {
    ...trace,
    times,
    frequency_hz,
    dynamic_mw,
    enhanced_mw,
    static_mw,
    lfdd_mw,
    net_loss_mw,
  };
}

export function averageRocoF(trace, windowS = 0.5) {
  if (trace.times.length < 2) return null;
  if (trace.times[trace.times.length - 1] < windowS - 1e-9) return null;
  const f0 = interpAt(trace.times, trace.frequency_hz, 0);
  const f1 = interpAt(trace.times, trace.frequency_hz, windowS);
  return (f1 - f0) / windowS;
}

export function minFrequency(trace) {
  let min = Infinity;
  let minTime = 0.0;
  for (let i = 0; i < trace.frequency_hz.length; i += 1) {
    if (trace.frequency_hz[i] < min) {
      min = trace.frequency_hz[i];
      minTime = trace.times[i];
    }
  }
  return { minimum_hz: min, minimum_time_s: minTime };
}

export function firstNadir(times, frequencyHz, options = {}) {
  const {
    min_fall_hz = 0.05,
    min_rise_hz = 0.02,
    window_s = 2.0,
  } = options;
  const f = frequencyHz;
  const t = times;
  const n = f.length;
  if (n === 0) throw new Error("empty trace");
  let halfWindow = 1;
  if (n > 1) {
    const diffs = [];
    for (let i = 1; i < n; i += 1) diffs.push(t[i] - t[i - 1]);
    diffs.sort((a, b) => a - b);
    const median = diffs[Math.floor(diffs.length / 2)];
    halfWindow = Math.max(1, Math.round(window_s / median));
  }
  for (let i = halfWindow; i < n - halfWindow; i += 1) {
    let winMin = Infinity;
    for (let j = i - halfWindow; j <= i + halfWindow; j += 1) {
      if (f[j] < winMin) winMin = f[j];
    }
    if (f[i] <= winMin + 1e-12 && f[i] < f[0] - min_fall_hz) {
      let maxAfter = -Infinity;
      for (let j = i; j < n; j += 1) {
        if (f[j] > maxAfter) maxAfter = f[j];
      }
      if (maxAfter >= f[i] + min_rise_hz) {
        return { time_s: t[i], frequency_hz: f[i] };
      }
    }
  }
  let idx = 0;
  for (let i = 1; i < n; i += 1) if (f[i] < f[idx]) idx = i;
  return { time_s: t[idx], frequency_hz: f[idx] };
}

export function maeAgainst(times, modelHz, obsTimes, obsHz, maxTimeS = 85.0) {
  let total = 0.0;
  let count = 0;
  for (let i = 0; i < obsTimes.length; i += 1) {
    const t = obsTimes[i];
    if (t >= 0.0 && t <= maxTimeS + 1e-9) {
      total += Math.abs(interpAt(times, modelHz, t) - obsHz[i]);
      count += 1;
    }
  }
  return count > 0 ? total / count : 0.0;
}
