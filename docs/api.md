# API reference

The package is `gridops`. Numerical core modules contain no plotting or file
access, so they can be ported or tested with plain Python and NumPy. Raw data
loading is confined to `gridops.data`, and plotting is done in `examples/`.

## Quick start

Convertible and editable installs work with the same imports. The installed
package includes `data/raw/` inside `gridops/_data/raw/`.

```python
from gridops import adequacy, cascade, data, frequency, network

zero = frequency.ResponseParams(0.0, 0.0, 0.0, 10.0, 1.0)
trace = frequency.simulate_frequency(
    20.0,
    inertia_gva_s=210.0,
    demand_mw=29000.0,
    losses=(frequency.LossEvent(0.0, 737.0),),
    response=zero,
)
print(round(float(trace.frequency_hz.min()), 3))

units = data.load_rts_units()
load = data.load_rts_load_curve()
indices = adequacy.exact_adequacy(units, load)
print(round(indices["lole_hours_per_year"], 3), round(indices["eens_mwh_per_year"], 1))

case = network.parse_matpower(data.load_matpower_text())
ac = network.ac_power_flow(case)
print(ac["iterations"], round(ac["total_loss_mw"], 2))

operation = cascade.base_operation(case, load_scale=1.0)
result = cascade.simulate_cascade(
    case,
    generation_by_bus_mw=operation["generation_by_bus_mw"],
    load_by_bus_mw=operation["load_by_bus_mw"],
    outaged_branches=(10,),
)
print(round(result["load_shed_mw"], 1))
```

The prints are approximately `49.146`, `9.394 1176.3`, `4 44.53` and `68.0`.

## Frequency: `gridops.frequency`

- `LossEvent(time_s, loss_mw)` - positive values are lost generation/import.
- `StaticBlock(mw, trigger_hz=49.7, delivery_s=30.0, name="")` - one latched
  static response block with its own trigger and delivery time.
- `FrequencyTrigger(trigger_hz, change_mw, name="")` - one latched step
  change triggered by falling frequency; positive adds to net infeed.
- `ResponseParams(dynamic_mw, enhanced_mw, tau_dynamic_s, tau_enhanced_s,
  static_blocks=(), full_deviation_hz=0.5, delivery_scale=1.0)` - primary
  response. `static_blocks` is any tuple of `StaticBlock` objects.
  `scaled(scale)` changes delivery; `with_extra_fast_mw(mw)` adds response
  with the enhanced lag.
- `simulate_frequency(duration_s, *, inertia_gva_s, demand_mw, losses=(),
  response, lfdd_mw=0.0, lfdd_trigger_hz=48.8, triggers=(),
  f_initial_hz=50.0, f0_hz=50.0, dt_s=0.05, store_interval_s=None)` -
  fixed-step RK4 one-machine simulation returning `FrequencyTrace` with
  `times`, `frequency_hz`, response components, per-block static output,
  trigger times and metadata.
- `demand_damping_mw_per_hz(demand_mw)` - linear demand damping from 350 MW
  at 49.5 Hz for 29 GW.
- `analytic_no_response(times, *, inertia_gva_s, demand_mw, loss_mw,
  f0_hz=50.0, f_initial_hz=50.0)` - closed-form exponential check.
- `summarize_event(times_s, frequency_hz, *, threshold_hz=48.8,
  max_time_s=85.0)` - first nadir, minimum, time to threshold, end frequency.
- `first_nadir(times_s, frequency_hz, ...)` - helper for the first local
  minimum followed by recovery.
- `mae_against(times_s, model_hz, obs_times_s, obs_hz, max_time_s=85.0)` -
  mean absolute error.

## GB 2019 events: `gridops.gb2019`

- `response_components(services, conditions, date, mode="as_delivered")` -
  aggregate per-service values into dynamic, enhanced and static blocks;
  `mode` is `"as_held"` or `"as_delivered"`. 1 July scales the 9 August
  as-held mix by 1087/1022 as an assumption.
- `make_response(components, tau_dynamic_s, tau_enhanced_s,
  delivery_scale=1.0)` - build `ResponseParams`.
- `july1_scenario(services, conditions, f_initial_hz=50.0)` - 1 July 2019
  scenario dictionary using the assumed service scaling.
- `aug9_accounts(events, conditions)` - returns `timeline` and
  `operator_inputs` `EventAccount` objects. The operator account stores the
  -200 MW protection item as a 49.0 Hz `FrequencyTrigger`.
- `aug9_conditions(conditions, *, services=None, mode="as_delivered")` -
  inertia, demand, response and LFDD trigger.
- `calibrate_lags(observations, services, conditions, *, grid_dynamic_s=...,
  grid_enhanced_s=..., dt_s=0.1)` - coarse-grid lag calibration on 1 July;
  returns `(best, rows)`.
- `run_validation(...)` - runs one account with a `ResponseParams`, triggers,
  LFDD and observed samples, returning `(trace, metrics)`.
- `initial_slope_benchmark(...)` and `steady_state_droop_curve(...)` - the
  two naive benchmarks.
- `inertia_sweep(...)` - model inertia sweep with and without later losses.
- `extra_fast_response_to_hold_48_8(...)` - bisection for extra enhanced-lag
  response keeping frequency at or above 48.8 Hz.
- `rocof_conditional_experiment(...)` - 500 ms average-RoCoF conditioned
  trip experiment for the 430 MW block and inertia threshold.
- `verification_checks(...)` - analytic and step-halving checks.

## Adequacy: `gridops.adequacy`

- `capacity_outage_table(units)` - exact convolution returning `OutageTable`
  with `available_mw`, `probability`, `total_capacity_mw` and `rows()`.
- `exact_adequacy(units, load_curve_mw)` - exact LOLE and EENS, capacity
  states, peak load and total capacity.
- `simulate_year(rng, units, load_curve_mw)` - one chronological year.
- `sequential_monte_carlo(units, load_curve_mw, *, years=2000,
  seed=20190809, track_every=10)` - seeded simulation with annual samples,
  mean, standard deviation, 95% confidence interval and convergence history.
- `two_unit_hand_example()` - worked 100 MW/50 MW case.

## Network and dispatch: `gridops.network`

- `parse_matpower(text)` - parser returning `PowerCase` with `Bus`,
  `Generator` and `Branch` dataclasses; reads `baseMVA`, `bus`, `gen`,
  `branch`, `gencost` and `areas`.
- `connected_components(n_bus, edges)` - island detection.
- `build_dc_matrices(case, active_branches=None)` - returns active branches,
  `f_matrix`, `b_bus` and susceptances.
- `dc_power_flow(case, injections_mw, active_branches=None, *,
  balance_tol_mw=1e-4)` - solves DC flow per island and checks island
  balance.
- `ac_power_flow(case, *, tol=1e-8, max_iter=60, flat_start=True)` - polar
  Newton-Raphson AC power flow with Ybus, PV/PQ/slack handling and branch
  losses.
- `dispatch_lp(case, *, load_scale=1.0, active_branches=None,
  line_rating="rate_a", vom_usd_per_mwh=10000.0)` - HiGHS LP for linear
  redispatch and minimum load shedding with line limits.
- `branch_rating_map(case, active_branches=None)` - rating dictionary.

## Cascades: `gridops.cascade`

- `CascadeConfig(above_continuous_s=900.0, above_long_time_s=60.0,
  above_short_time_s=1.0, balance_tol_mw=1e-6, max_cascade_steps=200)` -
  overload-time rule and tolerance.
- `overload_duration_s(flow_mw, *, rate_a, rate_b, rate_c, config=...)` -
  trip time or `None`.
- `base_operation(case, *, load_scale=1.0, line_rating="rate_a",
  vom_usd_per_mwh=10000.0)` - LP dispatch converted to fixed per-bus
  generation and load inputs.
- `simulate_cascade(case, *, generation_by_bus_mw, load_by_bus_mw,
  outaged_branches=(), config=...)` - quasi-static cascade with island
  balancing, event log, final flows and conservation residual.
- `run_contingencies(case, operation, contingencies, *, config=...)` -
  summary rows for a list of outage tuples.
- `all_n1(case)` and `all_n2(case)` - enumerate all single and pair branch
  outages.

## Voltage cascade: `gridops.voltage`

- `two_bus_voltage_pu(p_pu, q_pu, b_pu, *, e_pu=1.02, x_pu=0.04)` - upper
  voltage root of the two-bus equation in per unit; raises `ValueError` when
  there is no solution.
- `two_bus_residual(v_pu, p_pu, q_pu, b_pu, *, e_pu=1.02, x_pu=0.04)` -
  residual of the two-bus voltage equation.
- `reactive_power_gvar(p_gw, v_kv, *, control_share=0.0,
  power_factor=0.98)` - reactive injection for fixed-power-factor and
  voltage-controlled plant.
- `solve_voltage_pu(p_gw, b_pu, *, control_share=0.0, power_factor=0.98,
  e_pu=1.02, x_pu=0.04, lower_pu=0.8, upper_pu=1.4, iterations=45)` -
  voltage-dependent reactive power solved by bisection.
- `VoltageConfig(...)` - frozen configuration with group sizes, thresholds,
  ramp, susceptance, reactor delays and timers; defaults reproduce the frozen
  teaching model.
- `VoltageTrace` - result with times, voltages, per-group trip times,
  `lost_gw`, `lost_mw`, `max_kv`, `initial_kv`, `reactors_connected` and
  `first_trip_s`.
- `simulate_voltage(config=None)` - 90 s cascade simulation with 0.1 s steps;
  solve voltage, update automatic reactor timers, then group trip timers.
- `MEASURE_OVERRIDES`, `apply_measure(config, measure)` and
  `run_measures(config=None)` - the named study measures and their first trip
  time, MW lost and maximum voltage.
- `robustness_configs(n=500, seed=2025)` - independent uniform random
  configurations for the robustness study.

The study script `examples/run_voltage_study.py` writes
`results/voltage_results.json` and the two voltage figures; the teaching page
is `docs/06_voltage_and_28_april.md`.

## Operation: `gridops.des`, `gridops.operators`, `gridops.crews`

- `des.EventQueue`, `des.ScheduledEvent`, `des.event_queue_hand_example()` -
  own binary-heap event queue ordered by time, priority and insertion.
- `des.DesConfig(operator="O0", seed=1, horizon_h=8736.0,
  load_offset_hour=0, branch_rate_multiplier=1.0, unit_failures=True,
  branch_failures=True, line_limits=True, n_crews=2, crew_travel_h=1.0,
  crew_queue_rule="fcfs", ramp_fraction_per_hour=0.5, overload_*_s=...,
  overload_reenergise_h=1.0, redispatch_interval_h=5/60)` -
  discrete-event operating run configuration. `overload_reenergise_h=None`
  selects the old full crew-repair case.
- `des.simulate_grid(case, fleet, branch_rows, load_curve_mw, config,
  *, model=None)` - simulate a year or storm week; returns EENS, generation
  cost, objective with VOLL and N-1 slack penalty, cascade counts, largest
  shed, crew statistics, hours with unmet N-1, redispatch and overload
  re-energisation counts.
- `des.goodness_of_check_config(...)` - branches perfect and line limits off.
- `operators.FleetUnit`, `operators.build_unit_fleet(case, unit_groups)` -
  map the 32 RTS unit groups to MATPOWER generator rows.
- `operators.OperatorModel(case, fleet, *, vom_usd_per_mwh=10000.0,
  ramp_fraction_per_hour=0.5, n1_slack_penalty_usd_per_mwh=1000.0)` - cached
  topology, DC flows, PTDF/LODF and dispatch. Methods: `dispatch(policy, ...,
  corrective=False, available_time_h=1.0, relaxed_branches=())` (corrective
  step can relax selected branches to `rate_b`), `redispatch_step(policy, ...,
  elapsed_h=...)` (one ramp-limited step toward the policy normal target),
  `merit_order_dispatch(...)`, `balance_islands(...)`, `topology(...)`,
  `flows(...)`, `ptdf_lodf(...)`, `max_n1_violation(...)`,
  `validate_lodf(...)`.
- `operators.CorrectiveInfeasible` - ramp-limited corrective LP could not
  meet line limits in time.
- `operators.redispatch_hand_example()` - two-step corrective and 5-minute
  redispatch hand example on a two-bus parallel-line case.
- `crews.CrewConfig(n_crews=2, travel_h=1.0, queue_rule="fcfs")`,
  `crews.RepairJob`, `crews.CrewPool`, `crews.crew_hand_example()` - finite
  repair crew queue with fixed travel and FCFS or largest-relief choice.

## Raw data loading: `gridops.data`

- `load_gb_frequency(date, raw_dir=None)` - one-second trace as
  `FrequencyRecord` with timestamps and NumPy frequency values.
- `load_gb_events(raw_dir=None)` - parsed timeline and operator model rows.
- `load_gb_response_services(raw_dir=None)` - per-service held and delivered
  response table for 9 August 2019.
- `load_system_conditions(raw_dir=None)` - conditions table by quantity.
- `load_rts_units(raw_dir=None)` - unit groups with derived forced outage
  rates and MTTF/MTTR for the operating simulation.
- `load_rts_load_curve(peak_mw=2850.0, raw_dir=None)` - 8,736-hour load curve.
- `load_rts_hourly_shapes(raw_dir=None)` - six hourly percentage shapes.
- `load_matpower_text(name=..., raw_dir=None)` - case file text.
- `load_branch_outage_data(raw_dir=None)` - area A branch outage labels,
  permanent outage rates and durations for the operating simulation.

## Constants and paths: `gridops.constants`

`DATA_DIR` resolves to `data/raw` in a repository checkout and to the raw data
bundled with the package otherwise. The example scripts write to the `results/`
and `docs/img/` folders of the repository they belong to. Other constants include the nominal
frequency, 350 MW demand effect, 48.8 Hz LFDD trigger, default 49.7 Hz static
trigger, 30 s static delivery and the RTS published references.

## Browser game data and package scope

The static browser game lives under `web/` and its JSON data and test vectors
are written to `web/data/` by:

```sh
python tools/export_game_vectors.py
```

That script reads the Python package, `data/raw/` and `results/` and writes
`network.json`, `gb2019.json`, `reference.json`, `vectors_frequency.json`,
`vectors_network.json`, `vectors_cascade.json` and
`vectors_storm_cascade.json` for the browser game. These exported files and the
rest of `web/` are **not** part of the `gridops` Python package, wheel or
source distribution; `MANIFEST.in` prunes `web/` and `tests_web/`, and the
wheel packages only `src/gridops` plus the raw data copied into
`gridops/_data/raw/` by `setup.py`.

The browser-side physics, game rules and tests live in `web/js/` and
`tests_web/`; run `node --test tests_web/*.test.mjs` from the repository root.
The game maps to the Python models and documents its simplifications and
fairness numbers in `docs/05_the_game.md`.
