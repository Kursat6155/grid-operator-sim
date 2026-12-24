// DC power flow on the IEEE RTS-24 network data, ported from the Python package.
// Pure functions, no DOM or file access.

export function connectedComponents(nBus, edges) {
  const adjacency = Array.from({ length: nBus }, () => []);
  for (const [a, b] of edges) {
    adjacency[a].push(b);
    adjacency[b].push(a);
  }
  const seen = new Array(nBus).fill(false);
  const components = [];
  for (let start = 0; start < nBus; start += 1) {
    if (seen[start]) continue;
    const stack = [start];
    seen[start] = true;
    const comp = [];
    while (stack.length > 0) {
      const node = stack.pop();
      comp.push(node);
      for (const next of adjacency[node]) {
        if (!seen[next]) {
          seen[next] = true;
          stack.push(next);
        }
      }
    }
    comp.sort((a, b) => a - b);
    components.push(comp);
  }
  components.sort((a, b) => a[0] - b[0]);
  return components;
}

function caseOf(network) {
  return network.case ? network.case : network;
}

export function busIndexMap(network) {
  const networkCase = caseOf(network);
  const map = new Map();
  networkCase.buses.forEach((bus, index) => map.set(bus.id, index));
  return map;
}

function branchTap(branch) {
  return Math.abs(branch.ratio) > 1e-12 ? branch.ratio : 1.0;
}

export function activeBranchList(network, activeBranches = null) {
  const networkCase = caseOf(network);
  if (activeBranches === null || activeBranches === undefined) {
    const active = [];
    networkCase.branches.forEach((branch, index) => {
      if (branch.status === 1) active.push(index);
    });
    return active;
  }
  return [...activeBranches].map((value) => Number(value)).sort((a, b) => a - b);
}

export function buildDcMatrices(network, activeBranches = null) {
  const networkCase = caseOf(network);
  const nBus = networkCase.buses.length;
  const busIdx = busIndexMap(network);
  const active = activeBranchList(network, activeBranches);
  const nl = active.length;
  const fMatrix = Array.from({ length: nl }, () => new Float64Array(nBus));
  const bBus = Array.from({ length: nBus }, () => new Float64Array(nBus));
  const susceptances = new Float64Array(nl);
  active.forEach((branchPos, row) => {
    const branch = networkCase.branches[branchPos];
    const i = busIdx.get(branch.fbus);
    const j = busIdx.get(branch.tbus);
    const b = 1.0 / (branch.x * branchTap(branch));
    const weight = networkCase.base_mva * b;
    susceptances[row] = b;
    fMatrix[row][i] = weight;
    fMatrix[row][j] = -weight;
    bBus[i][i] += weight;
    bBus[j][j] += weight;
    bBus[i][j] -= weight;
    bBus[j][i] -= weight;
  });
  return { active_branches: active, f_matrix: fMatrix, b_bus: bBus, susceptance: susceptances };
}

export function solveLinear(matrix, rhs) {
  const n = rhs.length;
  if (n === 0) return [];
  const a = matrix.map((row, i) => {
    const copy = Array.from(row, Number);
    copy.push(Number(rhs[i]));
    return copy;
  });
  for (let col = 0; col < n; col += 1) {
    let pivot = col;
    let best = Math.abs(a[col][col]);
    for (let row = col + 1; row < n; row += 1) {
      const value = Math.abs(a[row][col]);
      if (value > best) {
        best = value;
        pivot = row;
      }
    }
    if (best < 1e-14) throw new Error("singular DC B-matrix");
    if (pivot !== col) {
      const tmp = a[col];
      a[col] = a[pivot];
      a[pivot] = tmp;
    }
    const pivotValue = a[col][col];
    for (let row = col + 1; row < n; row += 1) {
      const factor = a[row][col] / pivotValue;
      if (factor === 0) continue;
      a[row][col] = 0;
      for (let k = col + 1; k <= n; k += 1) {
        a[row][k] -= factor * a[col][k];
      }
    }
  }
  const x = new Array(n).fill(0.0);
  for (let row = n - 1; row >= 0; row -= 1) {
    let sum = a[row][n];
    for (let k = row + 1; k < n; k += 1) sum -= a[row][k] * x[k];
    x[row] = sum / a[row][row];
  }
  return x;
}

export function dcPowerFlow(network, injectionsMw, activeBranches = null, balanceTolMw = 1e-4) {
  const networkCase = caseOf(network);
  const nBus = networkCase.buses.length;
  const busIdx = busIndexMap(network);
  const active = activeBranchList(network, activeBranches);
  const matrices = buildDcMatrices(network, active);
  const bBus = matrices.b_bus;
  const fMatrix = matrices.f_matrix;
  let injection;
  if (Array.isArray(injectionsMw) || ArrayBuffer.isView(injectionsMw)) {
    injection = Array.from(injectionsMw, Number);
  } else {
    injection = networkCase.buses.map((bus) => Number(injectionsMw[bus.id] ?? injectionsMw[String(bus.id)] ?? 0.0));
  }
  if (injection.length !== nBus) {
    throw new Error(`injections_mw must have shape (${nBus},)`);
  }
  const edges = active.map((pos) => [
    busIdx.get(networkCase.branches[pos].fbus),
    busIdx.get(networkCase.branches[pos].tbus),
  ]);
  const components = connectedComponents(nBus, edges);
  const angles = new Array(nBus).fill(0.0);
  for (const comp of components) {
    let imbalance = 0.0;
    for (const idx of comp) imbalance += injection[idx];
    if (Math.abs(imbalance) > balanceTolMw) {
      const ids = comp.map((idx) => networkCase.buses[idx].id);
      throw new Error(
        `island with buses [${ids.join(", ")}] is unbalanced by ${imbalance.toFixed(6)} MW`,
      );
    }
    if (comp.length <= 1) continue;
    const reference = comp[0];
    const nonRef = comp.filter((idx) => idx !== reference);
    const bReduced = nonRef.map((row) => nonRef.map((col) => bBus[row][col]));
    const pReduced = nonRef.map((idx) => injection[idx]);
    const theta = solveLinear(bReduced, pReduced);
    nonRef.forEach((idx, k) => {
      angles[idx] = theta[k];
    });
    angles[reference] = 0.0;
  }
  const flows = new Array(active.length).fill(0.0);
  for (let row = 0; row < active.length; row += 1) {
    let flow = 0.0;
    for (let col = 0; col < nBus; col += 1) flow += fMatrix[row][col] * angles[col];
    flows[row] = flow;
  }
  const anglesByBus = {};
  networkCase.buses.forEach((bus, idx) => {
    anglesByBus[String(bus.id)] = angles[idx];
  });
  return {
    bus_ids: networkCase.buses.map((bus) => bus.id),
    angles_rad: angles,
    angles_by_bus: anglesByBus,
    active_branches: active,
    flows_mw: flows,
    components,
    injections_mw: injection,
  };
}

export function branchRatingMap(network, activeBranches = null) {
  const networkCase = caseOf(network);
  const active = activeBranchList(network, activeBranches);
  const out = {};
  for (const pos of active) {
    const branch = networkCase.branches[pos];
    out[pos] = {
      continuous: branch.rate_a,
      long_time_emergency: branch.rate_b,
      short_time_emergency: branch.rate_c,
    };
  }
  return out;
}
