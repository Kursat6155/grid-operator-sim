// RTS-24 schematic map on SVG. Fixed coordinates, not geographic.
// Lines are offset when parallel, thickness follows rating, and labels avoid buses.

import { svgEl, clear, formatNum } from "./dom.js";

const PARALLEL_PAIRS = [
  [24, 25],
  [31, 32],
  [33, 34],
  [35, 36],
];
const PARALLEL_OFFSET = { 24: -4.5, 25: 4.5, 31: -4.5, 32: 4.5, 33: -4.5, 34: 4.5, 35: -4.5, 36: 4.5 };

export function lineName(branch) {
  return `line ${branch.fbus}-${branch.tbus}`;
}

function pointTransform(coords, width, height, margin) {
  const xs = Object.values(coords).map((c) => c[0]);
  const ys = Object.values(coords).map((c) => c[1]);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const padX = 0.45;
  const padY = 0.45;
  return (busId) => {
    const [x, y] = coords[String(busId)] || coords[busId];
    return [
      margin + ((x - minX + padX) / (maxX - minX + 2 * padX)) * (width - 2 * margin),
      margin + ((maxY - y + padY) / (maxY - minY + 2 * padY)) * (height - 2 * margin),
    ];
  };
}

function boxOverlapsBus(box, buses) {
  for (const bus of buses) {
    const nx = Math.max(box.x, Math.min(bus.x, box.x + box.w));
    const ny = Math.max(box.y, Math.min(bus.y, box.y + box.h));
    const dx = nx - bus.x;
    const dy = ny - bus.y;
    if (dx * dx + dy * dy < (bus.r + 3) * (bus.r + 3)) return true;
  }
  return false;
}

function boxesOverlap(a, b) {
  return !(a.x + a.w < b.x || b.x + b.w < a.x || a.y + a.h < b.y || b.y + b.h < a.y);
}

function textWidth(text, height = 15) {
  return Math.max(height, String(text).length * 6.4 + 6);
}

function placeLabel(geom, text, buses, placed, width, height = 15, preferNormalSign = 0) {
  const { x1, y1, x2, y2, nx, ny, W, H } = geom;
  const fractions = [0.5, 0.42, 0.58, 0.34, 0.66, 0.27, 0.73, 0.22, 0.78, 0.15, 0.85];
  const unitOffsets = preferNormalSign
    ? [14, 24, -14, -24, 36, -36, 0, 50, -50]
    : [0, 14, -14, 24, -24, 36, -36, 50, -50];
  const offsets = unitOffsets.map((value) => value * (W / 760));
  for (const frac of fractions) {
    const px = x1 + (x2 - x1) * frac;
    const py = y1 + (y2 - y1) * frac;
    for (const off of offsets) {
      const cx = px + nx * off;
      const cy = py + ny * off;
      const x = Math.min(W - width - 2, Math.max(2, cx - width / 2));
      const y = Math.min(H - height - 2, Math.max(2, cy - height / 2));
      const box = { x, y, w: width, h: height };
      if (boxOverlapsBus(box, buses)) continue;
      if (placed.some((other) => boxesOverlap(box, other))) continue;
      placed.push(box);
      return { x: x + width / 2, y: y + height - 3.5, box };
    }
  }
  // Spiral search around the line midpoint; never return an overlapping box.
  const mx = (x1 + x2) / 2;
  const my = (y1 + y2) / 2;
  for (let ring = 1; ring <= 24; ring += 1) {
    for (let step = 0; step < 8; step += 1) {
      const angle = (step / 8) * Math.PI * 2;
      const cx = mx + Math.cos(angle) * ring * 7 + nx * (ring % 2 ? 5 : -5);
      const cy = my + Math.sin(angle) * ring * 7 + ny * (ring % 2 ? 5 : -5);
      const x = Math.min(W - width - 2, Math.max(2, cx - width / 2));
      const y = Math.min(H - height - 2, Math.max(2, cy - height / 2));
      const box = { x, y, w: width, h: height };
      if (boxOverlapsBus(box, buses)) continue;
      if (placed.some((other) => boxesOverlap(box, other))) continue;
      placed.push(box);
      return { x: x + width / 2, y: y + height - 3.5, box };
    }
  }
  return null;
}

export function buildMapLayout(network, view, options = {}) {
  const compact = Boolean(options.compact);
  const width = compact ? 340 : 760;
  const height = compact ? 320 : 440;
  const margin = compact ? 24 : 34;
  const coords = network.schematic_coords || network.case.coords;
  const posOf = pointTransform(coords, width, height, margin);
  const activeSet = new Set(view.active || []);
  const overloadSet = new Set(view.overloadedPositions || []);
  const overloadMap = new Map((view.overloads || []).map((overload) => [overload.pos, overload]));
  const repairingSet = new Set((view.repairing_positions || []).map(Number));
  const waitingSet = new Set((view.waiting_positions || []).map(Number));
  const selectedBus = options.selectedBus === undefined || options.selectedBus === null
    ? null
    : Number(options.selectedBus);
  const showAllLabels = Boolean(options.showAllLabels);
  const isStorm = view.levelId === "storm";
  const branches = network.case.branches.filter((branch) => branch.status === 1);
  const busNodes = network.case.buses.map((bus) => {
    const [x, y] = posOf(bus.id);
    const hasGen = (view.pmax?.[bus.id] ?? 0) > 0;
    return {
      id: bus.id,
      x,
      y,
      r: hasGen ? 15 : 12,
      hasGen,
      selected: selectedBus === Number(bus.id),
      gen: Number(view.gen?.[bus.id] ?? 0),
      load: Number(view.load?.[bus.id] ?? 0),
      pmax: Number(view.pmax?.[bus.id] ?? 0),
    };
  });
  const busesForLabels = busNodes.map((bus) => ({ x: bus.x, y: bus.y, r: bus.r }));
  const placed = [];
  const lines = [];

  const segment = (branch) => {
    let [x1, y1] = posOf(branch.fbus);
    let [x2, y2] = posOf(branch.tbus);
    const off = PARALLEL_OFFSET[branch.position] ?? 0;
    if (off !== 0) {
      const dx = x2 - x1;
      const dy = y2 - y1;
      const len = Math.hypot(dx, dy) || 1;
      const nx = -dy / len;
      const ny = dx / len;
      const scaledOff = off * (compact ? 0.65 : 1);
      x1 += nx * scaledOff;
      y1 += ny * scaledOff;
      x2 += nx * scaledOff;
      y2 += ny * scaledOff;
    }
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy) || 1;
    return {
      x1,
      y1,
      x2,
      y2,
      ux: dx / len,
      uy: dy / len,
      nx: -dy / len,
      ny: dx / len,
      W: width,
      H: height,
    };
  };

  // Outaged branches first.
  for (const branch of branches) {
    if (activeSet.has(branch.position)) continue;
    const geom = segment(branch);
    const repairing = isStorm && repairingSet.has(branch.position);
    const waiting = isStorm && waitingSet.has(branch.position);
    let lineClass = "map-line map-line-outaged";
    let statusText = "out of service";
    let statusLabel = "out";
    if (isStorm) {
      if (repairing) {
        lineClass = "map-line map-line-repairing";
        statusText = "under repair";
        statusLabel = "repairing";
      } else if (waiting) {
        lineClass = "map-line map-line-failed";
        statusText = "failed, waiting for a crew";
        statusLabel = "failed";
      } else {
        lineClass = "map-line map-line-outaged";
        statusText = "out after an overload trip";
        statusLabel = "tripped";
      }
    }
    const labelWidth = textWidth(statusLabel, 15);
    const pos = placeLabel(
      geom,
      statusLabel,
      busesForLabels,
      placed,
      labelWidth,
      15,
    );
    lines.push({
      branch,
      kind: "outaged",
      geom,
      lineClass,
      statusText,
      label: pos
        ? {
            text: statusLabel,
            x: pos.x,
            y: pos.y,
            box: pos.box,
            class: isStorm ? "map-outaged-label" : "map-outaged-label",
          }
        : null,
      loadingLabel: null,
      overloadTag: null,
      arrowPoints: null,
    });
  }

  // Active branches with flow direction and selected loading labels.
  for (const branch of branches) {
    if (!activeSet.has(branch.position)) continue;
    const geom = segment(branch);
    const flowValue = view.flowsByPos?.[branch.position];
    const flow = flowValue === undefined ? 0 : Number(flowValue);
    const absFlow = Math.abs(flow);
    const ratio = branch.rate_a > 0 ? absFlow / branch.rate_a : 0;
    const isOverload = overloadSet.has(branch.position);
    const selectedLine =
      selectedBus !== null &&
      (Number(branch.fbus) === selectedBus || Number(branch.tbus) === selectedBus);
    let lineClass = "map-line";
    if (isOverload) lineClass += " map-line-overloaded";
    else if (ratio > 0.70) lineClass += " map-line-loaded";
    const thickness = Math.min(
      6.0,
      1.5 + 3.2 * (Number(branch.rate_a) / 500),
    );
    const showLoading =
      showAllLabels || isOverload || ratio > 0.70 || selectedLine;
    let loadingLabel = null;
    if (showLoading) {
      const loadingText = `${Math.round(ratio * 100)}%`;
      const loadingWidth = textWidth(loadingText, 15);
      const pos = placeLabel(
        geom,
        loadingText,
        busesForLabels,
        placed,
        loadingWidth,
        15,
        1,
      );
      if (pos) {
        loadingLabel = {
          text: loadingText,
          x: pos.x,
          y: pos.y,
          box: pos.box,
          class: isOverload
            ? "map-flow-label map-flow-label-overloaded"
            : "map-flow-label",
        };
      }
    }
    let overloadTag = null;
    if (isOverload) {
      const overload = overloadMap.get(branch.position);
      const tagText = `${lineName(branch)}: ${formatNum(absFlow, 0)} MW · ${Math.ceil(
        overload ? Number(overload.remaining_s) : 0,
      )} s`;
      const tagWidth = Math.max(104, textWidth(tagText, 18) + 8);
      const tagHeight = 18;
      const tagPos = placeLabel(
        geom,
        tagText,
        busesForLabels,
        placed,
        tagWidth,
        tagHeight,
        -1,
      );
      if (tagPos) {
        overloadTag = {
          text: tagText,
          x: tagPos.x,
          y: tagPos.y,
          w: tagWidth,
          h: tagHeight,
          box: tagPos.box,
        };
      }
    }
    const sign = flow >= 0 ? 1 : -1;
    const fx = geom.x1 + (geom.x2 - geom.x1) * 0.57;
    const fy = geom.y1 + (geom.y2 - geom.y1) * 0.57;
    const tipX = fx + geom.ux * sign * 8;
    const tipY = fy + geom.uy * sign * 8;
    const backX = fx - geom.ux * sign * 4;
    const backY = fy - geom.uy * sign * 4;
    const arrowPoints = `${tipX.toFixed(1)},${tipY.toFixed(1)} ${(
      backX +
      geom.nx * 3.8
    ).toFixed(1)},${(backY + geom.ny * 3.8).toFixed(1)} ${(
      backX -
      geom.nx * 3.8
    ).toFixed(1)},${(backY - geom.ny * 3.8).toFixed(1)}`;
    lines.push({
      branch,
      kind: "active",
      geom,
      lineClass,
      thickness,
      flow,
      ratio,
      isOverload,
      loadingLabel,
      overloadTag,
      arrowPoints,
      arrowClass: isOverload ? "map-arrow map-arrow-overloaded" : "map-arrow",
      title: `${lineName(branch)}: ${formatNum(flow, 1)} MW, ${Math.round(
        ratio * 100,
      )}% of ${branch.rate_a} MW continuous limit`,
    });
  }

  return { width, height, margin, buses: busNodes, lines, placed };
}

export function renderNetworkMap(container, view, options = {}) {
  const network = view.network;
  const layout = buildMapLayout(network, view, options);
  const { width, height, buses, lines } = layout;
  const selectedBus = options.selectedBus === undefined || options.selectedBus === null
    ? null
    : Number(options.selectedBus);
  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    class: "map-svg",
    role: "img",
    "aria-label":
      options.ariaLabel ||
      `RTS-24 network schematic. ${view.overloads?.length || 0} overloaded line(s), ${
        view.outaged?.length || 0
      } out of service.`,
  });
  const labelNodes = [];

  for (const item of lines) {
    if (item.kind === "outaged") {
      const line = svgEl("line", {
        x1: item.geom.x1,
        y1: item.geom.y1,
        x2: item.geom.x2,
        y2: item.geom.y2,
        class: item.lineClass,
      });
      if (!view.levelId || view.levelId !== "storm") {
        line.setAttribute("style", "stroke-width:1.5px");
      }
      line.appendChild(
        svgEl("title", {
          text: `${lineName(item.branch)}, ${item.statusText}`,
        }),
      );
      svg.appendChild(line);
      if (item.label) {
        labelNodes.push(
          svgEl("text", {
            x: item.label.x,
            y: item.label.y,
            "text-anchor": "middle",
            class: item.label.class,
            text: item.label.text,
          }),
        );
      }
      continue;
    }
    const line = svgEl("line", {
      x1: item.geom.x1,
      y1: item.geom.y1,
      x2: item.geom.x2,
      y2: item.geom.y2,
      class: item.lineClass,
      "data-branch": item.branch.position,
    });
    const baseWidth = item.isOverload ? Math.max(item.thickness, 4) : item.thickness;
    line.setAttribute("style", `stroke-width:${baseWidth}px`);
    line.appendChild(svgEl("title", { text: item.title }));
    svg.appendChild(line);
    svg.appendChild(
      svgEl("polygon", {
        points: item.arrowPoints,
        class: item.arrowClass,
      }),
    );
    if (item.loadingLabel) {
      labelNodes.push(
        svgEl("text", {
          x: item.loadingLabel.x,
          y: item.loadingLabel.y,
          "text-anchor": "middle",
          class: item.loadingLabel.class,
          text: item.loadingLabel.text,
        }),
      );
    }
    if (item.overloadTag) {
      const tag = svgEl("g", { class: "map-overload-tag" });
      tag.appendChild(
        svgEl("rect", {
          x: item.overloadTag.x - item.overloadTag.w / 2,
          y: item.overloadTag.y - item.overloadTag.h + 3.5,
          width: item.overloadTag.w,
          height: item.overloadTag.h,
          rx: 4,
          class: "map-overload-bg",
        }),
      );
      tag.appendChild(
        svgEl("text", {
          x: item.overloadTag.x,
          y: item.overloadTag.y - 2,
          "text-anchor": "middle",
          class: "map-overload-text",
          text: item.overloadTag.text,
        }),
      );
      labelNodes.push(tag);
    }
  }

  // Every line and arrow is drawn before any label, so labels stay readable.
  for (const node of labelNodes) svg.appendChild(node);

  // Buses.
  for (const bus of buses) {
    const group = svgEl("g", {
      class: `map-bus${bus.selected ? " map-bus-selected" : ""}`,
      role: options.onSelectBus ? "button" : "img",
      "aria-label": `Select bus ${bus.id}. Generation ${formatNum(bus.gen, 0)} MW, load ${formatNum(bus.load, 0)} MW.`,
      "aria-pressed": bus.selected ? "true" : "false",
    });
    if (options.onSelectBus) {
      group.setAttribute("tabindex", "0");
      group.addEventListener("click", () => options.onSelectBus(Number(bus.id)));
      group.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          options.onSelectBus(Number(bus.id));
        }
      });
    }
    const circle = svgEl("circle", {
      cx: bus.x,
      cy: bus.y,
      r: bus.r,
      class: bus.hasGen ? "map-bus-circle map-bus-gen" : "map-bus-circle",
    });
    group.appendChild(circle);
    group.appendChild(
      svgEl("text", {
        x: bus.x,
        y: bus.y + 4,
        "text-anchor": "middle",
        class: "map-bus-id",
        text: String(bus.id),
      }),
    );
    if (bus.hasGen) {
      group.appendChild(
        svgEl("text", {
          x: bus.x + 13,
          y: bus.y - 10,
          "text-anchor": "start",
          class: "map-gen-mark",
          text: "G",
        }),
      );
    }
    group.appendChild(
      svgEl("title", {
        text: `Bus ${bus.id}: generation ${formatNum(bus.gen, 0)} MW${
          bus.hasGen ? ` of ${formatNum(bus.pmax, 0)} MW` : ""
        }, load ${formatNum(bus.load, 0)} MW. Tap or press Enter to select.`,
      }),
    );
    svg.appendChild(group);
  }
  clear(container);
  container.appendChild(svg);
  return layout;
}
