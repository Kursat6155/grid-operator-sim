// Accessible SVG frequency, gauge and timeline charts.

import { svgEl, clear } from "./dom.js";

function buildPath(times, values, xOf, yOf, maxTime) {
  const points = [];
  const n = Math.min(times.length, values.length);
  for (let i = 0; i < n; i += 1) {
    if (maxTime !== undefined && times[i] > maxTime + 1e-9) break;
    points.push([times[i], values[i]]);
  }
  if (points.length === 0) return "";
  const step = Math.max(1, Math.ceil(points.length / 360));
  let d = "";
  for (let i = 0; i < points.length; i += step) {
    const [t, v] = points[i];
    d += `${i === 0 ? "M" : "L"}${xOf(t).toFixed(2)},${yOf(v).toFixed(2)} `;
  }
  const last = points[points.length - 1];
  if ((points.length - 1) % step !== 0) {
    d += `L${xOf(last[0]).toFixed(2)},${yOf(last[1]).toFixed(2)}`;
  }
  return d.trim();
}

function niceTicks(min, max, count = 5) {
  const span = max - min;
  if (!(span > 0)) return [min];
  const rough = span / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const candidates = [1, 2, 2.5, 5, 10].map((v) => v * power);
  const step = candidates.find((v) => v >= rough) ?? power * 10;
  const start = Math.ceil(min / step) * step;
  const ticks = [];
  for (let v = start; v <= max + 1e-9; v += step) {
    ticks.push(Number(v.toFixed(6)));
  }
  return ticks;
}

export function renderFrequencyChart(container, options) {
  const {
    duration,
    series,
    band = null,
    threshold = null,
    yBounds = null,
    currentTime = null,
    xLabel = "Time (s)",
    yLabel = "Frequency (Hz)",
    xTicks: customXTicks = null,
    compact = false,
  } = options;
  clear(container);
  const W = compact ? 340 : 760;
  const H = compact ? 194 : 300;
  const M = compact
    ? { left: 48, right: 10, top: 20, bottom: 38 }
    : { left: 62, right: 20, top: 24, bottom: 44 };
  let minV = yBounds ? yBounds[0] : Infinity;
  let maxV = yBounds ? yBounds[1] : -Infinity;
  for (const s of series) {
    for (const v of s.values) {
      if (v < minV) minV = v;
      if (v > maxV) maxV = v;
    }
  }
  if (band) {
    minV = Math.min(minV, band.low);
    maxV = Math.max(maxV, band.high);
  }
  if (threshold !== null) {
    minV = Math.min(minV, threshold);
    maxV = Math.max(maxV, threshold);
  }
  if (!Number.isFinite(minV) || !Number.isFinite(maxV)) {
    minV = 49;
    maxV = 50.2;
  }
  if (maxV - minV < 0.3) {
    const mid = (maxV + minV) / 2;
    minV = mid - 0.2;
    maxV = mid + 0.2;
  }
  const pad = (maxV - minV) * 0.08;
  minV -= pad;
  maxV += pad;
  if (band && band.low < minV) minV = band.low - 0.05;
  const xOf = (t) =>
    M.left +
    (Math.max(0, Math.min(duration, t)) / duration) * (W - M.left - M.right);
  const yOf = (v) =>
    M.top + ((maxV - v) / (maxV - minV)) * (H - M.top - M.bottom);

  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: `chart-svg${compact ? " chart-svg-compact" : ""}`,
    role: "img",
    "aria-label": options.ariaLabel || "Frequency chart",
  });
  const yTicks = niceTicks(minV, maxV, compact ? 4 : 5);
  for (const tick of yTicks) {
    const y = yOf(tick);
    svg.appendChild(
      svgEl("line", { x1: M.left, x2: W - M.right, y1: y, y2: y, class: "chart-grid" }),
    );
    svg.appendChild(
      svgEl("text", {
        x: M.left - 7,
        y: y + 4,
        "text-anchor": "end",
        class: "chart-tick",
        text: tick.toFixed(Math.abs(tick - Math.round(tick)) < 0.05 ? 1 : 2),
      }),
    );
  }
  const xTicks =
    customXTicks || niceTicks(0, duration, compact ? 4 : 6);
  for (const tick of xTicks) {
    if (tick < 0 || tick > duration + 1e-9) continue;
    const x = xOf(tick);
    svg.appendChild(
      svgEl("line", { x1: x, x2: x, y1: M.top, y2: H - M.bottom, class: "chart-grid" }),
    );
    svg.appendChild(
      svgEl("text", {
        x,
        y: H - M.bottom + 16,
        "text-anchor": "middle",
        class: "chart-tick",
        text: String(Math.round(tick)),
      }),
    );
  }
  svg.appendChild(
    svgEl("line", {
      x1: M.left,
      x2: W - M.right,
      y1: H - M.bottom,
      y2: H - M.bottom,
      class: "chart-axis",
    }),
  );
  svg.appendChild(
    svgEl("line", {
      x1: M.left,
      x2: M.left,
      y1: M.top,
      y2: H - M.bottom,
      class: "chart-axis",
    }),
  );
  svg.appendChild(
    svgEl("text", { x: M.left, y: 13, class: "chart-axis-label", text: yLabel }),
  );
  svg.appendChild(
    svgEl("text", {
      x: W - M.right,
      y: H - 5,
      "text-anchor": "end",
      class: "chart-axis-label",
      text: xLabel,
    }),
  );

  if (band) {
    const yHigh = yOf(band.high);
    const yLow = yOf(band.low);
    svg.appendChild(
      svgEl("rect", {
        x: M.left,
        y: yHigh,
        width: W - M.left - M.right,
        height: Math.max(1, yLow - yHigh),
        class: "chart-band",
      }),
    );
    svg.appendChild(
      svgEl("text", {
        x: W - M.right - 5,
        y: Math.max(M.top + 12, yHigh - 5),
        "text-anchor": "end",
        class: "chart-band-label",
        text: band.label,
      }),
    );
  }
  if (threshold !== null) {
    const y = yOf(threshold);
    svg.appendChild(
      svgEl("line", {
        x1: M.left,
        x2: W - M.right,
        y1: y,
        y2: y,
        class: "chart-threshold",
      }),
    );
    svg.appendChild(
      svgEl("text", {
        x: M.left + 5,
        y: y - 5,
        class: "chart-threshold-label",
        text: options.thresholdLabel || `${threshold.toFixed(1)} Hz`,
      }),
    );
  }
  for (const s of series) {
    const maxTime = s.maxTime !== undefined ? s.maxTime : duration;
    const d = buildPath(s.times, s.values, xOf, yOf, maxTime);
    if (!d) continue;
    svg.appendChild(
      svgEl("path", { d, class: `chart-line chart-line-${s.kind || "model"}` }),
    );
  }
  if (currentTime !== null) {
    const x = xOf(currentTime);
    svg.appendChild(
      svgEl("line", {
        x1: x,
        x2: x,
        y1: M.top,
        y2: H - M.bottom,
        class: "chart-cursor",
      }),
    );
  }
  for (const marker of options.markers || []) {
    if (marker.time < 0 || marker.time > duration + 1e-9) continue;
    const x = xOf(marker.time);
    const y = yOf(marker.value);
    svg.appendChild(
      svgEl("circle", {
        cx: x,
        cy: y,
        r: 4.5,
        class: `chart-marker chart-marker-${marker.kind || "model"}`,
      }),
    );
    if (marker.label) {
      const labelX = Math.min(W - M.right - 4, Math.max(M.left + 4, x + (marker.dx ?? 8)));
      const labelY = Math.min(H - M.bottom - 6, Math.max(M.top + 13, y + (marker.dy ?? -8)));
      svg.appendChild(
        svgEl("text", {
          x: labelX,
          y: labelY,
          "text-anchor": marker.anchor || "start",
          class: "chart-marker-label",
          text: marker.label,
        }),
      );
    }
  }
  container.appendChild(svg);
}

export function renderFrequencyGauge(container, options) {
  clear(container);
  const {
    value,
    min = 48.4,
    max = 50.6,
    low = 49.8,
    high = 50.2,
    threshold = null,
    label = "Frequency",
    status = "",
    compact = false,
  } = options;
  const W = compact ? 340 : 760;
  const H = compact ? 82 : 88;
  const left = 18;
  const right = 18;
  const barY = 43;
  const barH = 15;
  const span = max - min;
  const xOf = (v) => left + ((Math.min(max, Math.max(min, v)) - min) / span) * (W - left - right);
  const safeLow = threshold !== null ? threshold : low;
  const safeHigh = threshold !== null ? max : high;
  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "chart-gauge",
    role: "img",
    "aria-label": `${label} gauge. Now ${Number.isFinite(value) ? value.toFixed(3) : "not started"} hertz. Safe zone ${safeLow.toFixed(1)} to ${safeHigh.toFixed(1)} hertz. ${status}`,
  });
  svg.appendChild(
    svgEl("rect", {
      x: left,
      y: barY,
      width: W - left - right,
      height: barH,
      rx: 4,
      class: "gauge-track",
    }),
  );
  const sx = xOf(safeLow);
  const ex = xOf(safeHigh);
  svg.appendChild(
    svgEl("rect", {
      x: sx,
      y: barY,
      width: Math.max(1, ex - sx),
      height: barH,
      rx: 3,
      class: "gauge-safe",
    }),
  );
  const tickValues = [min, (min + max) / 2, max];
  for (const tick of tickValues) {
    svg.appendChild(
      svgEl("text", {
        x: xOf(tick),
        y: barY - 8,
        "text-anchor": "middle",
        class: "gauge-label",
        text: tick.toFixed(1),
      }),
    );
  }
  svg.appendChild(
    svgEl("text", {
      x: sx + 4,
      y: barY + barH + 16,
      class: "gauge-label",
      text: threshold !== null ? `safe ≥ ${safeLow.toFixed(1)} Hz` : `safe ${safeLow.toFixed(1)}–${safeHigh.toFixed(1)} Hz`,
    }),
  );
  if (threshold !== null) {
    const tx = xOf(threshold);
    svg.appendChild(
      svgEl("line", {
        x1: tx,
        x2: tx,
        y1: barY - 5,
        y2: barY + barH + 4,
        class: "gauge-threshold",
      }),
    );
  }
  if (Number.isFinite(value)) {
    const x = xOf(value);
    const inSafe = value >= safeLow - 1e-9 && value <= safeHigh + 1e-9;
    svg.appendChild(
      svgEl("line", {
        x1: x,
        x2: x,
        y1: barY - 4,
        y2: barY + barH + 4,
        class: `gauge-marker ${inSafe ? "gauge-marker-good" : "gauge-marker-bad"}`,
      }),
    );
    svg.appendChild(
      svgEl("text", {
        x: Math.min(W - 4, Math.max(4, x)),
        y: 14,
        "text-anchor": x > W * 0.75 ? "end" : x < W * 0.25 ? "start" : "middle",
        class: `gauge-value ${inSafe ? "gauge-value-good" : "gauge-value-bad"}`,
        text: `${value.toFixed(3)} Hz`,
      }),
    );
  } else {
    svg.appendChild(
      svgEl("text", {
        x: W / 2,
        y: 14,
        "text-anchor": "middle",
        class: "gauge-value",
        text: "Not started",
      }),
    );
  }
  container.appendChild(svg);
}

export function renderDemandForecastChart(container, options) {
  clear(container);
  const { points = [], compact = false } = options;
  const W = compact ? 340 : 760;
  const H = compact ? 88 : 108;
  const M = { left: 48, right: 10, top: 20, bottom: 26 };
  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "chart-svg chart-forecast",
    role: "img",
    "aria-label": options.ariaLabel || "Next 30 second demand forecast with uncertainty band",
  });
  if (points.length === 0) {
    container.appendChild(svg);
    return;
  }
  const maxLead = Math.max(1, points[points.length - 1].lead_s);
  let minV = Infinity;
  let maxV = -Infinity;
  for (const pt of points) {
    minV = Math.min(minV, pt.low_mw);
    maxV = Math.max(maxV, pt.high_mw);
  }
  const pad = (maxV - minV) * 0.1;
  minV -= pad;
  maxV += pad;
  const xOf = (lead) => M.left + (lead / maxLead) * (W - M.left - M.right);
  const yOf = (mw) => M.top + ((maxV - mw) / (maxV - minV)) * (H - M.top - M.bottom);
  const lowPts = points.map((p) => `${xOf(p.lead_s).toFixed(1)},${yOf(p.low_mw).toFixed(1)}`);
  const highPts = points
    .slice()
    .reverse()
    .map((p) => `${xOf(p.lead_s).toFixed(1)},${yOf(p.high_mw).toFixed(1)}`);
  const bandD = `M${lowPts.join(" L")} L${highPts.join(" L")} Z`;
  svg.appendChild(svgEl("path", { d: bandD, class: "forecast-band" }));
  const nominalD = points
    .map((p, idx) => `${idx === 0 ? "M" : "L"}${xOf(p.lead_s).toFixed(1)},${yOf(p.nominal_mw).toFixed(1)}`)
    .join(" ");
  svg.appendChild(svgEl("path", { d: nominalD, class: "forecast-line" }));
  svg.appendChild(
    svgEl("line", { x1: M.left, x2: W - M.right, y1: H - M.bottom, y2: H - M.bottom, class: "chart-axis" }),
  );
  svg.appendChild(
    svgEl("text", { x: M.left, y: 12, class: "chart-axis-label", text: "Next 30 s demand forecast (MW)" }),
  );
  for (const lead of [0, maxLead / 2, maxLead]) {
    svg.appendChild(
      svgEl("text", {
        x: xOf(lead),
        y: H - 7,
        "text-anchor": lead === 0 ? "start" : lead === maxLead ? "end" : "middle",
        class: "chart-tick",
        text: `+${Math.round(lead)} s`,
      }),
    );
  }
  svg.appendChild(
    svgEl("text", {
      x: M.left - 6,
      y: yOf(points[0].nominal_mw) + 4,
      "text-anchor": "end",
      class: "chart-tick",
      text: `${Math.round(points[0].nominal_mw)}`,
    }),
  );
  container.appendChild(svg);
}

export function renderSparkbars(container, options) {
  const { values, labels, ariaLabel, compact = false } = options;
  clear(container);
  const W = compact ? 340 : 760;
  const H = compact ? 180 : 190;
  const left = compact ? 34 : 42;
  const right = 12;
  const top = 22;
  const bottom = 36;
  const maxVal = Math.max(1, ...values);
  const bandW = (W - left - right) / Math.max(1, values.length);
  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "chart-svg",
    role: "img",
    "aria-label": ariaLabel || "Bar chart",
  });
  for (let i = 0; i < values.length; i += 1) {
    const h = (values[i] / maxVal) * (H - top - bottom);
    const x = left + i * bandW + bandW * 0.15;
    const w = bandW * 0.7;
    const y = H - bottom - h;
    svg.appendChild(
      svgEl("rect", {
        x,
        y,
        width: w,
        height: Math.max(1, h),
        class: "chart-bar",
      }),
    );
    svg.appendChild(
      svgEl("text", {
        x: x + w / 2,
        y: H - bottom + 17,
        "text-anchor": "middle",
        class: "chart-tick",
        text: labels[i],
      }),
    );
    svg.appendChild(
      svgEl("text", {
        x: x + w / 2,
        y: Math.max(13, y - 5),
        "text-anchor": "middle",
        class: "chart-tick",
        text: options.formatValue ? options.formatValue(values[i]) : Math.round(values[i]).toLocaleString("en-GB"),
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
  container.appendChild(svg);
}

// ---------------------------------------------------------------------------
// Voltage chart for level 6 (28 April 2025)
// ---------------------------------------------------------------------------

// The voltage chart opens at 12:32:00 and ends at 12:33:30.
export const VOLTAGE_CLOCK_START_S = 12 * 3600 + 32 * 60;

function pad2(value) {
  return String(value).padStart(2, "0");
}

export function formatVoltageClock(seconds) {
  const total = Math.floor(Number(VOLTAGE_CLOCK_START_S) + Math.max(0, Number(seconds) || 0));
  const hours = Math.floor(total / 3600) % 24;
  const minutes = Math.floor(total / 60) % 60;
  const secs = total % 60;
  return `${pad2(hours)}:${pad2(minutes)}:${pad2(secs)}`;
}

export function renderVoltageChart(container, options) {
  const {
    duration = 90,
    series = [],
    yBounds = [400, 450],
    thresholds = [
      { value: 420, label: "420 kV Portugal" },
      { value: 435, label: "435 kV Spain" },
    ],
    trips = [],
    reportedTrips = [],
    currentTime = null,
    compact = false,
  } = options;
  clear(container);
  const W = compact ? 340 : 760;
  const H = compact ? 206 : 314;
  const M = compact
    ? { left: 44, right: 10, top: 18, bottom: 42 }
    : { left: 56, right: 18, top: 22, bottom: 46 };
  const minV = yBounds[0];
  const maxV = yBounds[1];
  const xOf = (t) =>
    M.left +
    (Math.max(0, Math.min(duration, t)) / duration) * (W - M.left - M.right);
  const yOf = (v) =>
    M.top + ((maxV - v) / (maxV - minV)) * (H - M.top - M.bottom);

  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: `chart-svg${compact ? " chart-svg-compact" : ""}`,
    role: "img",
    "aria-label": options.ariaLabel || "Voltage chart from 12:32:00 to 12:33:30",
  });

  const yTicks = niceTicks(minV, maxV, 5);
  for (const tick of yTicks) {
    const y = yOf(tick);
    svg.appendChild(
      svgEl("line", { x1: M.left, x2: W - M.right, y1: y, y2: y, class: "chart-grid" }),
    );
    svg.appendChild(
      svgEl("text", {
        x: M.left - 6,
        y: y + 4,
        "text-anchor": "end",
        class: "chart-tick",
        text: tick.toFixed(0),
      }),
    );
  }

  const tickStep = compact ? 30 : 15;
  const xTicks = [];
  for (let t = 0; t <= duration + 1e-9; t += tickStep) xTicks.push(t);
  for (const tick of xTicks) {
    const x = xOf(tick);
    svg.appendChild(
      svgEl("line", { x1: x, x2: x, y1: M.top, y2: H - M.bottom, class: "chart-grid" }),
    );
    svg.appendChild(
      svgEl("text", {
        x,
        y: H - M.bottom + 16,
        "text-anchor": tick === 0 ? "start" : tick >= duration - 1e-9 ? "end" : "middle",
        class: "chart-tick",
        text: formatVoltageClock(tick),
      }),
    );
  }
  svg.appendChild(
    svgEl("line", {
      x1: M.left,
      x2: W - M.right,
      y1: H - M.bottom,
      y2: H - M.bottom,
      class: "chart-axis",
    }),
  );
  svg.appendChild(
    svgEl("line", {
      x1: M.left,
      x2: M.left,
      y1: M.top,
      y2: H - M.bottom,
      class: "chart-axis",
    }),
  );
  svg.appendChild(
    svgEl("text", { x: M.left, y: 12, class: "chart-axis-label", text: "Voltage (kV)" }),
  );
  if (!compact) {
    svg.appendChild(
      svgEl("text", {
        x: W - M.right,
        y: H - 4,
        "text-anchor": "end",
        class: "chart-axis-label",
        text: "Clock time",
      }),
    );
  }

  for (const threshold of thresholds) {
    const y = yOf(threshold.value);
    svg.appendChild(
      svgEl("line", {
        x1: M.left,
        x2: W - M.right,
        y1: y,
        y2: y,
        class: "chart-threshold",
      }),
    );
    svg.appendChild(
      svgEl("text", {
        x: M.left + 4,
        y: y - 4,
        class: "chart-threshold-label",
        text: threshold.label,
      }),
    );
  }

  for (const s of series) {
    const maxTime = s.maxTime !== undefined ? s.maxTime : duration;
    const d = buildPath(s.times, s.values, xOf, yOf, maxTime);
    if (!d) continue;
    svg.appendChild(
      svgEl("path", { d, class: `chart-line chart-line-${s.kind || "model"}` }),
    );
  }

  if (currentTime !== null) {
    const x = xOf(currentTime);
    svg.appendChild(
      svgEl("line", {
        x1: x,
        x2: x,
        y1: M.top,
        y2: H - M.bottom,
        class: "chart-cursor",
      }),
    );
  }

  const firstSeries = series[0] || { times: [], values: [] };
  const valueAt = (time) => {
    let best = firstSeries.values[0] ?? 420;
    let bestDiff = Infinity;
    for (let i = 0; i < firstSeries.times.length; i += 1) {
      const diff = Math.abs(firstSeries.times[i] - time);
      if (diff < bestDiff) {
        bestDiff = diff;
        best = firstSeries.values[i];
      }
    }
    return best;
  };

  const reported = reportedTrips
    .map((trip) => Number(trip.time_s ?? trip))
    .filter((time) => Number.isFinite(time) && time >= 0 && time <= duration + 1e-9);
  for (const time of reported) {
    const x = xOf(time);
    svg.appendChild(
      svgEl("line", {
        x1: x,
        x2: x,
        y1: H - M.bottom,
        y2: H - M.bottom + 6,
        class: "chart-reported-tick",
      }),
    );
  }
  if (reported.length > 0) {
    const mid = (Math.min(...reported) + Math.max(...reported)) / 2;
    svg.appendChild(
      svgEl("text", {
        x: xOf(mid),
        y: H - 7,
        "text-anchor": "middle",
        class: "chart-reported-label",
        text: "reported",
      }),
    );
  }

  const sortedTrips = trips
    .map((trip) => ({
      time_s: Number(trip.time_s),
      mw: Number(trip.mw ?? 0),
      voltage_kv: Number.isFinite(Number(trip.voltage_kv))
        ? Number(trip.voltage_kv)
        : valueAt(Number(trip.time_s)),
    }))
    .filter((trip) => trip.time_s >= 0 && trip.time_s <= duration + 1e-9)
    .sort((a, b) => a.time_s - b.time_s);
  // Trips within 3 s share one label, because separate labels would overlap.
  const clusters = [];
  for (const trip of sortedTrips) {
    const x = xOf(trip.time_s);
    const y = yOf(trip.voltage_kv);
    const last = clusters[clusters.length - 1];
    if (last && trip.time_s - last.time_s <= 3) {
      last.count += 1;
      last.mw += trip.mw;
    } else {
      clusters.push({ time_s: trip.time_s, x, y, mw: trip.mw, count: 1 });
    }
    svg.appendChild(
      svgEl("circle", {
        cx: x,
        cy: y,
        r: 4.5,
        class: "chart-marker chart-marker-trip",
      }),
    );
  }
  for (const cluster of clusters) {
    const mw = Math.round(cluster.mw).toLocaleString("en-US");
    svg.appendChild(
      svgEl("text", {
        x: Math.max(M.left + 2, cluster.x - 8),
        y: Math.max(M.top + 12, cluster.y - 9),
        "text-anchor": "end",
        class: "chart-marker-label chart-trip-label",
        text: cluster.count === 1 ? `${mw} MW` : `${cluster.count} groups, ${mw} MW`,
      }),
    );
  }
  container.appendChild(svg);
}
