"""Voltage model for an overvoltage cascade in an exporting area.

The model is a frozen teaching model. It uses a two-bus equivalent on a
1 GVA, 400 kV base: a stiff grid at voltage ``E`` behind reactance ``X`` and a
southern area bus that exports active power ``P``, injects reactive power
``Q`` (negative means absorption) and has a net shunt susceptance ``b``
(line charging minus reactors). All quantities are per unit unless a function
name or argument says otherwise.

The module contains pure numerical functions with no file access or plotting.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace

BASE_POWER_GVA = 1.0
BASE_KV = 400.0
E_PU = 1.02
X_PU = 0.04
POWER_FACTOR = 0.98
VOLTAGE_CONTROL_GAIN = 0.33
B0 = 1.8
B_RISE = 0.4
RAMP_GW = 0.5
RAMP_TIME_S = 80.0
REACTOR_STEP_B = 0.15
MANUAL_DELAY_S = 60.0
AUTO_THRESHOLD_KV = 420.0
AUTO_DWELL_S = 5.0
TRIP_DWELL_S = 0.5
DT_S = 0.1
DURATION_S = 90.0
REVIEW_THRESHOLD_KV = 440.0

GROUPS_GW = (0.355, 0.727, 0.928, 0.6, 0.6, 0.6, 0.6, 0.6)
TRIP_THRESHOLDS_KV = (419.3, 424.5, 426.0, 427.0, 428.0, 429.0, 430.0, 431.0)


def reactive_power_gvar(
    p_gw: float,
    v_kv: float,
    *,
    control_share: float = 0.0,
    power_factor: float = POWER_FACTOR,
) -> float:
    """Return reactive injection ``Q`` in GVar for active export ``P`` in GW.

    Fixed-power-factor plant absorbs reactive power proportional to its active
    output: ``Q = -tan(acos(power_factor)) * P * (1 - c)``. Plant on voltage
    control contributes ``-0.33 * u * c * P`` with
    ``u = clip((V_kV - 400) / 20, -1, 1)``.
    """
    tan_phi = math.tan(math.acos(power_factor))
    u = max(-1.0, min(1.0, (v_kv - BASE_KV) / 20.0))
    return (
        -tan_phi * p_gw * (1.0 - control_share)
        - VOLTAGE_CONTROL_GAIN * u * control_share * p_gw
    )


def two_bus_voltage_pu(
    p_pu: float,
    q_pu: float,
    b_pu: float,
    *,
    e_pu: float = E_PU,
    x_pu: float = X_PU,
) -> float:
    """Return the upper voltage root of the two-bus equation in per unit.

    The equation is

    ``(E V)^2 = (P X)^2 + ((1 - b X) V^2 - Q X)^2``.

    For ``k = 1 - b X`` the upper root is

    ``V^2 = (2 k Q X + E^2 + sqrt((2 k Q X + E^2)^2
    - 4 k^2 X^2 (P^2 + Q^2))) / (2 k^2)``.

    Raises ``ValueError`` if ``k`` is zero or the discriminant is negative.
    """
    k = 1.0 - b_pu * x_pu
    if k == 0.0:
        raise ValueError("two-bus voltage has no finite solution when 1 - b X = 0")
    a = 2.0 * k * q_pu * x_pu + e_pu**2
    discriminant = a * a - 4.0 * k * k * x_pu * x_pu * (p_pu * p_pu + q_pu * q_pu)
    if discriminant < 0.0:
        raise ValueError(
            "no AC solution for the two-bus voltage equation "
            f"(P={p_pu}, Q={q_pu}, b={b_pu}, discriminant={discriminant:.6g})"
        )
    v_squared = (a + math.sqrt(discriminant)) / (2.0 * k * k)
    if v_squared < 0.0:
        raise ValueError("two-bus voltage equation has a negative V^2")
    return math.sqrt(v_squared)


def two_bus_residual(
    v_pu: float,
    p_pu: float,
    q_pu: float,
    b_pu: float,
    *,
    e_pu: float = E_PU,
    x_pu: float = X_PU,
) -> float:
    """Return the residual of the two-bus voltage equation at ``V`` in p.u."""
    k = 1.0 - b_pu * x_pu
    return (p_pu * x_pu) ** 2 + (k * v_pu * v_pu - q_pu * x_pu) ** 2 - (e_pu * v_pu) ** 2


def solve_voltage_pu(
    p_gw: float,
    b_pu: float,
    *,
    control_share: float = 0.0,
    power_factor: float = POWER_FACTOR,
    e_pu: float = E_PU,
    x_pu: float = X_PU,
    lower_pu: float = 0.8,
    upper_pu: float = 1.4,
    iterations: int = 45,
) -> float:
    """Solve the two-bus voltage with voltage-dependent reactive power.

    Reactive injection comes from :func:`reactive_power_gvar` evaluated at the
    trial voltage. The upper root is found by bisection on
    ``[lower_pu, upper_pu]`` for ``iterations`` halvings. Raises ``ValueError``
    when the bracket does not contain a sign change.
    """
    tan_phi = math.tan(math.acos(power_factor))
    fixed_q = -tan_phi * p_gw * (1.0 - control_share)
    control_coeff = VOLTAGE_CONTROL_GAIN * control_share * p_gw
    p_term = (p_gw * x_pu) ** 2
    k = 1.0 - b_pu * x_pu

    def residual(v: float) -> float:
        u = (BASE_KV * v - BASE_KV) / 20.0
        if u < -1.0:
            u = -1.0
        elif u > 1.0:
            u = 1.0
        q = fixed_q - control_coeff * u
        return p_term + (k * v * v - q * x_pu) ** 2 - (e_pu * v) ** 2

    f_lower = residual(lower_pu)
    f_upper = residual(upper_pu)
    if f_lower > 0.0 or f_upper < 0.0:
        raise ValueError(
            "no high-voltage solution in bracket "
            f"[{lower_pu}, {upper_pu}] for P={p_gw} GW and b={b_pu}"
        )
    low = lower_pu
    high = upper_pu
    for _ in range(iterations):
        mid = 0.5 * (low + high)
        if residual(mid) < 0.0:
            low = mid
        else:
            high = mid
    return 0.5 * (low + high)


@dataclass(frozen=True)
class VoltageConfig:
    """Parameters of the overvoltage cascade simulation."""

    e_pu: float = E_PU
    x_pu: float = X_PU
    power_factor: float = POWER_FACTOR
    control_share: float = 0.0
    protection_review: bool = False
    auto_reactors: int = 0
    manual_command_times_s: tuple[float, ...] = ()
    b0: float = B0
    b_rise: float = B_RISE
    ramp_gw: float = RAMP_GW
    ramp_time_s: float = RAMP_TIME_S
    reactor_step_b: float = REACTOR_STEP_B
    manual_delay_s: float = MANUAL_DELAY_S
    thresholds_kv: tuple[float, ...] = TRIP_THRESHOLDS_KV
    groups_gw: tuple[float, ...] = GROUPS_GW
    dt_s: float = DT_S
    duration_s: float = DURATION_S
    trip_dwell_s: float = TRIP_DWELL_S
    auto_threshold_kv: float = AUTO_THRESHOLD_KV
    auto_dwell_s: float = AUTO_DWELL_S

    def __post_init__(self) -> None:
        if len(self.thresholds_kv) != len(self.groups_gw):
            raise ValueError("thresholds_kv and groups_gw must have the same length")
        if self.dt_s <= 0.0 or self.duration_s < 0.0:
            raise ValueError("dt_s must be positive and duration_s non-negative")


@dataclass(frozen=True)
class VoltageTrace:
    """Result of one voltage-cascade simulation."""

    times_s: tuple[float, ...]
    voltages_kv: tuple[float, ...]
    trip_times_s: tuple[float | None, ...]
    lost_gw: float
    max_kv: float
    initial_kv: float
    reactors_connected: int

    @property
    def first_trip_s(self) -> float | None:
        """Time of the first group trip, or ``None`` if no group trips."""
        for trip_time in self.trip_times_s:
            if trip_time is not None:
                return trip_time
        return None

    @property
    def lost_mw(self) -> float:
        """Active power lost by tripped groups in MW."""
        return 1000.0 * self.lost_gw


def simulate_voltage(config: VoltageConfig | None = None) -> VoltageTrace:
    """Simulate the 90 s overvoltage cascade with the frozen model.

    In each 0.1 s step the voltage is solved first, then automatic reactor
    timers update, then group trip timers update. Manual commands connect one
    reactor step after ``manual_delay_s`` seconds. Automatic reactors connect
    one step each time the voltage has stayed at or above 420 kV for 5 s, then
    restart their timer. A group trips when its voltage is at or above its
    threshold for 0.5 s (five steps including the current one).
    """
    cfg = config or VoltageConfig()
    n_steps = int(round(cfg.duration_s / cfg.dt_s)) + 1
    trip_steps = max(1, int(round(cfg.trip_dwell_s / cfg.dt_s)))
    auto_steps = max(1, int(round(cfg.auto_dwell_s / cfg.dt_s)))
    if cfg.protection_review:
        thresholds = tuple(REVIEW_THRESHOLD_KV for _ in cfg.groups_gw)
    else:
        thresholds = cfg.thresholds_kv
    alive = [True] * len(cfg.groups_gw)
    group_timers = [0] * len(cfg.groups_gw)
    trip_times: list[float | None] = [None] * len(cfg.groups_gw)
    pending = sorted(q + cfg.manual_delay_s for q in cfg.manual_command_times_s)
    pending_index = 0
    reactors = 0
    auto_left = cfg.auto_reactors
    auto_timer = 0
    times: list[float] = []
    voltages: list[float] = []
    lost_gw = 0.0
    max_kv = -math.inf
    initial_kv = 0.0

    for step in range(n_steps):
        t = round(step * cfg.dt_s, 10)
        while pending_index < len(pending) and pending[pending_index] <= t + 1e-9:
            reactors += 1
            pending_index += 1
        f = min(t / cfg.ramp_time_s, 1.0)
        p_gw = sum(g for g, on in zip(cfg.groups_gw, alive) if on) + cfg.ramp_gw * (1.0 - f)
        b_pu = cfg.b0 + cfg.b_rise * f - cfg.reactor_step_b * reactors
        v_pu = solve_voltage_pu(
            p_gw,
            b_pu,
            control_share=cfg.control_share,
            power_factor=cfg.power_factor,
            e_pu=cfg.e_pu,
            x_pu=cfg.x_pu,
        )
        v_kv = BASE_KV * v_pu
        times.append(t)
        voltages.append(v_kv)
        if step == 0:
            initial_kv = v_kv
        if v_kv > max_kv:
            max_kv = v_kv

        if auto_left > 0:
            if v_kv >= cfg.auto_threshold_kv:
                auto_timer += 1
                if auto_timer >= auto_steps:
                    reactors += 1
                    auto_left -= 1
                    auto_timer = 0
            else:
                auto_timer = 0

        for idx in range(len(cfg.groups_gw)):
            if not alive[idx]:
                continue
            if v_kv >= thresholds[idx]:
                group_timers[idx] += 1
                if group_timers[idx] >= trip_steps:
                    alive[idx] = False
                    group_timers[idx] = 0
                    lost_gw += cfg.groups_gw[idx]
                    trip_times[idx] = t
            else:
                group_timers[idx] = 0

    return VoltageTrace(
        times_s=tuple(times),
        voltages_kv=tuple(voltages),
        trip_times_s=tuple(trip_times),
        lost_gw=lost_gw,
        max_kv=max_kv,
        initial_kv=initial_kv,
        reactors_connected=reactors,
    )


MEASURE_OVERRIDES: dict[str, dict[str, object]] = {
    "none": {},
    "control_0.1": {"control_share": 0.1},
    "control_0.2": {"control_share": 0.2},
    "control_0.3": {"control_share": 0.3},
    "control_0.5": {"control_share": 0.5},
    "protection_review": {"protection_review": True},
    "automatic_1": {"auto_reactors": 1},
    "automatic_2": {"auto_reactors": 2},
    "manual_1_at_0s": {"manual_command_times_s": (0.0,)},
    "manual_4_at_10s": {"manual_command_times_s": (10.0, 10.0, 10.0, 10.0)},
    "manual_4_at_15s": {"manual_command_times_s": (15.0, 15.0, 15.0, 15.0)},
    "manual_4_at_20s": {"manual_command_times_s": (20.0, 20.0, 20.0, 20.0)},
}


def apply_measure(config: VoltageConfig | None, measure: str) -> VoltageConfig:
    """Return ``config`` with the overrides of a named study measure."""
    base = config or VoltageConfig()
    try:
        overrides = MEASURE_OVERRIDES[measure]
    except KeyError as exc:
        raise ValueError(f"unknown measure {measure!r}") from exc
    return replace(base, **overrides)


def run_measures(config: VoltageConfig | None = None) -> dict[str, dict[str, float | None]]:
    """Run every measure and return first trip, MW lost and maximum voltage."""
    out: dict[str, dict[str, float | None]] = {}
    for name in MEASURE_OVERRIDES:
        trace = simulate_voltage(apply_measure(config, name))
        first = trace.first_trip_s
        out[name] = {
            "first_trip_time_s": None if first is None else round(first, 1),
            "mw_lost": round(trace.lost_mw, 1),
            "max_kv": round(trace.max_kv, 2),
        }
    return out


def robustness_configs(n: int = 500, seed: int = 2025) -> tuple[VoltageConfig, ...]:
    """Return ``n`` independent random configurations with fixed seed.

    Uniform ranges: ``X`` 0.03-0.05, power factor 0.97-0.99, final rise of
    ``b`` 0.3-0.5, ramp 0.3-0.7 GW, reactor step 0.10-0.20, each of the eight
    thresholds plus or minus 1.5 kV then sorted, and manual delay 45-75 s.
    """
    rng = random.Random(seed)
    configs: list[VoltageConfig] = []
    for _ in range(n):
        x_pu = rng.uniform(0.03, 0.05)
        power_factor = rng.uniform(0.97, 0.99)
        b_rise = rng.uniform(0.3, 0.5)
        ramp_gw = rng.uniform(0.3, 0.7)
        reactor_step_b = rng.uniform(0.10, 0.20)
        thresholds = tuple(
            sorted(t + rng.uniform(-1.5, 1.5) for t in TRIP_THRESHOLDS_KV)
        )
        manual_delay_s = rng.uniform(45.0, 75.0)
        configs.append(
            VoltageConfig(
                x_pu=x_pu,
                power_factor=power_factor,
                b_rise=b_rise,
                ramp_gw=ramp_gw,
                reactor_step_b=reactor_step_b,
                thresholds_kv=thresholds,
                manual_delay_s=manual_delay_s,
            )
        )
    return tuple(configs)
