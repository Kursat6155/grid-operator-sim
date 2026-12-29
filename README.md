# Grid Operator Simulator: Frequency, Voltage and Blackouts

A tested Python package for power-grid frequency response, adequacy, power flow, cascading outages and a year of grid operation with open data.

[![CI](https://github.com/Kursat6155/grid-operator-sim/actions/workflows/ci.yml/badge.svg)](https://github.com/Kursat6155/grid-operator-sim/actions/workflows/ci.yml)
[![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)

Open power-grid operation models: system frequency response, generating
adequacy, DC/AC power flow, cascading line outages and a year of
discrete-event operation with repair crews and operator policies, all from
first principles with open data.

**[▶ Play the browser game: Keep the Lights On](https://kursat6155.github.io/grid-operator-sim/)** (free, no sign-up). New level: the 28 April 2025 overvoltage cascade.

[![One overloaded line trips, two more follow, and 307 MW of demand is cut](docs/img/game.gif)](https://kursat6155.github.io/grid-operator-sim/)

*Level 4 with nobody acting: one overloaded line trips, two more follow, and
307 MW of demand (10.8%) is cut. Can you stop it?*

## What it does and what it finds

What does it take to keep a power grid alive when things break? This package
tests a one-machine frequency model against two recorded 2019 Great Britain
events, reproduces the IEEE RTS-79 adequacy benchmark, solves DC and AC power
flows with cascades on the 24-bus RTS network, and runs a year or storm week
of discrete-event operation where no-action, corrective and preventive
operator policies face the same seeds. It is a transparent, tested baseline,
not a claim to be the first or the only such model.

![Measured and simulated frequency for the two 2019 GB events](docs/img/frequency_validation.png)

- **Frequency:** with the published reserves and timeline losses, the 9
  August model reaches a minimum of 49.17 Hz against the measured 48.79 Hz;
  about 380 MW of extra losses inferred by the operator close the gap (the
  operator-inputs run reaches 48.8 Hz with MAE 0.0495 Hz).
- **Adequacy:** capacity-outage convolution reproduces the published IEEE
  RTS-79 expected energy not supplied of 1,176.3 MWh/yr and 9.394 h/yr loss
  of load expectation; a 300-year sequential simulation gives 1,205 MWh/yr
  with a 95% bootstrap interval [883, 1,563].
- **Cascades:** at annual peak, 1 of 38 single line outages and 77 of 703
  line-outage pairs shed load; six or more pairs tie as worst at 1,023 MW.
- **Operation:** keeping the grid safe against any single line failure (N-1)
  costs 0.923 million USD/yr more in ordinary years and avoids only 8.7
  MWh/yr, because 1,651 of the 1,807 MWh/yr unserved (about 91%) comes from
  generation shortage, not from lines. With 50 times the usual line failure rate it
  avoids 155.9 MWh in a single week, and it pays for itself if such weeks
  occur more often than about 0.68 times per year.
- **Voltage:** in a small teaching model of the 28 April 2025 overvoltage
  cascade in Spain and Portugal, a reactor command given at 15 s saves the
  system and the same command at 20 s loses all 5.01 GW, although the voltage
  still looks normal. When the assumed numbers are varied over 500 cases, the
  cascade share is 56.0% with no action, 44.6% with that early command and
  1.4% when half of the plants control voltage.

## About the browser game

The game uses the same equations and exported data as the Python package. It
has six scored levels (demand balance, a 1,000 MW loss, 9 August 2019, the
RTS-24 network, a storm week and the 28 April 2025 overvoltage cascade) plus a
free sandbox. It is plain HTML, CSS and ES modules, with no build step, no
libraries and no sound.

How each level maps to the Python model, the fairness numbers from the
headless tests and what is simplified are in
[docs/05_the_game.md](docs/05_the_game.md). The exported browser data in
`web/data/` is not part of the Python package; check it against the Python
model with `python tools/export_game_vectors.py --check` and regenerate it with
`python tools/export_game_vectors.py`.

## Why

Grid2Op and classroom balance games each cover one part of operation. This
repository connects the parts on open data:

1. A one-machine frequency model with inertia, dynamic and enhanced response,
   separate latched static blocks and low-frequency demand disconnection,
   checked against two recorded GB events and an analytic solution.
2. An adequacy benchmark that reproduces the published IEEE RTS-79 indices
   and a sequential simulation that converges to them.
3. A DC network with a hand-written B-matrix, an AC Newton cross-check, a
   HiGHS redispatch and minimum load-shedding LP, and a ratings-based cascade
   over every N-1 and N-2 branch outage.
4. A discrete-event operating year with unit and branch failures, hourly
   load, line overload timers, repair crews and three operator policies with
   common random numbers.

The core functions are pure numerical code without plotting or file access and
are shared with the browser game and tested against the same vectors.

## Install

Python 3.10 or newer is required.

```bash
pip install git+https://github.com/Kursat6155/grid-operator-sim
```

For development, clone the repository and run:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

The raw data are packaged with the distribution, so the installed package
works outside the repository checkout.

## Quickstart

```python
from gridops import adequacy, cascade, data, frequency, network

zero = frequency.ResponseParams(0.0, 0.0, 10.0, 1.0)
trace = frequency.simulate_frequency(
    20.0,
    inertia_gva_s=210.0,
    demand_mw=29000.0,
    losses=(frequency.LossEvent(0.0, 737.0),),
    response=zero,
)
print(round(float(trace.frequency_hz.min()), 3))       # 49.146

units = data.load_rts_units()
load = data.load_rts_load_curve()
indices = adequacy.exact_adequacy(units, load)
print(round(indices["lole_hours_per_year"], 3))        # 9.394
print(round(indices["eens_mwh_per_year"], 1))          # 1176.3

case = network.parse_matpower(data.load_matpower_text())
ac = network.ac_power_flow(case)
print(ac["iterations"], round(ac["total_loss_mw"], 2))  # 4 44.53

operation = cascade.base_operation(case, load_scale=1.0)
result = cascade.simulate_cascade(
    case,
    generation_by_bus_mw=operation["generation_by_bus_mw"],
    load_by_bus_mw=operation["load_by_bus_mw"],
    outaged_branches=(10,),
)
print(round(result["load_shed_mw"], 1))                 # 68.0
```

## Features

- **Frequency:** fixed-step RK4 one-machine physics, demand damping from the
  350 MW at 49.5 Hz figure, dynamic and enhanced response, any number of
  latched static blocks with separate trigger, delivery time and MW, LFDD at
  48.8 Hz, lag calibration on 1 July 2019, timeline and operator-input
  accounts, as-held and as-delivered response, naive benchmarks, analytic and
  step-halving checks.
- **What-if studies:** inertia from 100 to 300 GVA.s with and without later
  losses, bisection for extra fast response, and a 500 ms average-RoCoF
  conditional trip experiment for the 430 MW block.
- **Adequacy:** exact capacity-outage convolution over 32 RTS units and a
  8,736-hour load curve, published-value reproduction, 2000-year seeded
  sequential Monte Carlo with 95% confidence intervals and a two-unit hand
  example.
- **Network:** own small MATPOWER parser for the 24-bus RTS case, DC power
  flow with island support, polar AC Newton power flow, hand 3-bus solution
  and DC-versus-AC line-error validation.
- **Dispatch and cascades:** HiGHS linear redispatch and minimum load
  shedding with line limits and a value of lost load; ratings-based line
  overload timers; island balancing by proportional shedding or generation
  tripping; all N-1 and N-2 branch outages with conservation checks and worst
  pair tables.
- **Operating year:** own binary-heap event queue, 32-unit outage/repair
  model, branch permanent outages and repairs, hourly load, overload timers,
  fixed 1.0 h re-energisation after an overload trip without a crew, 5-minute
  redispatch steps after corrective action, finite repair crews with queue
  rules, O0 no-action reference, O1 corrective and O2 soft N-1 preventive
  operators, LODF validation, ramp, crew and re-energisation sensitivity,
  ordinary-year and storm-week comparisons with paired bootstrap confidence
  intervals over 40 ordinary years and 100 storm weeks for O1 and O2.
- **Reproducibility:** every documented number is checked against
  `results/*.json|csv` by `tools/check_readme.py`; figures are generated by
  scripts in `examples/`.

## Assumptions and limitations

- **Frequency is a one-machine equivalent.** It has no spatial separation,
  voltage dynamics, governor dead bands, secondary response or recovery.
  Dynamic and enhanced response share one proportional shape and differ only
  by lag. The static blocks use the published 49.6 Hz / 1 s and 49.7 Hz / 30 s
  services; LFDD is a single step.
- **Frequency calibration and revision.** The 1 July service split is an
  assumption (the 9 August as-held mix scaled by 1087/1022). The lags are set
  on 1 July only, but an earlier version used one lumped static block and gave
  a deceptively good 9 August MAE of 0.039 Hz at 89% delivery because two
  errors cancelled; the static triggers were corrected from the published
  response-services table after the trace had been seen. The 9 August event
  is therefore not an untouched hold-out for the static blocks. With published
  reserves and timeline losses the model reaches 49.17 Hz, not 48.8 Hz; about
  380 MW of further losses inferred by the operator are needed, so the
  operator-inputs run is an explanation, not a prediction. The inertia and
  extra-response what-ifs are model results.
- **Adequacy ignores the network.** Units have two states with independent
  outages, load is deterministic, and the Monte Carlo interval covers
  sampling error only. Published RTS-79 LOLE and EENS are matched to
  rounding.
- **DC and AC network models.** DC ignores resistance, losses, reactive
  power and voltage limits. The AC Newton check has no reactive-limit
  enforcement. DC-versus-AC errors are typical 1.46 MW and worst 10.70 MW on
  this case.
- **LP and cascade choices.** The network LP linearises generation cost to
  the `c1` coefficient and uses a fixed VOLL of 10,000 USD/MWh. The cascade
  uses documented overload times of 900 s, 60 s and 1 s for the three ratings
  and balances islands instantly without operator redispatch. Only branch
  outages are enumerated; worst pairs tie.
- **Operating model.** Units are dispatchable down to zero (no commitment),
  repair durations are exponential means from the branch table, crew travel
  is a fixed 1.0 h, and the largest-relief queue uses a stated heuristic. A
  line tripped by an overload relay is re-energised after a fixed 1.0 h
  without a crew; the 0.25-4 h and full-repair sensitivity shows that the
  O0 no-action reference depends mostly on this assumption, so O0 is shown
  as a "what if nobody acts" reference and never as a headline. Corrective
  action uses a two-step rule (below `rateB` before the 60 s timer, then
  below `rateA` before the 900 s timer) and discrete 5-minute redispatch
  events rather than a continuous trajectory. The O2 N-1 rows are soft with
  a 1,000 USD/MWh slack penalty, well below the 10,000 USD/MWh value of lost
  load, and O2 reports hours with unmet N-1. The N-1 preventive LP skips the
  radial 7-8 outage because its LODF denominator is zero; LODF matches full
  recomputation on the other 37 outages.
- **Sampling.** Ordinary-year, storm-week and sensitivity intervals are 95%
  bootstrap percentile intervals (2,000 resamples), not normal intervals
  clipped at zero. Runs use 40 ordinary years and 100 storm weeks per
  multiplier for O1 and O2, 8 ordinary years and 30 storm weeks for the O0
  reference, 40 storm weeks for ramp and crew sensitivity, 4 ordinary seeds
  for overload re-energisation sensitivity, and 300 years for the adequacy
  check; all counts are in `results/des_results.json`.
- **Schematic figure.** Bus coordinates in the network map are fixed
  schematic positions, not geographic positions; parallel lines between the
  same buses overlap on the map.
- **Data limitations.** Two events are a small validation set; the frequency
  trace is sampled once per second and some report values are estimates.
  Sources, licences and neutral-treatment notes are in `docs/data.md`.
- **Voltage model.** The 28 April 2025 page is a frozen two-bus teaching
  model with chosen trip thresholds and assumed electrical parameters; matching
  the three reported trip times is not validation, and it omits the full
  network, voltage dynamics and protection details.

Full details, worked examples, figures and limitations are in `docs/`.

## Reading path

1. [docs/00_basics.md](docs/00_basics.md) - plain ideas, units and worked
   examples for all models.
2. [docs/01_frequency.md](docs/01_frequency.md) - frequency model, 2019 GB
   events, calibration, revision, timeline and operator accounts, what-ifs.
3. [docs/02_adequacy.md](docs/02_adequacy.md) - two-unit hand example,
   outage convolution, RTS-79 benchmark and sequential Monte Carlo.
4. [docs/03_network_and_cascades.md](docs/03_network_and_cascades.md) -
   three-bus DC solution, AC Newton check, redispatch LP, cascade rule, N-1
   and N-2 results.
5. [docs/04_operating_the_grid.md](docs/04_operating_the_grid.md) - event
   queue and crew hand examples, operator policies, crews, adequacy check,
   ordinary-year and storm-week results.
6. [docs/06_voltage_and_28_april.md](docs/06_voltage_and_28_april.md) -
   overvoltage cascade model, two-bus hand example, 28 April 2025 event
   slides, results, robustness and limits.
7. [docs/data.md](docs/data.md) - sources, processing and data limitations.
8. [docs/05_the_game.md](docs/05_the_game.md) - the browser game: level
   mappings, fairness tests, simplifications and exercises.
9. [docs/api.md](docs/api.md) - public API reference.

Prerequisites: secondary-school algebra for the basics, frequency and
adequacy pages; matrices and linear programming for the network, cascade and
operating pages. Python is used for the reproducible checks.

## Data sources and licences

- **NESO System Frequency Data**, July and August 2019 one-second traces,
  NESO Open Data Licence. Supported by National Energy SO Open Data.
- **National Grid ESO, Technical Report on the events of 9 August 2019**
  (6 September 2019), including appendix Q17 response-service values,
  transcribed by hand; the report is not redistributed.
- **IEEE PES Power Grid Library v23.07**, `pglib_opf_case24_ieee_rts.m`,
  CC BY 4.0, (c) 1979 IEEE.
- **IEEE Reliability Test System 1979**, unit and load tables, and area A
  branch outage rates, durations and labels from the University of Washington
  archive.

See `data/README.md` for the full source list and licence notes. The code is
MIT licensed (`LICENSE`).

## Project structure

```text
grid-operator-sim/
├── data/raw/                  # untouched input CSV and MATPOWER files
├── docs/                      # teaching pages, API reference and figures
├── examples/                  # scripts that generate results and figures
├── results/                   # generated JSON and CSV outputs
├── src/gridops/               # package source
├── tests/                     # pytest suite
├── tests_web/                 # dependency-free node tests for the game
├── tools/check_readme.py      # checks documented numbers against results
├── tools/export_game_vectors.py  # writes web/data JSON for the browser game
├── web/                       # static browser game (not part of the Python package)
├── CHANGELOG.md
├── CITATION.cff
├── CONTRIBUTING.md
├── LICENSE
├── MANIFEST.in
├── pyproject.toml
└── setup.py                   # packages raw data into the build
```

## Related projects

- [balance-the-shortest-pole](https://github.com/Kursat6155/balance-the-shortest-pole): balance a shrinking pole and compare with the proven limit for your reaction time
- [simulations-that-lie](https://github.com/Kursat6155/simulations-that-lie): two simulations, one with wrong physics; a [browser game](https://kursat6155.github.io/simulations-that-lie/) and eight bugs to repair in Python.
- [power-systems-notebooks](https://github.com/Kursat6155/power-systems-notebooks): load flow, short circuit, economic dispatch and reliability from first principles, in five notebooks.
- [microgrid-energy-manager](https://github.com/Kursat6155/microgrid-energy-manager): rules, optimisation and reinforcement learning compared on one microgrid and one unseen year.
- [pde-lab](https://github.com/Kursat6155/pde-lab): heat and wave equations from hand calculation to a buried power cable.
- [guard-the-grid](https://github.com/Kursat6155/guard-the-grid): stop false meter readings that no alarm can see, at the lowest possible price
- [fewer-lines-more-power](https://github.com/Kursat6155/fewer-lines-more-power): switch off power lines and deliver more, with a proven maximum

All projects by topic: [topic explorer](https://kursat6155.github.io/strategos-portfolio/).

## Related simulations

- [PID Control](https://eigenarium.com/en/sim/pid-control/): proportional and integral action, the idea behind frequency control.

[Eigenarium](https://eigenarium.com/en/) is my free, open collection of interactive science simulations.

## Contributing

Contributions are welcome; please read `CONTRIBUTING.md` and open an issue
before a large change. Run `ruff check .`, `pytest -q`,
`python tools/check_readme.py` and `node --test tests_web/*.test.mjs` before
opening a pull request.

## Citation

If you use this software, cite it as below or use `CITATION.cff`:

```bibtex
@software{deniz_grid_operator_sim_2026,
  author  = {Deniz, Kürşat},
  title   = {grid-operator-sim},
  year    = {2026},
  version = {0.2.0},
  license = {MIT},
  url     = {https://github.com/Kursat6155/grid-operator-sim}
}
```

## Author

**Kürşat Deniz** - [GitHub](https://github.com/Kursat6155) -
[website](https://kursatdeniz.me)
