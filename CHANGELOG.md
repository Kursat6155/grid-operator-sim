# Changelog

## 0.2.0 - 2026-12-29

- Frozen two-bus voltage model in `gridops.voltage`: upper-root formula,
  bisection with voltage-dependent reactive power, manual and automatic
  reactors, protection thresholds, group trip timers and a 90 s cascade
  simulation.
- Voltage study `examples/run_voltage_study.py` and
  `results/voltage_results.json`: measures (no action, voltage control,
  protection review, automatic reactors and manual commands), latest safe
  manual command time, and 500-case seeded robustness study with two figures.
- `docs/06_voltage_and_28_april.md` with the two-bus hand example, event
  slide references, model choices, results, robustness, limits and exercises;
  README, API reference, tests and release metadata updated to 0.2.0.
- Browser game level 6 "28 April 2025": `web/js/physics/voltage.js` ported
  from `gridops.voltage`, exported `web/data/vectors_voltage.json` with the
  model parameters and 12 study measures at 1 s spacing, and the level rules
  in `web/js/game/apr28.js` (600-unit pre-start budget, free reactor commands
  during the run, win at 355 MW lost or less within budget). The screen has a
  400-450 kV chart with 420 and 435 kV limits, clock time labels, trip markers
  and reported ticks, live MW readouts, result explanations and the teaching
  disclaimer with links to the ENTSO-E briefing and `docs/06`.
- Documentation, home page, progress counts and tests updated for six scored
  levels and the level 6 pre-start plan table in `docs/05_the_game.md`.

## 0.1.0 - 2026-12-24

- One-machine frequency model with dynamic, enhanced, multiple latched static
  response blocks and low-frequency demand disconnection, fixed-step RK4
  integration, analytic verification, step-halving checks and two 2019 GB
  event studies.
- Calibration of the two response lags on the 1 July 2019 loss, timeline and
  operator-input accounts for 9 August 2019 with as-held and as-delivered
  service values, naive benchmarks, inertia sweep, extra-response bisection
  and a RoCoF-conditional trip experiment. Static response was revised from
  one lumped block to the published 49.6 Hz / 1 s and 49.7 Hz / 30 s blocks;
  the revision is documented with its effect on the 9 August comparison.
- IEEE RTS-79 adequacy: exact capacity outage convolution, 8,736-hour load
  curve, sequential Monte Carlo with confidence intervals and a two-unit
  hand example.
- MATPOWER parser, DC power flow, AC Newton-Raphson power flow, HiGHS
  redispatch and load-shedding LP, ratings-based cascading outage simulation
  for all N-1 and N-2 branch outages at peak and stressed load.
- Discrete-event operating model with an own event queue, unit and branch
  outages and repairs, hourly load, overload timers, finite repair crews with
  queue rules, O0/O1/O2 operators, LODF validation, soft N-1 preventive LP,
  ordinary-year and storm-week experiments, ramp and crew sensitivity, and an
  adequacy check against the exact RTS result.
- Overload-trip re-energisation after a fixed 1.0 h without a crew (with
  0.25-4 h and full-repair sensitivity and O0 presented as a what-if
  reference), two-step corrective limits below rate B then rate A with
  5-minute redispatch events, soft N-1 slack at 1,000 USD/MWh with unmet
  N-1 hours reported, ordinary-year EENS split into generation shortage and
  network-related parts, 40 ordinary years and 100 storm weeks for O1/O2,
  bootstrap percentile intervals, money break-even analysis, two-panel
  trade-off figure and repositioned frequency figure labels.
- Tests, figures, teaching pages, data documentation and an automated check
  of documented numbers against results.
- Browser game "Keep the Lights On" in `web/`: scored levels and a free
  sandbox on the same frequency, network, cascade and operator data as the
  Python package, playable with mouse, touch or keyboard, with light and dark
  themes and progress stored only in the browser.
- Game checks: exported vectors compared with Python, reference players with
  and without human reaction limits, result sentences, map-label geometry and
  a tolerance-based export check in CI.
- `docs/05_the_game.md` with the mapping from each level to the model, the
  fairness numbers, simplifications and exercises.
- Overload timers: a line whose loading jumps to a higher tier trips at the
  current time at the earliest, and a flow within 1 kW of a rating counts as on
  the rating. Tests cover both rules.
