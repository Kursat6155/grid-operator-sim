"""One-machine system frequency response.

The model is a single centre-of-inertia equation in megawatts:

$$\\frac{2E}{f_0}\\frac{df}{dt} = P_{response}(t) - L(t) + D(f_0 - f)$$

where $E$ is kinetic energy in MVA.s, $f_0 = 50$ Hz, $L$ is lost generation
or imports, and $D$ is the demand damping in MW/Hz. The module contains only
geometry-free numerics so that it can be translated to JavaScript without
change of concepts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .constants import (
    DEMAND_EFFECT_MW_AT_49_5_HZ,
    LFDD_TRIGGER_HZ,
    NOMINAL_FREQUENCY_HZ,
    REFERENCE_DEMAND_MW,
    RESPONSE_FULL_AT_DEVIATION_HZ,
    STATIC_DELIVERY_S,
    STATIC_TRIGGER_HZ,
)


def demand_damping_mw_per_hz(demand_mw: float) -> float:
    """Demand damping D scaled linearly from 350 MW at 49.5 Hz for 29 GW."""
    return (
        DEMAND_EFFECT_MW_AT_49_5_HZ
        / RESPONSE_FULL_AT_DEVIATION_HZ
        * (demand_mw / REFERENCE_DEMAND_MW)
    )


@dataclass(frozen=True)
class LossEvent:
    """Step change in net infeed; positive values are losses."""

    time_s: float
    loss_mw: float


@dataclass(frozen=True)
class StaticBlock:
    """A latched static response block with its own trigger and delivery time.

    The block activates the first time frequency falls to ``trigger_hz`` and
    then ramps linearly to ``mw`` over ``delivery_s`` seconds.
    """

    mw: float
    trigger_hz: float = STATIC_TRIGGER_HZ
    delivery_s: float = STATIC_DELIVERY_S
    name: str = ""

    def __post_init__(self) -> None:
        if self.mw < 0.0:
            raise ValueError("static block MW must be non-negative")
        if self.delivery_s <= 0.0:
            raise ValueError("static block delivery_s must be positive")


@dataclass(frozen=True)
class FrequencyTrigger:
    """A latched step change in net infeed triggered by falling frequency.

    ``change_mw`` is positive for added generation or disconnected demand and
    negative for an additional loss.
    """

    trigger_hz: float
    change_mw: float
    name: str = ""


@dataclass(frozen=True)
class ResponseParams:
    """Primary response quantities, time constants and static blocks.

    Dynamic and enhanced response are proportional to the frequency deviation,
    reaching full output at ``full_deviation_hz``. Both follow a first-order
    lag. Static response consists of any number of :class:`StaticBlock`
    objects, each with its own trigger, delivery time and MW. ``delivery_scale``
    multiplies all response blocks (for example 0.89 for a uniform delivery
    reduction); per-service delivery values can also be passed directly in the
    block MW.
    """

    dynamic_mw: float
    enhanced_mw: float
    tau_dynamic_s: float
    tau_enhanced_s: float
    static_blocks: tuple[StaticBlock, ...] = ()
    full_deviation_hz: float = RESPONSE_FULL_AT_DEVIATION_HZ
    delivery_scale: float = 1.0

    @property
    def static_mw(self) -> float:
        """Sum of the static block capacities before delivery scaling."""
        return float(sum(block.mw for block in self.static_blocks))

    def static_blocks_as_tuples(self) -> tuple[tuple[float, float, float, str], ...]:
        return tuple(
            (block.mw, block.trigger_hz, block.delivery_s, block.name)
            for block in self.static_blocks
        )

    def scaled(self, delivery_scale: float) -> ResponseParams:
        """Return a copy with a different response delivery scale."""
        return ResponseParams(
            dynamic_mw=self.dynamic_mw,
            enhanced_mw=self.enhanced_mw,
            tau_dynamic_s=self.tau_dynamic_s,
            tau_enhanced_s=self.tau_enhanced_s,
            static_blocks=self.static_blocks,
            full_deviation_hz=self.full_deviation_hz,
            delivery_scale=delivery_scale,
        )

    def with_extra_fast_mw(self, extra_mw: float) -> ResponseParams:
        """Add response with the calibrated enhanced (fast) lag."""
        return ResponseParams(
            dynamic_mw=self.dynamic_mw,
            enhanced_mw=self.enhanced_mw + extra_mw,
            tau_dynamic_s=self.tau_dynamic_s,
            tau_enhanced_s=self.tau_enhanced_s,
            static_blocks=self.static_blocks,
            full_deviation_hz=self.full_deviation_hz,
            delivery_scale=self.delivery_scale,
        )


@dataclass
class FrequencyTrace:
    """Frequency and response components on the integration grid."""

    times: np.ndarray
    frequency_hz: np.ndarray
    dynamic_mw: np.ndarray
    enhanced_mw: np.ndarray
    static_mw: np.ndarray
    static_block_mw: np.ndarray
    lfdd_mw: np.ndarray
    net_loss_mw: np.ndarray
    static_trigger_time_s: float | None
    static_trigger_times_s: tuple[float | None, ...]
    lfdd_trigger_time_s: float | None
    trigger_times_s: tuple[float | None, ...]
    dt_s: float
    inertia_gva_s: float
    demand_mw: float
    metadata: dict = field(default_factory=dict)


def _forcing_at(losses: tuple[LossEvent, ...], t: float) -> float:
    return float(sum(event.loss_mw for event in losses if event.time_s <= t + 1e-9))


def _clip_deviation(deviation_hz: float, full_deviation_hz: float) -> float:
    if full_deviation_hz <= 0.0:
        raise ValueError("full_deviation_hz must be positive")
    return min(max(deviation_hz / full_deviation_hz, 0.0), 1.0)


def simulate_frequency(
    duration_s: float,
    *,
    inertia_gva_s: float,
    demand_mw: float,
    losses: tuple[LossEvent, ...] = (),
    response: ResponseParams,
    lfdd_mw: float = 0.0,
    lfdd_trigger_hz: float = LFDD_TRIGGER_HZ,
    triggers: tuple[FrequencyTrigger, ...] = (),
    f_initial_hz: float = NOMINAL_FREQUENCY_HZ,
    f0_hz: float = NOMINAL_FREQUENCY_HZ,
    dt_s: float = 0.05,
    store_interval_s: float | None = None,
) -> FrequencyTrace:
    """Integrate the frequency equation with fixed-step classical RK4.

    Loss events change the forcing at the first fixed grid point at or after
    their timestamp. Response lags, response saturation and demand damping are
    integrated continuously. Static blocks, low frequency demand disconnection
    and additional frequency triggers are latched when the grid frequency
    crosses their trigger and turn on from that step onward.
    """
    if dt_s <= 0.0:
        raise ValueError("dt_s must be positive")
    if inertia_gva_s <= 0.0:
        raise ValueError("inertia_gva_s must be positive")
    n_steps = int(round(duration_s / dt_s))
    if abs(n_steps * dt_s - duration_s) > 1e-9 * max(1.0, duration_s):
        raise ValueError("duration_s must be an integer multiple of dt_s")

    e_mva_s = inertia_gva_s * 1000.0
    damping = demand_damping_mw_per_hz(demand_mw)
    k_inertia = f0_hz / (2.0 * e_mva_s)
    scale = response.delivery_scale
    dyn_cap = response.dynamic_mw * scale
    enh_cap = response.enhanced_mw * scale
    tau_dyn = response.tau_dynamic_s
    tau_enh = response.tau_enhanced_s
    blocks = response.static_blocks
    n_blocks = len(blocks)
    block_caps = [block.mw * scale for block in blocks]
    block_rates = [
        cap / block.delivery_s if block.delivery_s > 0 else 0.0
        for cap, block in zip(block_caps, blocks)
    ]
    block_thresholds = [block.trigger_hz - f0_hz for block in blocks]
    store_stride = (
        1
        if store_interval_s is None
        else max(1, int(round(store_interval_s / dt_s)))
    )

    x = f_initial_hz - f0_hz
    p_dyn = 0.0
    p_enh = 0.0
    p_blocks = [0.0] * n_blocks
    block_on = [False] * n_blocks
    block_trigger: list[float | None] = [None] * n_blocks
    trigger_on = [False] * len(triggers)
    trigger_trigger: list[float | None] = [None] * len(triggers)
    lfdd_on = False
    lfdd_trigger: float | None = None
    lfdd_threshold = lfdd_trigger_hz - f0_hz

    times: list[float] = []
    freqs: list[float] = []
    dyn_hist: list[float] = []
    enh_hist: list[float] = []
    static_hist: list[float] = []
    block_hist: list[list[float]] = [[] for _ in range(n_blocks)]
    lfdd_hist: list[float] = []
    loss_hist: list[float] = []

    def record(t: float, loss_mw: float) -> None:
        times.append(t)
        freqs.append(f0_hz + x)
        dyn_hist.append(p_dyn)
        enh_hist.append(p_enh)
        static_hist.append(sum(p_blocks))
        for j, value in enumerate(p_blocks):
            block_hist[j].append(value)
        lfdd_hist.append(lfdd_mw if lfdd_on else 0.0)
        loss_hist.append(loss_mw)

    def derivative(
        state: tuple[float, ...],
        loss_mw: float,
        injection_mw: float,
        active_blocks: list[bool],
    ) -> tuple[float, ...]:
        xv = state[0]
        pd = state[1]
        pe = state[2]
        statics = state[3:]
        deviation = -xv
        frac = _clip_deviation(deviation, response.full_deviation_hz)
        target_dyn = dyn_cap * frac
        target_enh = enh_cap * frac
        dx = k_inertia * (
            pd + pe + sum(statics) + injection_mw - loss_mw - damping * xv
        )
        dpd = (target_dyn - pd) / tau_dyn
        dpe = (target_enh - pe) / tau_enh
        derivs = [dx, dpd, dpe]
        for j in range(n_blocks):
            if active_blocks[j] and statics[j] < block_caps[j] and block_rates[j] > 0.0:
                derivs.append(block_rates[j])
            else:
                derivs.append(0.0)
        return tuple(derivs)

    loss_mw = _forcing_at(losses, 0.0)
    record(0.0, loss_mw)
    state: list[float] = [x, p_dyn, p_enh] + p_blocks
    for k in range(1, n_steps + 1):
        t = (k - 1) * dt_s
        loss_mw = _forcing_at(losses, t)
        x = state[0]
        for j in range(n_blocks):
            if not block_on[j] and x <= block_thresholds[j]:
                block_on[j] = True
                block_trigger[j] = t
        injection_mw = 0.0
        if not lfdd_on and lfdd_mw != 0.0 and x <= lfdd_threshold:
            lfdd_on = True
            lfdd_trigger = t
        if lfdd_on:
            injection_mw += lfdd_mw
        for idx, trigger in enumerate(triggers):
            if not trigger_on[idx] and x <= trigger.trigger_hz - f0_hz:
                trigger_on[idx] = True
                trigger_trigger[idx] = t
            if trigger_on[idx]:
                injection_mw += trigger.change_mw
        current = tuple(state)
        deriv_inputs = (loss_mw, injection_mw, block_on)
        k1 = derivative(current, *deriv_inputs)
        s2 = tuple(current[i] + 0.5 * dt_s * k1[i] for i in range(len(current)))
        k2 = derivative(s2, *deriv_inputs)
        s3 = tuple(current[i] + 0.5 * dt_s * k2[i] for i in range(len(current)))
        k3 = derivative(s3, *deriv_inputs)
        s4 = tuple(current[i] + dt_s * k3[i] for i in range(len(current)))
        k4 = derivative(s4, *deriv_inputs)
        state = [
            current[i]
            + dt_s / 6.0 * (k1[i] + 2.0 * k2[i] + 2.0 * k3[i] + k4[i])
            for i in range(len(current))
        ]
        state[1] = min(max(state[1], 0.0), max(dyn_cap, 0.0))
        state[2] = min(max(state[2], 0.0), max(enh_cap, 0.0))
        for j in range(n_blocks):
            state[3 + j] = min(max(state[3 + j], 0.0), max(block_caps[j], 0.0))
        x = state[0]
        p_dyn = state[1]
        p_enh = state[2]
        p_blocks = list(state[3:])
        t_next = k * dt_s
        if k % store_stride == 0 or k == n_steps:
            record(t_next, _forcing_at(losses, t_next))

    block_matrix = (
        np.asarray(block_hist, dtype=float)
        if n_blocks > 0
        else np.zeros((0, len(times)), dtype=float)
    )
    earliest_static = (
        min((v for v in block_trigger if v is not None), default=None)
        if n_blocks > 0
        else None
    )
    return FrequencyTrace(
        times=np.asarray(times, dtype=float),
        frequency_hz=np.asarray(freqs, dtype=float),
        dynamic_mw=np.asarray(dyn_hist, dtype=float),
        enhanced_mw=np.asarray(enh_hist, dtype=float),
        static_mw=np.asarray(static_hist, dtype=float),
        static_block_mw=block_matrix,
        lfdd_mw=np.asarray(lfdd_hist, dtype=float),
        net_loss_mw=np.asarray(loss_hist, dtype=float),
        static_trigger_time_s=earliest_static,
        static_trigger_times_s=tuple(block_trigger),
        lfdd_trigger_time_s=lfdd_trigger,
        trigger_times_s=tuple(trigger_trigger),
        dt_s=dt_s,
        inertia_gva_s=inertia_gva_s,
        demand_mw=demand_mw,
    )


def analytic_no_response(
    times: np.ndarray,
    *,
    inertia_gva_s: float,
    demand_mw: float,
    loss_mw: float,
    f0_hz: float = NOMINAL_FREQUENCY_HZ,
    f_initial_hz: float = NOMINAL_FREQUENCY_HZ,
) -> np.ndarray:
    """Closed-form frequency for a single step loss with demand damping only."""
    damping = demand_damping_mw_per_hz(demand_mw)
    e_mva_s = inertia_gva_s * 1000.0
    t = np.asarray(times, dtype=float)
    x0 = f_initial_hz - f0_hz
    if damping == 0.0:
        return f_initial_hz - f0_hz * loss_mw / (2.0 * e_mva_s) * t
    decay = damping * f0_hz / (2.0 * e_mva_s)
    x_ss = x0 - loss_mw / damping
    return f0_hz + x_ss + (x0 - x_ss) * np.exp(-decay * t)


def resample_trace(trace: FrequencyTrace, sample_times_s: np.ndarray) -> np.ndarray:
    """Linearly interpolate the simulated frequency onto sample times."""
    return np.interp(np.asarray(sample_times_s, dtype=float), trace.times, trace.frequency_hz)


def first_nadir(
    times_s: np.ndarray,
    frequency_hz: np.ndarray,
    *,
    min_fall_hz: float = 0.05,
    min_rise_hz: float = 0.02,
    window_s: float = 2.0,
) -> tuple[float, float]:
    """First local minimum followed by a recovery of at least ``min_rise_hz``.

    A local minimum must be at least ``min_fall_hz`` below the first sample.
    Local comparisons use a window of about +/-``window_s`` seconds, with the
    half-width converted to samples from the sample spacing.
    """
    f = np.asarray(frequency_hz, dtype=float)
    t = np.asarray(times_s, dtype=float)
    n = len(f)
    if n == 0:
        raise ValueError("empty trace")
    if n > 1:
        step = float(np.median(np.diff(t)))
        half_window = max(1, int(round(window_s / step)))
    else:
        half_window = 1
    for i in range(half_window, n - half_window):
        window = f[i - half_window : i + half_window + 1]
        if f[i] <= window.min() + 1e-12 and f[i] < f[0] - min_fall_hz:
            if np.max(f[i:]) >= f[i] + min_rise_hz:
                return float(t[i]), float(f[i])
    idx = int(np.argmin(f))
    return float(t[idx]), float(f[idx])


def summarize_event(
    times_s: np.ndarray,
    frequency_hz: np.ndarray,
    *,
    threshold_hz: float = LFDD_TRIGGER_HZ,
    max_time_s: float = 85.0,
) -> dict:
    """Compute nadir, minimum, threshold crossing time and end frequency.

    The series is used at its own resolution after restricting it to
    ``0..max_time_s``. Crossings of ``threshold_hz`` are linearly interpolated
    between the bracket samples.
    """
    t_all = np.asarray(times_s, dtype=float)
    f_all = np.asarray(frequency_hz, dtype=float)
    mask = (t_all >= 0.0) & (t_all <= max_time_s + 1e-9)
    t = t_all[mask]
    f = f_all[mask]
    if len(t) < 2:
        raise ValueError("trace has fewer than two samples in the window")
    nadir_time, nadir_hz = first_nadir(t, f)
    min_idx = int(np.argmin(f))
    crossing = np.where(f <= threshold_hz)[0]
    cross_time = float(t[crossing[0]]) if len(crossing) else None
    cross_interp = None
    if len(crossing):
        j = int(crossing[0])
        if j > 0 and f[j - 1] > threshold_hz and f[j] < f[j - 1]:
            frac = (f[j - 1] - threshold_hz) / (f[j - 1] - f[j])
            cross_interp = float(t[j - 1] + frac * (t[j] - t[j - 1]))
        else:
            cross_interp = float(t[j])
    return {
        "first_nadir_hz": nadir_hz,
        "first_nadir_time_s": nadir_time,
        "minimum_hz": float(f[min_idx]),
        "minimum_time_s": float(t[min_idx]),
        "time_to_48_8_s": cross_time,
        "time_to_48_8_interp_s": cross_interp,
        "end_hz": float(f[-1]),
        "n_samples": int(len(t)),
    }


def mae_against(
    times_s: np.ndarray,
    model_hz: np.ndarray,
    obs_times_s: np.ndarray,
    obs_hz: np.ndarray,
    *,
    max_time_s: float = 85.0,
) -> float:
    """Mean absolute error between model and observed frequency over 0..85 s."""
    t_obs = np.asarray(obs_times_s, dtype=float)
    f_obs = np.asarray(obs_hz, dtype=float)
    mask = (t_obs >= 0.0) & (t_obs <= max_time_s + 1e-9)
    t_obs = t_obs[mask]
    f_obs = f_obs[mask]
    f_model = np.interp(t_obs, np.asarray(times_s, dtype=float), np.asarray(model_hz, dtype=float))
    return float(np.mean(np.abs(f_model - f_obs)))
