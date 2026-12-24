"""Operator policies and dispatch LPs for the RTS-24 discrete-event model.

Policies:
- ``O0``: merit-order economic dispatch with no line limits and no reaction
  after line outages; cascades run their course.
- ``O1``: linear dispatch within continuous line ratings, with a ramp-limited
  corrective LP after a branch trip.
- ``O2``: preventive dispatch that also keeps N-1 post-contingency flows
  at or below long-time emergency ratings using line outage distribution
  factors, plus the same corrective step. The N-1 rows are soft with a slack
  penalty well below the value of lost load so that O2 does not shed
  base-case customers solely to satisfy N-1.

The base LP sheds load at a value of lost load of 10,000 USD/MWh; soft N-1
violations carry a penalty of 1,000 USD/MWh. Generator lower bounds are set
to zero in the operating model because unit commitment is not represented;
available units may be off.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linprog

from .network import Branch, PowerCase

VOLL_USD_PER_MWH = 10000.0
N1_SLACK_PENALTY_USD_PER_MWH = 1000.0
DEFAULT_RAMP_FRACTION_PER_HOUR = 0.5


class CorrectiveInfeasible(RuntimeError):
    """The ramp-limited corrective LP cannot meet line limits in time."""


@dataclass(frozen=True)
class FleetUnit:
    """One individual generating unit mapped from a MATPOWER generator row."""

    index: int
    capacity_mw: float
    bus: int
    gen_position: int
    cost_c1: float
    cost_c0: float
    mttf_h: float
    mttr_h: float

    @property
    def forced_outage_rate(self) -> float:
        return self.mttr_h / (self.mttf_h + self.mttr_h)


def build_unit_fleet(case: PowerCase, unit_groups: list[dict]) -> list[FleetUnit]:
    """Map RTS unit groups to individual MATPOWER generator rows.

    Groups are matched by capacity to non-zero generator rows in file order.
    """
    used: set[int] = set()
    fleet: list[FleetUnit] = []
    for group in unit_groups:
        capacity = float(group["capacity_mw"])
        matches = [
            pos
            for pos, gen in enumerate(case.generators)
            if gen.status == 1
            and abs(gen.pmax - capacity) < 1e-9
            and pos not in used
        ]
        count = int(group["count"])
        if len(matches) < count:
            raise ValueError(
                f"not enough {capacity} MW generators: need {count}, found {len(matches)}"
            )
        for pos in matches[:count]:
            used.add(pos)
            gen = case.generators[pos]
            fleet.append(
                FleetUnit(
                    index=len(fleet),
                    capacity_mw=capacity,
                    bus=gen.bus,
                    gen_position=pos,
                    cost_c1=gen.cost_c1,
                    cost_c0=gen.cost_c0,
                    mttf_h=float(group["mttf_h"]),
                    mttr_h=float(group["mttr_h"]),
                )
            )
    if len(fleet) != sum(int(group["count"]) for group in unit_groups):
        raise ValueError("fleet size does not match unit groups")
    return fleet


@dataclass
class TopologyCache:
    """Cached graph, DC flow matrices and LODF data for one branch topology."""

    active: tuple[int, ...]
    active_mask: int
    components: list[list[int]]
    ref_buses: list[int]
    nonref_indices: list[int]
    theta_inverse: list[np.ndarray]
    f_active: np.ndarray
    ptdf: np.ndarray | None = None
    lodf: np.ndarray | None = None
    islanding: np.ndarray | None = None


def _branch_flow_row(branch: Branch, base_mva: float) -> tuple[int, int, float]:
    bus_f = branch.fbus
    bus_t = branch.tbus
    tap = branch.ratio if abs(branch.ratio) > 1e-12 else 1.0
    b = 1.0 / (branch.x * tap)
    return bus_f, bus_t, base_mva * b


class OperatorModel:
    """Network and dispatch helpers with state caches for one RTS case."""

    def __init__(
        self,
        case: PowerCase,
        fleet: list[FleetUnit],
        *,
        vom_usd_per_mwh: float = VOLL_USD_PER_MWH,
        ramp_fraction_per_hour: float = DEFAULT_RAMP_FRACTION_PER_HOUR,
        n1_slack_penalty_usd_per_mwh: float = N1_SLACK_PENALTY_USD_PER_MWH,
    ) -> None:
        self.case = case
        self.fleet = fleet
        self.vom = float(vom_usd_per_mwh)
        self.ramp_fraction = float(ramp_fraction_per_hour)
        self.n1_penalty = float(n1_slack_penalty_usd_per_mwh)
        self.bus_ids = [bus.id for bus in case.buses]
        self.bus_idx = case.bus_index()
        self.n_bus = len(case.buses)
        self.n_branch = len(case.branches)
        self.n_unit = len(fleet)
        self.bus_pd = np.array([bus.pd for bus in case.buses], dtype=float)
        self.total_pd = float(self.bus_pd.sum())
        self.rate_a = np.array([b.rate_a for b in case.branches], dtype=float)
        self.rate_b = np.array([b.rate_b for b in case.branches], dtype=float)
        self.rate_c = np.array([b.rate_c for b in case.branches], dtype=float)
        self.branch_fbus = np.array([self.bus_idx[b.fbus] for b in case.branches])
        self.branch_tbus = np.array([self.bus_idx[b.tbus] for b in case.branches])
        self.unit_bus_idx = np.array(
            [self.bus_idx[unit.bus] for unit in fleet], dtype=int
        )
        self.unit_capacity = np.array([u.capacity_mw for u in fleet], dtype=float)
        self.unit_cost = np.array([u.cost_c1 for u in fleet], dtype=float)
        self._merit_order = sorted(
            range(self.n_unit),
            key=lambda i: (self.unit_cost[i], -self.unit_capacity[i], i),
        )
        self._topology_cache: dict[int, TopologyCache] = {}
        self._dispatch_cache: dict[tuple, dict] = {}
        self._intact_preventive_pairs: set[tuple[int, int]] | None = None
        self._all_branch_mask = 0
        for idx, branch in enumerate(case.branches):
            if branch.status == 1:
                self._all_branch_mask |= 1 << idx
        self.n_dispatch_lp = 0
        self.n_cache_hits = 0
        self._ptdf_base: np.ndarray | None = None
        self._lodf_base: np.ndarray | None = None
        self._island_base: np.ndarray | None = None

    # ------------------------------------------------------------------
    # Topology helpers
    # ------------------------------------------------------------------
    def _bus_injection_from_flow_row(self, branch: Branch) -> np.ndarray:
        f_bus = self.bus_idx[branch.fbus]
        t_bus = self.bus_idx[branch.tbus]
        tap = branch.ratio if abs(branch.ratio) > 1e-12 else 1.0
        weight = self.case.base_mva / (branch.x * tap)
        row = np.zeros(self.n_bus, dtype=float)
        row[f_bus] += weight
        row[t_bus] -= weight
        return row

    def topology(self, active_branches: tuple[int, ...] | list[int] | set[int]) -> TopologyCache:
        active = tuple(sorted(int(i) for i in active_branches))
        mask = 0
        for pos in active:
            mask |= 1 << pos
        cached = self._topology_cache.get(mask)
        if cached is not None:
            return cached
        # Connected components with a simple graph search on active branches.
        adjacency: list[list[int]] = [[] for _ in range(self.n_bus)]
        for pos in active:
            f_idx = int(self.branch_fbus[pos])
            t_idx = int(self.branch_tbus[pos])
            adjacency[f_idx].append(t_idx)
            adjacency[t_idx].append(f_idx)
        seen = [False] * self.n_bus
        components: list[list[int]] = []
        for start in range(self.n_bus):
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
        ref_buses = [comp[0] for comp in components]
        nonref: list[int] = []
        for comp in components:
            nonref.extend([i for i in comp if i != comp[0]])
        f_active = np.zeros((len(active), self.n_bus), dtype=float)
        for row_idx, pos in enumerate(active):
            branch = self.case.branches[pos]
            f_bus = self.bus_idx[branch.fbus]
            t_bus = self.bus_idx[branch.tbus]
            tap = branch.ratio if abs(branch.ratio) > 1e-12 else 1.0
            weight = self.case.base_mva / (branch.x * tap)
            f_active[row_idx, f_bus] = weight
            f_active[row_idx, t_bus] = -weight
        theta_inverse: list[np.ndarray] = []
        for comp in components:
            if len(comp) <= 1:
                theta_inverse.append(np.zeros((0, 0), dtype=float))
                continue
            ref = comp[0]
            others = [i for i in comp if i != ref]
            b_red = np.zeros((len(others), len(others)), dtype=float)
            for row_idx, pos in enumerate(active):
                branch = self.case.branches[pos]
                f_bus = self.bus_idx[branch.fbus]
                t_bus = self.bus_idx[branch.tbus]
                if f_bus not in comp:
                    continue
                tap = branch.ratio if abs(branch.ratio) > 1e-12 else 1.0
                weight = self.case.base_mva / (branch.x * tap)
                if f_bus in others and t_bus in others:
                    a = others.index(f_bus)
                    b = others.index(t_bus)
                    b_red[a, a] += weight
                    b_red[b, b] += weight
                    b_red[a, b] -= weight
                    b_red[b, a] -= weight
                elif f_bus == ref and t_bus in others:
                    b = others.index(t_bus)
                    b_red[b, b] += weight
                elif t_bus == ref and f_bus in others:
                    a = others.index(f_bus)
                    b_red[a, a] += weight
            theta_inverse.append(np.linalg.inv(b_red))
        data = TopologyCache(
            active=active,
            active_mask=mask,
            components=components,
            ref_buses=ref_buses,
            nonref_indices=nonref,
            theta_inverse=theta_inverse,
            f_active=f_active,
        )
        self._topology_cache[mask] = data
        return data

    def flows(self, active_branches, injections: np.ndarray) -> tuple[np.ndarray, TopologyCache]:
        """Return flows on active branches and the topology cache."""
        topo = self.topology(active_branches)
        inj = np.asarray(injections, dtype=float)
        if inj.shape != (self.n_bus,):
            raise ValueError("injection vector has wrong length")
        theta = np.zeros(self.n_bus, dtype=float)
        for comp, ref, inv in zip(topo.components, topo.ref_buses, topo.theta_inverse):
            if len(comp) <= 1:
                continue
            others = [i for i in comp if i != ref]
            imbalance = float(inj[comp].sum())
            if abs(imbalance) > 1e-3:
                raise ValueError(f"unbalanced island {comp}: {imbalance:.6g} MW")
            theta[others] = inv @ inj[others]
        flows = topo.f_active @ theta
        return flows, topo

    def bus_injections(
        self,
        pg_by_unit: np.ndarray,
        served_load_by_bus: np.ndarray,
    ) -> np.ndarray:
        injections = -np.asarray(served_load_by_bus, dtype=float).copy()
        for idx in range(self.n_unit):
            amount = float(pg_by_unit[idx])
            if amount:
                injections[int(self.unit_bus_idx[idx])] += amount
        return injections

    def load_by_bus(self, load_mw: float) -> np.ndarray:
        return self.bus_pd * (float(load_mw) / self.total_pd)

    def ptdf_lodf(
        self, active_branches=None
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, TopologyCache]:
        """Return PTDF, LODF and islanding flags for an active topology."""
        topo = self.topology(
            [i for i, b in enumerate(self.case.branches) if b.status == 1]
            if active_branches is None
            else active_branches
        )
        if topo.ptdf is not None and topo.lodf is not None and topo.islanding is not None:
            return topo.ptdf, topo.lodf, topo.islanding, topo
        n_active = len(topo.active)
        ptdf = np.zeros((n_active, self.n_bus), dtype=float)
        counter = 0
        for comp, ref, inv in zip(topo.components, topo.ref_buses, topo.theta_inverse):
            if len(comp) <= 1:
                continue
            others = [i for i in comp if i != ref]
            # Flow response to a unit injection at each non-reference bus in this island.
            h_comp = topo.f_active[:, others] @ inv
            for col, bus_idx in enumerate(others):
                ptdf[:, bus_idx] = h_comp[:, col]
            counter += 1
        lodf = np.zeros((n_active, n_active), dtype=float)
        islanding = np.zeros(n_active, dtype=bool)
        for k, pos_k in enumerate(topo.active):
            f_idx = int(self.branch_fbus[pos_k])
            t_idx = int(self.branch_tbus[pos_k])
            denom = 1.0 - (ptdf[k, f_idx] - ptdf[k, t_idx])
            if abs(denom) < 1e-8:
                islanding[k] = True
                continue
            for monitor in range(n_active):
                if monitor == k:
                    continue
                lodf[monitor, k] = (
                    ptdf[monitor, f_idx] - ptdf[monitor, t_idx]
                ) / denom
        topo.ptdf = ptdf
        topo.lodf = lodf
        topo.islanding = islanding
        return ptdf, lodf, islanding, topo

    # ------------------------------------------------------------------
    # Merit-order dispatch (O0 and fast path)
    # ------------------------------------------------------------------
    def merit_order_dispatch(
        self,
        available_mask: int,
        load_mw: float,
    ) -> dict:
        load_by_bus = self.load_by_bus(load_mw)
        pg = np.zeros(self.n_unit, dtype=float)
        remaining = float(load_mw)
        for unit_idx in self._merit_order:
            if not (available_mask >> unit_idx) & 1:
                continue
            capacity = float(self.unit_capacity[unit_idx])
            if remaining <= 1e-12:
                break
            take = min(remaining, capacity)
            pg[unit_idx] = take
            remaining -= take
        total_gen = float(pg.sum())
        if total_gen + 1e-9 < load_mw:
            served_fraction = total_gen / load_mw if load_mw > 0 else 0.0
            served_load = load_by_bus * served_fraction
        else:
            served_load = load_by_bus.copy()
        gen_by_bus = np.zeros(self.n_bus, dtype=float)
        for unit_idx in range(self.n_unit):
            gen_by_bus[int(self.unit_bus_idx[unit_idx])] += pg[unit_idx]
        shed_by_bus = load_by_bus - served_load
        linear_cost = float(np.dot(self.unit_cost, pg))
        return {
            "policy": "O0",
            "pg_by_unit": pg,
            "gen_by_bus": gen_by_bus,
            "served_load_by_bus": served_load,
            "shed_by_bus": shed_by_bus,
            "total_shed_mw": float(shed_by_bus.sum()),
            "linear_generation_cost": linear_cost,
            "objective": linear_cost + self.vom * float(shed_by_bus.sum()),
        }

    def balance_islands(
        self,
        active_branches,
        pg_by_unit: np.ndarray,
        served_load_by_bus: np.ndarray,
        original_load_by_bus: np.ndarray,
    ) -> dict:
        topo = self.topology(active_branches)
        pg = np.asarray(pg_by_unit, dtype=float).copy()
        served = np.asarray(served_load_by_bus, dtype=float).copy()
        original = np.asarray(original_load_by_bus, dtype=float)
        tolerance = 1e-6
        gen_tripped = 0.0
        for comp in topo.components:
            comp_idx = np.array(comp, dtype=int)
            comp_set = set(comp)
            total_gen = float(
                sum(
                    pg[i]
                    for i in range(self.n_unit)
                    if int(self.unit_bus_idx[i]) in comp_set
                )
            )
            total_load = float(served[comp_idx].sum())
            if total_load <= 0.0 and total_gen <= 0.0:
                continue
            if total_load > total_gen + tolerance:
                factor = total_gen / total_load if total_load > 0 else 0.0
                served[comp_idx] *= factor
            elif total_gen > total_load + tolerance:
                factor = total_load / total_gen if total_gen > 0 else 0.0
                for i in range(self.n_unit):
                    if int(self.unit_bus_idx[i]) in comp_set:
                        pg[i] *= factor
                gen_tripped += total_gen - total_load
            else:
                if total_load > 0.0 and abs(total_load - total_gen) > 0.0:
                    served[comp_idx] *= total_gen / total_load
        gen_by_bus = np.zeros(self.n_bus, dtype=float)
        for i in range(self.n_unit):
            gen_by_bus[int(self.unit_bus_idx[i])] += pg[i]
        shed_by_bus = original - served
        linear_cost = float(np.dot(self.unit_cost, pg))
        return {
            "pg_by_unit": pg,
            "gen_by_bus": gen_by_bus,
            "served_load_by_bus": served,
            "shed_by_bus": shed_by_bus,
            "total_shed_mw": float(shed_by_bus.sum()),
            "generation_tripped_mw": float(gen_tripped),
            "linear_generation_cost": linear_cost,
            "objective": linear_cost + self.vom * float(shed_by_bus.sum()),
        }

    # ------------------------------------------------------------------
    # Linear dispatch LP
    # ------------------------------------------------------------------
    def _solve_lp(
        self,
        *,
        active_branches: tuple[int, ...],
        available_mask: int,
        load_by_bus: np.ndarray,
        preventive: bool,
        preventive_rate: str,
        preventive_pairs: set[tuple[int, int]] | None,
        ramp_pg: np.ndarray | None,
        ramp_lo: np.ndarray | None,
        ramp_hi: np.ndarray | None,
        line_limits_mw: np.ndarray | None = None,
    ) -> tuple[dict, list[tuple[int, int]]]:
        topo = self.topology(active_branches)
        active_units = [
            i for i in range(self.n_unit) if (available_mask >> i) & 1
        ]
        n_avail = len(active_units)
        n_shed = self.n_bus
        nonref = topo.nonref_indices
        n_theta = len(nonref)
        valid_pairs: list[tuple[int, int]] = []
        ptdf = lodf = islanding = None
        if preventive and preventive_pairs:
            ptdf, lodf, islanding, _ = self.ptdf_lodf(topo.active)
            for monitor, outage in sorted(preventive_pairs):
                if monitor == outage or islanding[outage]:
                    continue
                valid_pairs.append((int(monitor), int(outage)))
        n_slack = 2 * len(valid_pairs)
        n_var = n_avail + n_shed + n_theta + n_slack
        # Flow matrix over theta variables (active branches only).
        f_theta = topo.f_active[:, nonref] if n_theta else np.zeros((len(topo.active), 0))
        # Bus susceptance matrix.
        b_bus = np.zeros((self.n_bus, self.n_bus), dtype=float)
        for pos in topo.active:
            row = self._bus_injection_from_flow_row(self.case.branches[pos])
            f_bus = self.bus_idx[self.case.branches[pos].fbus]
            t_bus = self.bus_idx[self.case.branches[pos].tbus]
            b_bus[f_bus, :] += row
            b_bus[t_bus, :] -= row
        b_theta = b_bus[:, nonref] if n_theta else np.zeros((self.n_bus, 0))
        # Equality: generation + shed - B theta = load at every bus.
        a_eq = np.zeros((self.n_bus, n_var), dtype=float)
        unit_bus_local = np.array([self.unit_bus_idx[i] for i in active_units], dtype=int)
        for col, bus_i in enumerate(unit_bus_local):
            a_eq[bus_i, col] += 1.0
        for bus_i in range(self.n_bus):
            a_eq[bus_i, n_avail + bus_i] = 1.0
        if n_theta:
            a_eq[:, n_avail + n_shed : n_avail + n_shed + n_theta] = -b_theta
        b_eq = np.asarray(load_by_bus, dtype=float)
        # Bounds and objective.
        c = np.zeros(n_var, dtype=float)
        bounds: list[tuple[float | None, float | None]] = []
        for local, unit_idx in enumerate(active_units):
            c[local] = self.unit_cost[unit_idx]
            capacity = self.unit_capacity[unit_idx]
            lower = 0.0
            upper = capacity
            if ramp_pg is not None and ramp_lo is not None and ramp_hi is not None:
                lower = max(0.0, float(ramp_lo[unit_idx]))
                upper = min(capacity, float(ramp_hi[unit_idx]))
                if lower > upper:
                    lower = upper = min(max(float(ramp_pg[unit_idx]), 0.0), capacity)
            bounds.append((lower, upper))
        for bus_i in range(self.n_bus):
            c[n_avail + bus_i] = self.vom
            bounds.append((0.0, float(b_eq[bus_i])))
        for _ in range(n_theta):
            bounds.append((None, None))
        slack_offset = n_avail + n_shed + n_theta
        if n_slack:
            for idx in range(n_slack):
                c[slack_offset + idx] = self.n1_penalty
                bounds.append((0.0, None))
        # Base line limits at rate_a unless a corrective step relaxes
        # selected branches to rate_b.
        if line_limits_mw is None:
            limits_active = self.rate_a[np.array(topo.active, dtype=int)]
        else:
            limits_active = np.asarray(line_limits_mw, dtype=float)
            if limits_active.shape != (len(topo.active),):
                raise ValueError("line_limits_mw has wrong length")
        ub_rows: list[np.ndarray] = []
        ub_rhs: list[float] = []
        if len(topo.active) and n_theta:
            for row_idx in range(len(topo.active)):
                row = np.zeros(n_var, dtype=float)
                row[n_avail + n_shed : n_avail + n_shed + n_theta] = f_theta[row_idx]
                ub_rows.append(row)
                ub_rhs.append(float(limits_active[row_idx]))
                ub_rows.append(-row)
                ub_rhs.append(float(limits_active[row_idx]))
        # Soft preventive N-1 rows using LODF: post-contingency flow above
        # the limit is paid at the slack penalty instead of shedding load.
        if valid_pairs and lodf is not None and ptdf is not None:
            rate_b_active = (
                self.rate_b[np.array(topo.active, dtype=int)]
                if preventive_rate == "rate_b"
                else limits_active
            )
            for pair_idx, (monitor, outage) in enumerate(valid_pairs):
                row_theta = (
                    f_theta[monitor] + lodf[monitor, outage] * f_theta[outage]
                )
                row_pos = np.zeros(n_var, dtype=float)
                row_pos[n_avail + n_shed : n_avail + n_shed + n_theta] = row_theta
                row_pos[slack_offset + 2 * pair_idx] = -1.0
                ub_rows.append(row_pos)
                ub_rhs.append(float(rate_b_active[monitor]))
                row_neg = np.zeros(n_var, dtype=float)
                row_neg[n_avail + n_shed : n_avail + n_shed + n_theta] = -row_theta
                row_neg[slack_offset + 2 * pair_idx + 1] = -1.0
                ub_rows.append(row_neg)
                ub_rhs.append(float(rate_b_active[monitor]))
        a_ub = np.vstack(ub_rows) if ub_rows else None
        b_ub = np.array(ub_rhs, dtype=float) if ub_rhs else None
        self.n_dispatch_lp += 1
        result = linprog(
            c,
            A_ub=a_ub,
            b_ub=b_ub,
            A_eq=a_eq,
            b_eq=b_eq,
            bounds=bounds,
            method="highs",
        )
        if not result.success:
            raise RuntimeError(f"operator dispatch LP failed: {result.message}")
        x = result.x
        pg_by_unit = np.zeros(self.n_unit, dtype=float)
        pg_active = x[:n_avail]
        for local, unit_idx in enumerate(active_units):
            pg_by_unit[unit_idx] = float(pg_active[local])
        shed_by_bus = x[n_avail : n_avail + n_shed].copy()
        shed_by_bus = np.maximum(shed_by_bus, 0.0)
        served_load = np.maximum(b_eq - shed_by_bus, 0.0)
        theta = np.zeros(self.n_bus, dtype=float)
        if n_theta:
            theta[nonref] = x[n_avail + n_shed : n_avail + n_shed + n_theta]
        flows_active = topo.f_active @ theta if len(topo.active) else np.zeros(0)
        flows_full = np.zeros(self.n_branch, dtype=float)
        for row_idx, pos in enumerate(topo.active):
            flows_full[pos] = float(flows_active[row_idx])
        gen_by_bus = np.zeros(self.n_bus, dtype=float)
        for unit_idx in range(self.n_unit):
            gen_by_bus[int(self.unit_bus_idx[unit_idx])] += pg_by_unit[unit_idx]
        linear_cost = float(np.dot(self.unit_cost, pg_by_unit))
        total_shed = float(shed_by_bus.sum())
        slack_sum = (
            float(np.maximum(x[slack_offset:], 0.0).sum()) if n_slack else 0.0
        )
        result_out = {
            "policy": "LP",
            "pg_by_unit": pg_by_unit,
            "gen_by_bus": gen_by_bus,
            "served_load_by_bus": served_load,
            "shed_by_bus": shed_by_bus,
            "total_shed_mw": total_shed,
            "linear_generation_cost": linear_cost,
            "objective": linear_cost + self.vom * total_shed + self.n1_penalty * slack_sum,
            "flows_by_branch": flows_full,
            "active_branches": topo.active,
            "soft_n1": bool(preventive),
            "n1_slack_mw": slack_sum,
            "n1_penalty_cost": self.n1_penalty * slack_sum,
        }
        return result_out, []

    def _preventive_violations(
        self,
        result: dict,
        active_branches: tuple[int, ...],
        existing_pairs: set[tuple[int, int]],
        rating_rate: str = "rate_b",
    ) -> list[tuple[int, int]]:
        ptdf, lodf, islanding, topo = self.ptdf_lodf(active_branches)
        flows = np.array(
            [result["flows_by_branch"][pos] for pos in topo.active], dtype=float
        )
        rate = (
            self.rate_b[np.array(topo.active, dtype=int)]
            if rating_rate == "rate_b"
            else self.rate_a[np.array(topo.active, dtype=int)]
        )
        new: list[tuple[int, int]] = []
        n_active = len(topo.active)
        if n_active == 0:
            return new
        post = flows[:, None] + lodf * flows[None, :]
        diagonal = np.arange(n_active)
        post[diagonal, diagonal] = 0.0
        violated = np.abs(post) > rate[:, None] + 1e-5
        violated[diagonal, diagonal] = False
        if np.any(islanding):
            violated[:, islanding] = False
        rows, cols = np.where(violated)
        for monitor, outage in zip(rows, cols):
            pair = (int(monitor), int(outage))
            if pair not in existing_pairs:
                new.append(pair)
        return new

    def _solve_preventive_pairs(
        self,
        *,
        active_branches: tuple[int, ...],
        available_mask: int,
        load_by_bus: np.ndarray,
        initial_pairs: set[tuple[int, int]],
        ramp_pg: np.ndarray | None = None,
        ramp_lo: np.ndarray | None = None,
        ramp_hi: np.ndarray | None = None,
    ) -> tuple[dict, set[tuple[int, int]]]:
        active_set: set[tuple[int, int]] = set(initial_pairs)
        for _ in range(100):
            result, _ = self._solve_lp(
                active_branches=active_branches,
                available_mask=available_mask,
                load_by_bus=load_by_bus,
                preventive=True,
                preventive_rate="rate_b",
                preventive_pairs=active_set,
                ramp_pg=ramp_pg,
                ramp_lo=ramp_lo,
                ramp_hi=ramp_hi,
            )
            new = self._preventive_violations(
                result, active_branches, active_set, rating_rate="rate_b"
            )
            if not new:
                return result, active_set
            active_set.update(new)
        raise RuntimeError("preventive LP constraint generation did not converge")

    def _solve_preventive(
        self,
        *,
        active_branches: tuple[int, ...],
        available_mask: int,
        load_by_bus: np.ndarray,
        ramp_pg: np.ndarray | None = None,
        ramp_lo: np.ndarray | None = None,
        ramp_hi: np.ndarray | None = None,
    ) -> dict:
        topo = self.topology(active_branches)
        # Fast merit-order feasibility check.
        merit = self.merit_order_dispatch(available_mask, float(load_by_bus.sum()))
        if len(topo.components) == 1:
            injections = self.bus_injections(
                merit["pg_by_unit"], merit["served_load_by_bus"]
            )
            flows, _ = self.flows(active_branches, injections)
            base_ok = all(
                abs(float(flows[row])) <= self.rate_a[pos] + 1e-6
                for row, pos in enumerate(topo.active)
            )
            if base_ok:
                ptdf, lodf, islanding, _ = self.ptdf_lodf(active_branches)
                rate_b_active = self.rate_b[np.array(topo.active, dtype=int)]
                n_active = len(topo.active)
                secure = True
                for k in range(n_active):
                    if islanding[k]:
                        continue
                    post = flows + lodf[:, k] * flows[k]
                    post[k] = 0.0
                    if np.any(np.abs(post) > rate_b_active + 1e-5):
                        secure = False
                        break
                if secure and (
                    ramp_pg is None
                    or self._ramp_allows(merit["pg_by_unit"], available_mask, ramp_lo, ramp_hi)
                ):
                    merit["flows_by_branch"] = self._flows_full(topo, flows)
                    merit["active_branches"] = topo.active
                    merit["soft_n1"] = True
                    merit["n1_slack_mw"] = 0.0
                    merit["n1_penalty_cost"] = 0.0
                    return merit
        initial_pairs: set[tuple[int, int]] = set()
        if topo.active_mask == self._all_branch_mask:
            if self._intact_preventive_pairs is None:
                canonical: set[tuple[int, int]] = set()
                masks = [(1 << self.n_unit) - 1] + [
                    ((1 << self.n_unit) - 1) & ~(1 << idx)
                    for idx in range(self.n_unit)
                ]
                for reference_mask in masks:
                    for scale in (0.5, 0.8, 1.0):
                        _, used = self._solve_preventive_pairs(
                            active_branches=topo.active,
                            available_mask=reference_mask,
                            load_by_bus=self.load_by_bus(scale * self.total_pd),
                            initial_pairs=set(),
                        )
                        canonical.update(used)
                self._intact_preventive_pairs = canonical
            initial_pairs = set(self._intact_preventive_pairs)
        result, _ = self._solve_preventive_pairs(
            active_branches=active_branches,
            available_mask=available_mask,
            load_by_bus=load_by_bus,
            initial_pairs=initial_pairs,
            ramp_pg=ramp_pg,
            ramp_lo=ramp_lo,
            ramp_hi=ramp_hi,
        )
        result["soft_n1"] = True
        return result

    def _ramp_allows(
        self,
        pg_by_unit: np.ndarray,
        available_mask: int,
        ramp_lo: np.ndarray | None,
        ramp_hi: np.ndarray | None,
    ) -> bool:
        if ramp_lo is None or ramp_hi is None:
            return True
        for i in range(self.n_unit):
            if not (available_mask >> i) & 1:
                continue
            if pg_by_unit[i] < ramp_lo[i] - 1e-6 or pg_by_unit[i] > ramp_hi[i] + 1e-6:
                return False
        return True

    def _ramp_bounds(
        self,
        previous_pg: np.ndarray,
        available_mask: int,
        elapsed_h: float,
    ) -> tuple[np.ndarray, np.ndarray]:
        prev = np.asarray(previous_pg, dtype=float)
        step = self.ramp_fraction * self.unit_capacity * max(0.0, float(elapsed_h))
        ramp_lo = np.maximum(0.0, prev - step)
        ramp_hi = np.minimum(self.unit_capacity, prev + step)
        available = np.array(
            [(available_mask >> i) & 1 for i in range(self.n_unit)], dtype=bool
        )
        return (
            np.where(available, ramp_lo, 0.0),
            np.where(available, ramp_hi, 0.0),
        )

    def _flows_full(self, topo: TopologyCache, flows_active: np.ndarray) -> np.ndarray:
        out = np.zeros(self.n_branch, dtype=float)
        for row, pos in enumerate(topo.active):
            out[pos] = float(flows_active[row])
        return out

    def _solve_within_limits(
        self,
        *,
        active_branches: tuple[int, ...],
        available_mask: int,
        load_by_bus: np.ndarray,
        ramp_pg: np.ndarray | None = None,
        ramp_lo: np.ndarray | None = None,
        ramp_hi: np.ndarray | None = None,
        line_limits_mw: np.ndarray | None = None,
    ) -> dict:
        topo = self.topology(active_branches)
        if line_limits_mw is None:
            limits_active = self.rate_a[np.array(topo.active, dtype=int)]
        else:
            limits_active = np.asarray(line_limits_mw, dtype=float)
        merit = self.merit_order_dispatch(available_mask, float(load_by_bus.sum()))
        if len(topo.components) == 1:
            injections = self.bus_injections(
                merit["pg_by_unit"], merit["served_load_by_bus"]
            )
            flows, _ = self.flows(active_branches, injections)
            if all(
                abs(float(flows[row])) <= limits_active[row] + 1e-6
                for row in range(len(topo.active))
            ) and self._ramp_allows(
                merit["pg_by_unit"], available_mask, ramp_lo, ramp_hi
            ):
                merit["flows_by_branch"] = self._flows_full(topo, flows)
                merit["active_branches"] = topo.active
                merit["soft_n1"] = False
                merit["n1_slack_mw"] = 0.0
                merit["n1_penalty_cost"] = 0.0
                return merit
        result, _ = self._solve_lp(
            active_branches=active_branches,
            available_mask=available_mask,
            load_by_bus=load_by_bus,
            preventive=False,
            preventive_rate="rate_a",
            preventive_pairs=None,
            ramp_pg=ramp_pg,
            ramp_lo=ramp_lo,
            ramp_hi=ramp_hi,
            line_limits_mw=line_limits_mw,
        )
        return result

    def dispatch(
        self,
        policy: str,
        *,
        load_mw: float,
        available_mask: int,
        active_branches: tuple[int, ...],
        previous_pg: np.ndarray | None = None,
        corrective: bool = False,
        available_time_h: float = 1.0,
        relaxed_branches: tuple[int, ...] = (),
    ) -> dict:
        """Compute a base or corrective dispatch using the selected policy."""
        policy = policy.upper()
        active = tuple(sorted(int(i) for i in active_branches))
        load_key = round(float(load_mw), 6)
        branch_mask = 0
        for pos in active:
            branch_mask |= 1 << pos
        if policy == "O0":
            result = self.merit_order_dispatch(available_mask, load_mw)
            original = self.load_by_bus(load_mw)
            balanced = self.balance_islands(
                active,
                result["pg_by_unit"],
                result["served_load_by_bus"],
                original,
            )
            balanced["policy"] = "O0"
            injections = self.bus_injections(
                balanced["pg_by_unit"], balanced["served_load_by_bus"]
            )
            flows_active, topo = self.flows(active, injections)
            balanced["flows_by_branch"] = self._flows_full(topo, flows_active)
            balanced["active_branches"] = topo.active
            return balanced
        if corrective and previous_pg is not None:
            ramp_lo, ramp_hi = self._ramp_bounds(
                previous_pg, available_mask, available_time_h
            )
            topo = self.topology(active)
            limits = self.rate_a[np.array(topo.active, dtype=int)].copy()
            relaxed_set = {int(p) for p in relaxed_branches}
            relaxed_used = bool(relaxed_set & set(topo.active))
            if relaxed_used:
                # First step: every active branch only has to be at or below
                # rateB before the short timer; the later redispatch steps
                # bring flows below rateA before the 900 s timer.
                for row, pos in enumerate(topo.active):
                    rate_b = float(self.rate_b[pos])
                    if rate_b > limits[row]:
                        limits[row] = rate_b
            try:
                result = self._solve_within_limits(
                    active_branches=active,
                    available_mask=available_mask,
                    load_by_bus=self.load_by_bus(load_mw),
                    ramp_pg=previous_pg,
                    ramp_lo=ramp_lo,
                    ramp_hi=ramp_hi,
                    line_limits_mw=limits,
                )
            except RuntimeError as exc:
                raise CorrectiveInfeasible(str(exc)) from exc
            result["policy"] = policy
            result["corrective"] = True
            result["relaxed_to_rate_b"] = relaxed_used
            return result
        key = (policy, load_key, int(available_mask), int(branch_mask))
        cached = self._dispatch_cache.get(key)
        if cached is not None:
            self.n_cache_hits += 1
            return self._clone_dispatch(cached)
        load_by_bus = self.load_by_bus(load_mw)
        if policy == "O1":
            result = self._solve_within_limits(
                active_branches=active,
                available_mask=available_mask,
                load_by_bus=load_by_bus,
            )
        elif policy == "O2":
            result = self._solve_preventive(
                active_branches=active,
                available_mask=available_mask,
                load_by_bus=load_by_bus,
            )
        else:
            raise ValueError(f"unknown operator policy {policy!r}")
        result["policy"] = policy
        result["corrective"] = False
        self._dispatch_cache[key] = self._clone_dispatch(result)
        return result

    def redispatch_step(
        self,
        policy: str,
        *,
        load_mw: float,
        available_mask: int,
        active_branches: tuple[int, ...],
        previous_pg: np.ndarray,
        elapsed_h: float,
    ) -> dict:
        """One ramp-limited step toward the policy's normal target dispatch."""
        policy = policy.upper()
        active = tuple(sorted(int(i) for i in active_branches))
        target = self.dispatch(
            policy,
            load_mw=load_mw,
            available_mask=available_mask,
            active_branches=active,
            previous_pg=None,
            corrective=False,
        )
        ramp_lo, ramp_hi = self._ramp_bounds(
            previous_pg, available_mask, elapsed_h
        )
        if self._ramp_allows(
            np.asarray(target["pg_by_unit"], dtype=float),
            available_mask,
            ramp_lo,
            ramp_hi,
        ):
            out = self._clone_dispatch(target)
            out["policy"] = policy
            out["redispatch"] = True
            out["reached_target"] = True
            return out
        load_by_bus = self.load_by_bus(load_mw)
        if policy == "O1":
            result = self._solve_within_limits(
                active_branches=active,
                available_mask=available_mask,
                load_by_bus=load_by_bus,
                ramp_pg=previous_pg,
                ramp_lo=ramp_lo,
                ramp_hi=ramp_hi,
            )
        elif policy == "O2":
            result = self._solve_preventive(
                active_branches=active,
                available_mask=available_mask,
                load_by_bus=load_by_bus,
                ramp_pg=previous_pg,
                ramp_lo=ramp_lo,
                ramp_hi=ramp_hi,
            )
        else:
            raise ValueError(f"unknown operator policy {policy!r}")
        result["policy"] = policy
        result["redispatch"] = True
        result["reached_target"] = False
        return result

    def max_n1_violation(
        self,
        dispatch_result: dict,
        active_branches: tuple[int, ...],
    ) -> float:
        """Largest post-contingency flow above rate_b over active outages."""
        active = tuple(sorted(int(i) for i in active_branches))
        topo = self.topology(active)
        n_active = len(topo.active)
        if n_active == 0:
            return 0.0
        _, lodf, islanding, _ = self.ptdf_lodf(active)
        flows = np.array(
            [dispatch_result["flows_by_branch"][pos] for pos in topo.active],
            dtype=float,
        )
        post = flows[:, None] + lodf * flows[None, :]
        rate_b = self.rate_b[np.array(topo.active, dtype=int)]
        excess = np.abs(post) - rate_b[:, None]
        diagonal = np.arange(n_active)
        excess[diagonal, diagonal] = -np.inf
        if np.any(islanding):
            excess[:, islanding] = -np.inf
        return float(max(0.0, float(np.max(excess))))

    @staticmethod
    def _clone_dispatch(result: dict) -> dict:
        out = dict(result)
        for name in (
            "pg_by_unit",
            "gen_by_bus",
            "served_load_by_bus",
            "shed_by_bus",
            "flows_by_branch",
        ):
            if name in out and hasattr(out[name], "copy"):
                out[name] = out[name].copy()
        return out

    def validate_lodf(
        self,
        injections: np.ndarray | None = None,
        active_branches: tuple[int, ...] | None = None,
    ) -> dict:
        """Compare LODF post-contingency flows with full DC recomputation."""
        if active_branches is None:
            active_branches = tuple(
                i for i, b in enumerate(self.case.branches) if b.status == 1
            )
        active = tuple(sorted(active_branches))
        ptdf, lodf, islanding, topo = self.ptdf_lodf(active)
        if injections is None:
            rng = np.random.default_rng(20241224)
            raw = rng.normal(size=self.n_bus)
            raw -= raw.mean()
            injections = raw * (self.total_pd / max(1.0, float(np.abs(raw).sum())))
        injections = np.asarray(injections, dtype=float)
        base_flows, _ = self.flows(active, injections)
        rows = []
        for k, pos_k in enumerate(active):
            if islanding[k]:
                rows.append(
                    {
                        "outage_position": int(pos_k),
                        "outage_branch_id": int(pos_k),
                        "islands": True,
                        "max_abs_error_mw": None,
                        "note": "radial outage islands the network; LODF denominator is zero",
                    }
                )
                continue
            post_lodf = base_flows + lodf[:, k] * base_flows[k]
            post_lodf[k] = 0.0
            active_after = tuple(i for i in active if i != pos_k)
            post_full_flows, topo_after = self.flows(active_after, injections)
            post_full = np.zeros(len(active), dtype=float)
            after_map = {pos: row for row, pos in enumerate(active_after)}
            for row, pos in enumerate(active):
                if pos == pos_k:
                    post_full[row] = 0.0
                else:
                    post_full[row] = post_full_flows[after_map[pos]]
            mask = np.ones(len(active), dtype=bool)
            mask[k] = False
            error = (
                float(np.max(np.abs(post_lodf[mask] - post_full[mask])))
                if np.any(mask)
                else 0.0
            )
            rows.append(
                {
                    "outage_position": int(pos_k),
                    "outage_branch_id": int(pos_k),
                    "islands": False,
                    "max_abs_error_mw": error,
                    "note": "",
                }
            )
        finite = [r["max_abs_error_mw"] for r in rows if r["max_abs_error_mw"] is not None]
        return {
            "n_outages": len(active),
            "n_compared": len(finite),
            "n_islanding": sum(1 for r in rows if r["islands"]),
            "max_abs_error_mw": max(finite) if finite else 0.0,
            "rows": rows,
        }


def redispatch_hand_example() -> dict:
    """Two-step corrective and five-minute redispatch hand example.

    Two buses are joined by two parallel lines, each with rateA 47 MW,
    rateB 49.2 MW and rateC 60 MW. Bus 1 has a cheap 100 MW unit and bus 2
    a 50 MW load plus an expensive 40 MW unit; ramp is one capacity per hour.
    With both lines in service the cheap unit supplies 50 MW and each line
    carries 25 MW. After one line trips the remaining line carries 50 MW,
    above rateB (60 s timer) and above rateA (900 s timer).
    """
    from .network import Branch, Bus, Generator, PowerCase

    def bus(bus_id: int, bus_type: int, pd: float = 0.0) -> Bus:
        return Bus(
            id=bus_id,
            type=bus_type,
            pd=pd,
            qd=0.0,
            gs=0.0,
            bs=0.0,
            area=1,
            vm=1.0,
            va_deg=0.0,
            base_kv=138.0,
            zone=1,
            vmax=1.05,
            vmin=0.95,
        )

    def gen(bus_id: int, pmax: float, c1: float) -> Generator:
        return Generator(
            bus=bus_id,
            pg=0.0,
            qg=0.0,
            qmax=100.0,
            qmin=-100.0,
            vg=1.0,
            mbase=100.0,
            status=1,
            pmax=pmax,
            pmin=0.0,
            cost_c2=0.0,
            cost_c1=c1,
            cost_c0=0.0,
        )

    def branch(index: int, fbus: int, tbus: int) -> Branch:
        return Branch(
            index=index,
            fbus=fbus,
            tbus=tbus,
            r=0.0,
            x=0.1,
            b=0.0,
            rate_a=47.0,
            rate_b=49.2,
            rate_c=60.0,
            ratio=0.0,
            angle=0.0,
            status=1,
            angmin=-30.0,
            angmax=30.0,
        )

    case = PowerCase(
        name="redispatch_hand_example",
        base_mva=100.0,
        buses=(bus(1, 3), bus(2, 1, pd=50.0)),
        generators=(gen(1, 100.0, 10.0), gen(2, 40.0, 100.0)),
        branches=(branch(0, 1, 2), branch(1, 1, 2)),
    )
    fleet = [
        FleetUnit(
            index=i,
            capacity_mw=g.pmax,
            bus=g.bus,
            gen_position=i,
            cost_c1=g.cost_c1,
            cost_c0=0.0,
            mttf_h=1000.0,
            mttr_h=100.0,
        )
        for i, g in enumerate(case.generators)
    ]
    model = OperatorModel(case, fleet, ramp_fraction_per_hour=1.0)
    mask = (1 << len(fleet)) - 1
    base = model.dispatch(
        "O1", load_mw=50.0, available_mask=mask, active_branches=(0, 1)
    )
    corrective = model.dispatch(
        "O1",
        load_mw=50.0,
        available_mask=mask,
        active_branches=(1,),
        previous_pg=base["pg_by_unit"],
        corrective=True,
        available_time_h=60.0 / 3600.0,
        relaxed_branches=(1,),
    )
    redispatch = model.redispatch_step(
        "O1",
        load_mw=50.0,
        available_mask=mask,
        active_branches=(1,),
        previous_pg=corrective["pg_by_unit"],
        elapsed_h=300.0 / 3600.0,
    )
    return {
        "config": {
            "load_mw": 50.0,
            "rate_a_mw": 47.0,
            "rate_b_mw": 49.2,
            "rate_c_mw": 60.0,
            "ramp_fraction_per_hour": 1.0,
            "short_timer_s": 60.0,
            "long_timer_s": 900.0,
            "redispatch_interval_s": 300.0,
        },
        "base": {
            "pg_mw": [float(v) for v in base["pg_by_unit"]],
            "line_flows_mw": [float(v) for v in base["flows_by_branch"]],
            "shed_mw": float(base["total_shed_mw"]),
        },
        "after_outage_of_line_1": {
            "flow_mw": 50.0,
            "timer_s": 60.0,
            "note": "above rateB and rateA; the shorter 60 s timer applies",
        },
        "corrective_step": {
            "available_time_s": 60.0,
            "pg_mw": [float(v) for v in corrective["pg_by_unit"]],
            "flow_mw": float(corrective["flows_by_branch"][1]),
            "shed_mw": float(corrective["total_shed_mw"]),
            "relaxed_to_rate_b": bool(corrective.get("relaxed_to_rate_b")),
            "still_above_rate_a": bool(
                abs(float(corrective["flows_by_branch"][1])) > 47.0 + 1e-6
            ),
            "note": (
                "below rateB before the 60 s timer, 0.133 MW shed, "
                "still above rateA so the 900 s timer runs"
            ),
        },
        "redispatch_step": {
            "elapsed_time_s": 300.0,
            "pg_mw": [float(v) for v in redispatch["pg_by_unit"]],
            "flow_mw": float(redispatch["flows_by_branch"][1]),
            "shed_mw": float(redispatch["total_shed_mw"]),
            "reached_target": bool(redispatch["reached_target"]),
            "note": (
                "ramp-limited over 300 s from the corrective output; reaches "
                "the normal O1 target below rateA and restores the shed load"
            ),
        },
    }
