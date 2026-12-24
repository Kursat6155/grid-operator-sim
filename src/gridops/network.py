"""Power-flow and dispatch models for the IEEE RTS-24 case.

Contains:
- a small MATPOWER ``.m`` parser,
- a hand-written DC power flow with island support,
- a polar Newton-Raphson AC power flow,
- a linear redispatch and minimum load-shedding LP solved with HiGHS.

All functions accept Python data structures or NumPy arrays and perform no
file access or plotting.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linprog


@dataclass(frozen=True)
class Bus:
    id: int
    type: int
    pd: float
    qd: float
    gs: float
    bs: float
    area: int
    vm: float
    va_deg: float
    base_kv: float
    zone: int
    vmax: float
    vmin: float


@dataclass(frozen=True)
class Generator:
    bus: int
    pg: float
    qg: float
    qmax: float
    qmin: float
    vg: float
    mbase: float
    status: int
    pmax: float
    pmin: float
    cost_c2: float = 0.0
    cost_c1: float = 0.0
    cost_c0: float = 0.0


@dataclass(frozen=True)
class Branch:
    index: int
    fbus: int
    tbus: int
    r: float
    x: float
    b: float
    rate_a: float
    rate_b: float
    rate_c: float
    ratio: float
    angle: float
    status: int
    angmin: float
    angmax: float

    def tap(self) -> float:
        return self.ratio if abs(self.ratio) > 1e-12 else 1.0


@dataclass(frozen=True)
class PowerCase:
    name: str
    base_mva: float
    buses: tuple[Bus, ...]
    generators: tuple[Generator, ...]
    branches: tuple[Branch, ...]
    areas: tuple[tuple[int, int], ...] = ()
    version: str = ""

    def bus_index(self) -> dict[int, int]:
        return {bus.id: idx for idx, bus in enumerate(self.buses)}

    def branch_id_list(self) -> list[int]:
        return [branch.index for branch in self.branches]


def _parse_matrix_rows(block: str) -> list[list[float]]:
    rows: list[list[float]] = []
    for raw in re.split(r"[;\n]", block):
        text = raw.strip()
        if not text:
            continue
        parts = [p for p in re.split(r"[\s,]+", text) if p]
        if not parts:
            continue
        rows.append([float(p) for p in parts])
    return rows


def parse_matpower(text: str) -> PowerCase:
    """Parse the sections of a MATPOWER case file needed by this package."""
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        hash_or_percent = line.find("%")
        if hash_or_percent >= 0:
            line = line[:hash_or_percent]
        if line.strip():
            cleaned_lines.append(line)
    cleaned = "\n".join(cleaned_lines)
    name_match = re.search(r"function\s+\w+\s*=\s*([\w.-]+)", cleaned)
    name = name_match.group(1) if name_match else "case"
    match = re.search(r"mpc\.(\w+)\s*=\s*(\[[^\]]*\]|[^;]*);", cleaned, flags=re.S)
    blocks: dict[str, str] = {}
    for match in re.finditer(r"mpc\.(\w+)\s*=\s*(\[[^\]]*\]|[^;]*);", cleaned, flags=re.S):
        key = match.group(1)
        value = match.group(2).strip()
        if value.startswith("[") and value.endswith("]"):
            blocks[key] = value[1:-1]
        else:
            blocks[key] = value
    base_mva = float(blocks.get("baseMVA", "100.0").strip().strip("'\""))
    version = blocks.get("version", "").strip().strip("'\"")
    bus_rows = _parse_matrix_rows(blocks["bus"])
    buses = tuple(
        Bus(
            id=int(row[0]),
            type=int(row[1]),
            pd=row[2],
            qd=row[3],
            gs=row[4],
            bs=row[5],
            area=int(row[6]),
            vm=row[7],
            va_deg=row[8],
            base_kv=row[9],
            zone=int(row[10]),
            vmax=row[11],
            vmin=row[12],
        )
        for row in bus_rows
    )
    gen_rows = _parse_matrix_rows(blocks["gen"])
    cost_rows = _parse_matrix_rows(blocks.get("gencost", "")) if "gencost" in blocks else []
    generators: list[Generator] = []
    for idx, row in enumerate(gen_rows):
        c2 = c1 = c0 = 0.0
        if idx < len(cost_rows):
            cost = cost_rows[idx]
            if len(cost) >= 7 and int(round(cost[3])) == 3:
                c2, c1, c0 = cost[4], cost[5], cost[6]
            elif len(cost) >= 6 and int(round(cost[3])) == 2:
                c2, c1, c0 = 0.0, cost[4], cost[5]
        generators.append(
            Generator(
                bus=int(row[0]),
                pg=row[1],
                qg=row[2],
                qmax=row[3],
                qmin=row[4],
                vg=row[5],
                mbase=row[6],
                status=int(row[7]),
                pmax=row[8],
                pmin=row[9],
                cost_c2=c2,
                cost_c1=c1,
                cost_c0=c0,
            )
        )
    branch_rows = _parse_matrix_rows(blocks["branch"])
    branches = tuple(
        Branch(
            index=idx,
            fbus=int(row[0]),
            tbus=int(row[1]),
            r=row[2],
            x=row[3],
            b=row[4],
            rate_a=row[5],
            rate_b=row[6],
            rate_c=row[7],
            ratio=row[8],
            angle=row[9],
            status=int(row[10]),
            angmin=row[11],
            angmax=row[12],
        )
        for idx, row in enumerate(branch_rows)
    )
    areas: tuple[tuple[int, int], ...] = ()
    if "areas" in blocks:
        area_rows = _parse_matrix_rows(blocks["areas"])
        areas = tuple((int(r[0]), int(r[1])) for r in area_rows)
    return PowerCase(
        name=name,
        base_mva=base_mva,
        buses=buses,
        generators=tuple(generators),
        branches=branches,
        areas=areas,
        version=version,
    )


def connected_components(n_bus: int, edges: list[tuple[int, int]]) -> list[list[int]]:
    """Return sorted connected components of an undirected graph."""
    adjacency: list[list[int]] = [[] for _ in range(n_bus)]
    for a, b in edges:
        adjacency[a].append(b)
        adjacency[b].append(a)
    seen = [False] * n_bus
    components: list[list[int]] = []
    for start in range(n_bus):
        if seen[start]:
            continue
        stack = [start]
        seen[start] = True
        comp: list[int] = []
        while stack:
            node = stack.pop()
            comp.append(node)
            for nxt in adjacency[node]:
                if not seen[nxt]:
                    seen[nxt] = True
                    stack.append(nxt)
        components.append(sorted(comp))
    components.sort(key=lambda c: c[0])
    return components


def _branch_susceptance(branch: Branch) -> float:
    return 1.0 / (branch.x * branch.tap())


def active_branch_list(
    case: PowerCase, active_branches: list[int] | set[int] | None = None
) -> list[int]:
    """Return active branch positions (indices into ``case.branches``)."""
    if active_branches is None:
        return [i for i, b in enumerate(case.branches) if b.status == 1]
    return sorted(int(i) for i in active_branches)


def build_dc_matrices(case: PowerCase, active_branches: list[int] | None = None) -> dict:
    """Build DC flow, bus susceptance and branch data for active branches."""
    n_bus = len(case.buses)
    bus_idx = case.bus_index()
    active = active_branch_list(case, active_branches)
    nl = len(active)
    f_matrix = np.zeros((nl, n_bus), dtype=float)
    b_bus = np.zeros((n_bus, n_bus), dtype=float)
    susceptances = np.zeros(nl, dtype=float)
    for row, branch_pos in enumerate(active):
        branch = case.branches[branch_pos]
        i = bus_idx[branch.fbus]
        j = bus_idx[branch.tbus]
        b = _branch_susceptance(branch)
        weight = case.base_mva * b
        susceptances[row] = b
        f_matrix[row, i] = weight
        f_matrix[row, j] = -weight
        b_bus[i, i] += weight
        b_bus[j, j] += weight
        b_bus[i, j] -= weight
        b_bus[j, i] -= weight
    return {
        "active_branches": active,
        "f_matrix": f_matrix,
        "b_bus": b_bus,
        "susceptance": susceptances,
    }


@dataclass
class DCFlowResult:
    bus_ids: list[int]
    angles_rad: dict[int, float]
    active_branches: list[int]
    flows_mw: np.ndarray
    components: list[list[int]]
    injections_mw: np.ndarray


def dc_power_flow(
    case: PowerCase,
    injections_mw: np.ndarray | dict[int, float],
    active_branches: list[int] | None = None,
    *,
    balance_tol_mw: float = 1e-4,
) -> DCFlowResult:
    """Solve the DC power flow by hand-written B-matrix per island."""
    n_bus = len(case.buses)
    bus_idx = case.bus_index()
    active = active_branch_list(case, active_branches)
    matrices = build_dc_matrices(case, active)
    b_bus = matrices["b_bus"]
    f_matrix = matrices["f_matrix"]
    if isinstance(injections_mw, dict):
        injection = np.array(
            [float(injections_mw.get(bus.id, 0.0)) for bus in case.buses], dtype=float
        )
    else:
        injection = np.asarray(injections_mw, dtype=float).copy()
    if injection.shape != (n_bus,):
        raise ValueError(f"injections_mw must have shape ({n_bus},)")
    edges = [
        (bus_idx[case.branches[pos].fbus], bus_idx[case.branches[pos].tbus])
        for pos in active
    ]
    components = connected_components(n_bus, edges)
    angles = np.zeros(n_bus, dtype=float)
    for comp in components:
        imbalance = float(injection[comp].sum())
        if abs(imbalance) > balance_tol_mw:
            raise ValueError(
                f"island with buses {[case.buses[i].id for i in comp]} is unbalanced "
                f"by {imbalance:.6g} MW"
            )
        if len(comp) <= 1:
            continue
        reference = comp[0]
        non_ref = [i for i in comp if i != reference]
        b_red = b_bus[np.ix_(non_ref, non_ref)]
        p_red = injection[non_ref]
        try:
            theta_red = np.linalg.solve(b_red, p_red)
        except np.linalg.LinAlgError as exc:  # pragma: no cover - defensive
            raise ValueError(f"singular DC B-matrix in island {comp}") from exc
        angles[non_ref] = theta_red
        angles[reference] = 0.0
    flows = f_matrix @ angles
    return DCFlowResult(
        bus_ids=[bus.id for bus in case.buses],
        angles_rad={bus.id: float(angles[idx]) for idx, bus in enumerate(case.buses)},
        active_branches=active,
        flows_mw=flows,
        components=components,
        injections_mw=injection,
    )


@dataclass
class ACResult:
    bus_ids: list[int]
    vm: np.ndarray
    va_rad: np.ndarray
    converged: bool
    iterations: int
    max_mismatch_pu: float
    p_calc_mw: np.ndarray
    q_calc_mvar: np.ndarray
    p_gen_mw: np.ndarray
    q_gen_mvar: np.ndarray
    branch_flows: list[dict]
    total_loss_mw: float


def _build_ybus(case: PowerCase) -> np.ndarray:
    n_bus = len(case.buses)
    bus_idx = case.bus_index()
    ybus = np.zeros((n_bus, n_bus), dtype=complex)
    for bus in case.buses:
        i = bus_idx[bus.id]
        ybus[i, i] += (bus.gs + 1j * bus.bs) / case.base_mva
    for branch in case.branches:
        if branch.status != 1:
            continue
        i = bus_idx[branch.fbus]
        j = bus_idx[branch.tbus]
        y = 1.0 / (branch.r + 1j * branch.x)
        tap = branch.tap()
        shift = np.deg2rad(branch.angle)
        yff = (y + 1j * branch.b / 2.0) / (tap * tap)
        ytt = y + 1j * branch.b / 2.0
        yft = -y / (tap * np.exp(-1j * shift))
        ytf = -y / (tap * np.exp(1j * shift))
        ybus[i, i] += yff
        ybus[i, j] += yft
        ybus[j, i] += ytf
        ybus[j, j] += ytt
    return ybus


def ac_power_flow(
    case: PowerCase,
    *,
    tol: float = 1e-8,
    max_iter: int = 60,
    flat_start: bool = True,
) -> dict:
    """Solve the AC power flow with a polar Newton-Raphson iteration."""
    n_bus = len(case.buses)
    bus_idx = case.bus_index()
    ybus = _build_ybus(case)
    g_mat = ybus.real
    b_mat = ybus.imag
    active_gens = [gen for gen in case.generators if gen.status == 1]
    p_spec_mw = np.array(
        [sum(g.pg for g in active_gens if g.bus == bus.id) - bus.pd for bus in case.buses],
        dtype=float,
    )
    q_spec_mvar = np.array(
        [sum(g.qg for g in active_gens if g.bus == bus.id) - bus.qd for bus in case.buses],
        dtype=float,
    )
    bus_types = [bus.type for bus in case.buses]
    slack_buses = [i for i, t in enumerate(bus_types) if t == 3]
    if len(slack_buses) != 1:
        raise ValueError("AC power flow expects exactly one slack bus")
    slack = slack_buses[0]
    pv = [i for i, t in enumerate(bus_types) if t == 2]
    pq = [i for i, t in enumerate(bus_types) if t == 1]
    pvpq = pv + pq
    if flat_start:
        vm = np.ones(n_bus, dtype=float)
        va = np.zeros(n_bus, dtype=float)
    else:
        vm = np.array([bus.vm for bus in case.buses], dtype=float)
        va = np.deg2rad(np.array([bus.va_deg for bus in case.buses], dtype=float))
    for idx, bus in enumerate(case.buses):
        if bus.type in (2, 3):
            gen_vg = [g.vg for g in active_gens if g.bus == bus.id and g.vg > 0]
            vm[idx] = float(gen_vg[0]) if gen_vg else (bus.vm if bus.vm > 0 else 1.0)
    va[slack] = np.deg2rad(case.buses[slack].va_deg)
    p_spec = p_spec_mw / case.base_mva
    q_spec = q_spec_mvar / case.base_mva
    converged = False
    iterations = 0
    max_mismatch = np.inf
    for iteration in range(max_iter + 1):
        v_complex = vm * np.exp(1j * va)
        s_calc = v_complex * np.conj(ybus @ v_complex)
        p_calc = s_calc.real
        q_calc = s_calc.imag
        dp = p_spec[pvpq] - p_calc[pvpq]
        dq = q_spec[pq] - q_calc[pq]
        mismatch = np.concatenate([dp, dq])
        max_mismatch = float(np.max(np.abs(mismatch))) if len(mismatch) else 0.0
        if max_mismatch < tol:
            converged = True
            iterations = iteration
            break
        if iteration == max_iter:
            iterations = iteration
            break
        n_pvpq = len(pvpq)
        n_pq = len(pq)
        jac = np.zeros((n_pvpq + n_pq, n_pvpq + n_pq), dtype=float)
        theta = va[:, None] - va[None, :]
        cos_t = np.cos(theta)
        sin_t = np.sin(theta)
        # H = dP/dtheta
        for row, i in enumerate(pvpq):
            for col, j in enumerate(pvpq):
                if i == j:
                    jac[row, col] = -q_calc[i] - b_mat[i, i] * vm[i] ** 2
                else:
                    jac[row, col] = vm[i] * vm[j] * (
                        g_mat[i, j] * sin_t[i, j] - b_mat[i, j] * cos_t[i, j]
                    )
        # N = dP/dV
        for row, i in enumerate(pvpq):
            for col, j in enumerate(pq):
                if i == j:
                    jac[row, n_pvpq + col] = p_calc[i] / vm[i] + g_mat[i, i] * vm[i]
                else:
                    jac[row, n_pvpq + col] = vm[i] * (
                        g_mat[i, j] * cos_t[i, j] + b_mat[i, j] * sin_t[i, j]
                    )
        # M = dQ/dtheta
        for row, i in enumerate(pq):
            for col, j in enumerate(pvpq):
                if i == j:
                    jac[n_pvpq + row, col] = p_calc[i] - g_mat[i, i] * vm[i] ** 2
                else:
                    jac[n_pvpq + row, col] = -vm[i] * vm[j] * (
                        g_mat[i, j] * cos_t[i, j] + b_mat[i, j] * sin_t[i, j]
                    )
        # L = dQ/dV
        for row, i in enumerate(pq):
            for col, j in enumerate(pq):
                if i == j:
                    jac[n_pvpq + row, n_pvpq + col] = q_calc[i] / vm[i] - b_mat[i, i] * vm[i]
                else:
                    jac[n_pvpq + row, n_pvpq + col] = vm[i] * (
                        g_mat[i, j] * sin_t[i, j] - b_mat[i, j] * cos_t[i, j]
                    )
        try:
            delta = np.linalg.solve(jac, mismatch)
        except np.linalg.LinAlgError:
            break
        va[pvpq] += delta[:n_pvpq]
        vm[pq] += delta[n_pvpq:]
        iterations = iteration + 1
    v_complex = vm * np.exp(1j * va)
    s_calc = v_complex * np.conj(ybus @ v_complex)
    p_calc = s_calc.real
    q_calc = s_calc.imag
    p_calc_mw = p_calc * case.base_mva
    q_calc_mvar = q_calc * case.base_mva
    p_gen_mw = p_calc_mw + np.array([bus.pd for bus in case.buses])
    q_gen_mvar = q_calc_mvar + np.array([bus.qd for bus in case.buses])
    branch_flows: list[dict] = []
    total_loss_mw = 0.0
    for branch in case.branches:
        if branch.status != 1:
            continue
        i = bus_idx[branch.fbus]
        j = bus_idx[branch.tbus]
        y = 1.0 / (branch.r + 1j * branch.x)
        tap = branch.tap()
        shift = np.deg2rad(branch.angle)
        yff = (y + 1j * branch.b / 2.0) / (tap * tap)
        ytt = y + 1j * branch.b / 2.0
        yft = -y / (tap * np.exp(-1j * shift))
        ytf = -y / (tap * np.exp(1j * shift))
        vf = v_complex[i]
        vt = v_complex[j]
        sf = vf * np.conj(yff * vf + yft * vt) * case.base_mva
        st = vt * np.conj(ytf * vf + ytt * vt) * case.base_mva
        p_loss = float(sf.real + st.real)
        total_loss_mw += p_loss
        branch_flows.append(
            {
                "branch_index": branch.index,
                "fbus": branch.fbus,
                "tbus": branch.tbus,
                "p_from_mw": float(sf.real),
                "q_from_mvar": float(sf.imag),
                "p_to_mw": float(st.real),
                "q_to_mvar": float(st.imag),
                "p_loss_mw": p_loss,
            }
        )
    return {
        "bus_ids": [bus.id for bus in case.buses],
        "vm": vm,
        "va_rad": va,
        "converged": converged,
        "iterations": iterations,
        "max_mismatch_pu": max_mismatch,
        "p_calc_mw": p_calc_mw,
        "q_calc_mvar": q_calc_mvar,
        "p_gen_mw": p_gen_mw,
        "q_gen_mvar": q_gen_mvar,
        "branch_flows": branch_flows,
        "total_loss_mw": float(total_loss_mw),
    }


def dispatch_lp(
    case: PowerCase,
    *,
    load_scale: float = 1.0,
    active_branches: list[int] | None = None,
    line_rating: str = "rate_a",
    vom_usd_per_mwh: float = 10000.0,
) -> dict:
    """Linear redispatch and minimum load-shedding LP solved with HiGHS.

    The quadratic generation cost term is ignored; the linear marginal cost
    coefficient ``c1`` is used. Load shedding carries a value of lost load
    above every marginal cost, so the LP minimises shed energy first and
    redispatch cost second. Bus shunt elements are ignored in the DC balance.
    """
    n_bus = len(case.buses)
    bus_idx = case.bus_index()
    active = active_branch_list(case, active_branches)
    matrices = build_dc_matrices(case, active)
    branch_list = [case.branches[pos] for pos in active]
    rating_map = {
        "rate_a": [b.rate_a for b in branch_list],
        "rate_b": [b.rate_b for b in branch_list],
        "rate_c": [b.rate_c for b in branch_list],
    }
    if line_rating not in rating_map:
        raise ValueError(f"unknown line_rating {line_rating!r}")
    ratings = np.array(rating_map[line_rating], dtype=float)
    active_gen_positions = [i for i, g in enumerate(case.generators) if g.status == 1]
    n_gen = len(active_gen_positions)
    load_mw = np.array([bus.pd for bus in case.buses], dtype=float) * load_scale
    total_load = float(load_mw.sum())
    reference = 0
    slack_candidates = [i for i, b in enumerate(case.buses) if b.type == 3]
    if slack_candidates:
        reference = slack_candidates[0]
    non_ref = [i for i in range(n_bus) if i != reference]
    n_theta = n_bus - 1
    # variable order: Pg (n_gen), shed (n_bus), theta non-ref (n_theta)
    n_var = n_gen + n_bus + n_theta
    c_obj = np.zeros(n_var, dtype=float)
    bounds: list[tuple[float | None, float | None]] = []
    for pos in active_gen_positions:
        gen = case.generators[pos]
        c_obj[len(bounds)] = gen.cost_c1
        bounds.append((gen.pmin, gen.pmax))
    for i in range(n_bus):
        c_obj[len(bounds)] = vom_usd_per_mwh
        bounds.append((0.0, load_mw[i]))
    for _ in range(n_theta):
        bounds.append((None, None))
    # equality constraints
    eq_rows: list[np.ndarray] = []
    eq_rhs: list[float] = []
    # total active power balance
    row = np.zeros(n_var, dtype=float)
    row[:n_gen] = 1.0
    row[n_gen : n_gen + n_bus] = 1.0
    eq_rows.append(row)
    eq_rhs.append(total_load)
    # non-reference bus flow balance: g_i + shed_i - B_sub theta = load_i
    b_mat = matrices["b_bus"]
    b_sub = b_mat[np.ix_(non_ref, non_ref)]
    gen_bus_indices = np.array(
        [bus_idx[case.generators[pos].bus] for pos in active_gen_positions], dtype=int
    )
    for row_idx, bus_i in enumerate(non_ref):
        row = np.zeros(n_var, dtype=float)
        for gen_pos, bus_pos in enumerate(gen_bus_indices):
            if bus_pos == bus_i:
                row[gen_pos] = 1.0
        row[n_gen + bus_i] = 1.0
        row[n_gen + n_bus :] = -b_sub[row_idx, :]
        eq_rows.append(row)
        eq_rhs.append(load_mw[bus_i])
    a_eq = np.vstack(eq_rows) if eq_rows else None
    b_eq = np.array(eq_rhs, dtype=float) if eq_rhs else None
    # inequality line limits
    f_sub = matrices["f_matrix"][:, non_ref]
    ub_rows: list[np.ndarray] = []
    ub_rhs: list[float] = []
    for branch_row in range(len(active)):
        rating = ratings[branch_row]
        if rating <= 0 or not np.isfinite(rating):
            continue
        row = np.zeros(n_var, dtype=float)
        row[n_gen + n_bus :] = f_sub[branch_row, :]
        ub_rows.append(row)
        ub_rhs.append(rating)
        ub_rows.append(-row)
        ub_rhs.append(rating)
    a_ub = np.vstack(ub_rows) if ub_rows else None
    b_ub = np.array(ub_rhs, dtype=float) if ub_rhs else None
    result = linprog(
        c_obj,
        A_ub=a_ub,
        b_ub=b_ub,
        A_eq=a_eq,
        b_eq=b_eq,
        bounds=bounds,
        method="highs",
    )
    if not result.success:
        raise RuntimeError(f"dispatch LP failed: {result.message}")
    x = result.x
    pg = x[:n_gen]
    shed = x[n_gen : n_gen + n_bus]
    theta_nonref = x[n_gen + n_bus :]
    theta = np.zeros(n_bus, dtype=float)
    theta[non_ref] = theta_nonref
    flows = matrices["f_matrix"] @ theta
    generators_out = []
    for k, pos in enumerate(active_gen_positions):
        gen = case.generators[pos]
        generators_out.append(
            {
                "generator_index": pos,
                "bus": gen.bus,
                "pg_mw": float(pg[k]),
                "pmin_mw": gen.pmin,
                "pmax_mw": gen.pmax,
                "cost_c1": gen.cost_c1,
            }
        )
    linear_cost = float(np.dot([g.cost_c1 for g in case.generators if g.status == 1], pg))
    constant_cost = float(sum(g.cost_c0 for g in case.generators if g.status == 1))
    return {
        "success": True,
        "load_scale": load_scale,
        "line_rating": line_rating,
        "total_load_mw": total_load,
        "total_shed_mw": float(shed.sum()),
        "shed_by_bus": {
            case.buses[i].id: float(shed[i]) for i in range(n_bus) if shed[i] > 1e-7
        },
        "generators": generators_out,
        "generation_by_bus_mw": {
            case.buses[i].id: float(
                sum(pg[k] for k, pos in enumerate(active_gen_positions) if gen_bus_indices[k] == i)
            )
            for i in range(n_bus)
        },
        "bus_angles_rad": {case.buses[i].id: float(theta[i]) for i in range(n_bus)},
        "active_branches": active,
        "branch_flows_mw": [float(v) for v in flows],
        "linear_generation_cost": linear_cost,
        "constant_cost_offset": constant_cost,
        "objective": float(result.fun),
        "solver": "highs",
    }


def branch_rating_map(case: PowerCase, active_branches: list[int] | None = None) -> dict[int, dict]:
    """Return rating dictionaries keyed by branch position."""
    active = active_branch_list(case, active_branches)
    return {
        pos: {
            "continuous": case.branches[pos].rate_a,
            "long_time_emergency": case.branches[pos].rate_b,
            "short_time_emergency": case.branches[pos].rate_c,
        }
        for pos in active
    }
