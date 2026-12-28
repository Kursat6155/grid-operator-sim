# Keep the Lights On: the browser game

**Keep the Lights On** is a static browser game on the same equations and
exported data as the Python package. Play it at
<https://kursat6155.github.io/grid-operator-sim/> or serve the `web/` folder
from any static HTTP server:

```bash
python3 -m http.server 8000 --directory web
```

The game is plain HTML, CSS and ES modules. It has no build step, libraries,
external fonts, network requests, trackers or sound. Progress and the theme
choice are stored only in `localStorage`, and you can reset them in the menu.
A teaching model, not an operational tool.

Supported by National Energy SO Open Data. IEEE Reliability Test System 1979
(IEEE Transactions on Power Apparatus and Systems, PAS-98(6), 2047-2054);
network data from IEEE PES Power Grid Library v23.07, CC BY 4.0, (c) 1979 IEEE.

## How each level maps to the model

| Level | Python model and exported data | What the game uses | Simplified or chosen for teaching |
| --- | --- | --- | --- |
| 1 Balance | `gridops.frequency`: fixed-step RK4 one-machine frequency, demand damping, dynamic droop response with lag | 25,000 MW base demand, 210 GVA.s inertia, 500 MW auto droop; 120 s shift; next-30 s demand forecast band | Demand changes come from a seeded teaching schedule (seed 101); the forecast is a flat nominal with a widening band, not a statistical forecast. The plant ramps at 100 MW/s with 100 MW commands; 90% in-band wins. |
| 2 The big loss | `gridops.frequency`: one-machine model with dynamic, enhanced and static response | 1,000 MW loss at t = 0; 60 s; limits 49.2 Hz and 500 ms average speed of frequency change 0.125 Hz/s | Resource costs and 2,200-unit budget are teaching units. The 49.6 Hz / 1 s static block is a game choice; the 0.125 Hz/s relay limit is fixed to require inertia. |
| 3 9 August 2019 | `gridops.gb2019` and `gridops.frequency`: July calibration lags (2.0 s dynamic, 0.5 s enhanced), 9 August operator figures, static blocks and LFDD | 0-180 s, 210 GVA.s base inertia, delivered response, recorded trace revealed with the clock; choose extra inertia, extra fast response and pumped-storage start delay | The operator figures account is partly circular: its -430 MW RoCoF loss, -100 MW drift and -200 MW protection effect were inferred from the same frequency trace. Pumped storage is a constant MW step at the chosen delay, with no ramp or energy limit. |
| 4 The network | `gridops.network` and `gridops.cascade`: DC power flow with islands, 900 s / 60 s / 1 s overload timer tiers, proportional island balancing | RTS-24 network, line 6-10 out at t = 0, a seeded second failure on line 14 or 15 at 10-16 s, 10 MW actions and 5 MW/s generator ramp | The initial dispatch is a synthetic feasible RTS-24 dispatch chosen to overload line 1-2; it is not a historic operating day. The 10 MW action cap and 5 MW/s ramp are game rules. |
| 5 Storm week | `gridops.operators.OperatorModel` exported for all 64 subsets of six candidate lines at five load levels, with `gridops.cascade.simulate_cascade` | 168 h week; three seeded failures; exported cheapest (O1) and safe-after-one-failure (O2) dispatches; repair queue, one or two crews, repair durations 1.4-2.2 times the branch mean plus 1 h travel; $200,000 second crew | Only three of the six candidate lines fail in a week. Load is mapped to the nearest of five exported load factors (0.50, 0.625, 0.75, 0.875, 1.0). Each failure runs a real cascade from the dispatch in force; load lost stays lost for 1 h while overload-tripped lines return, then the dispatch for the new outage set applies. Policy changes are limited to once per day. O2 is exported with its N-1 limit 1% inside the continuous rating so one non-islanding failure sheds no load, which is slightly stricter than the Python default. |
| 6 28 April 2025 | `gridops.voltage`: two-bus overvoltage cascade, bisection voltage solve, automatic and manual reactors, trip timers | 90 s from 12:32:00; voltage chart 400-450 kV with 420 and 435 kV limits and reported trip ticks; 600-unit budget for voltage control 0-50% (10 per %), protection review (400) and automatic reactors 0-2 (150 each); up to four free reactor commands during the run, each arriving 60 s later; win at no more than 355 MW lost and within budget | Thresholds, five later groups, electrical parameters, the 60 s command delay and the score weights are teaching choices. The first three thresholds are chosen so model trips fall near the reported 57, 76 and 77 s; that agreement is not validation. |
| Sandbox | `gridops.frequency` with the same response blocks and LFDD model | Sliders for inertia, demand, loss, dynamic/enhanced/static reserve and automatic demand cut | No score; the whole 120 s response updates after each slider change. |

All levels have a one-sentence goal, at most three hint steps, a live picture
with an optional equations panel, and a result screen with a sentence explaining
what decided the result and a link to the matching repository documentation.
Level 6 always shows its teaching-model disclaimer with a link to the ENTSO-E
presentation and to `docs/06_voltage_and_28_april.md`, and its result adds plain
sentences for what happened, why losing a plant raised the voltage and one
thing to try.
The level 5 map also shows failed lines, lines under repair and loading; the
timeline below it staggers failures that occur within a few hours.

Every scored level writes separate, true result sentences for a win, a loss and
a tie. A loss in levels 2 and 3 names the limit that was missed, a loss in
level 4 says which extra line tripped or how much load was shed, a loss in
level 5 never claims a win over either comparison operator, and a loss in
level 6 names the lost MW or the budget overrun. If a level 6 loss followed a
command sent after 16.1 s, the result says the voltage still looked normal
when the deadline passed.

The level 4 clock is adaptive through the pure function
`networkClockRate(view)`: it runs at 4x real time until the second line failure
has happened and while any overload timer has 120 s or less left, and at 20x
otherwise. Slow, Normal and Fast multiply that rate by 0.5, 1 and 2. The
header shows the current speed in plain words, such as "Clock: 4x real time"
(level 5 counts hours: "Clock: 4 h per second").

## Fairness and proof tests

The dependency-free node tests live in `tests_web/` and run with:

```bash
node --test tests_web/*.test.mjs
```

They check exported physics vectors against Python, replay determinism, level
rules, fair reference players, map label geometry, page wording and static-site
constraints. Current checks:

- **Frequency vectors:** 10 cases agree with Python at every stored second
  within 1e-6 Hz, including static triggers, additional frequency triggers and
  automatic demand disconnection.
- **Network vectors:** 27 DC power-flow cases agree within 1e-6 MW, including
  three island cases.
- **Cascades:** 65 N-2 branch-outage outcomes agree with Python, including load
  shed, generation tripped, extra trips, event times and islands.
- **Voltage vectors:** all 12 study measures agree with Python at every stored
  second within 1e-6 kV, with identical trip times, lost MW and reactor counts.
- **Storm failure cases:** 30 exported O1/O2 failure cascades agree with Python
  `cascade.simulate_cascade` within 1e-6 MW on load shed, generation tripped,
  served load, event times and islands. Across all 880 non-islanding single
  failures from an O2 dispatch, O2 never sheds load or trips a line.
- **Deterministic replay:** the same level, storm number and action list produce
  the same result, and live sessions match replay.

Reference players use only information a player can see. The level 1 rule
raises or lowers the plant to the current demand offset; the level 4 rule sheds
10 MW at bus 6 while a line is overloaded, at most once per simulated second.
The level 5 rule uses the safe-after-one-failure dispatch from the next day
while a line is out, otherwise the cheapest dispatch. It repairs the shortest
waiting job first and hires the second crew once two jobs wait. The searched
plan for level 5 is kept only as an offline "best plan found" aid, not as the
fair reference.

| Level | Reference wins (20 or 40 seeds) | Other fairness checks |
| --- | --- | --- |
| 1 Balance | 20/20, mean score 100.0 | 3 s late mean 83.5; 8 s late wins 0/20; do nothing wins 0/20 |
| 2 The big loss | 20/20, score 100 | 350 of 3,563 affordable choices win (9.8%); cheapest winner costs 1,900 and uses all four resources; do nothing 0/20 |
| 3 9 August 2019 | 20/20, score 100 | 49 of 225 sampled affordable choices win (21.8%); do nothing 0/20 |
| 4 The network | 20/20, mean score 89.0 | 1 or 2 actions win 0/20; two actions never clear the worst second failure |
| 5 Storm week | 31/40 online reference wins (77.5%), mean score 80.3, mean total cost $5.78M | Always-cheapest best on 9/40 seeds; always-safe best on 31/40; repair order changes the result on 16/40; do nothing wins 0/40; random plans win 14/200 (7.0%) |
| 6 28 April 2025 | Protection review wins (score 90); 50% voltage control wins (score 88) | 19 of 36 plans without commands are within 600 units and 18 win; do nothing loses 5,010 MW; four reactor commands at 15 s win (score 75) and at 20 s lose |

For level 5 the fair target is 60-90% wins over 40 seeds, no do-nothing wins and
at most 25% wins for random plans; the measured values are inside those bounds.
The result screen still reports score out of 100 for every seed.

### Level 6 pre-start plans

Before 12:32:00 the 36 combinations of voltage control (0-50% in 10% steps),
protection review (off or on) and automatic reactors (0, 1 or 2) cost between
0 and 1,200 teaching units. Nineteen plans fit the 600-unit budget and 18 of
them win without any reactor command during the run. The only affordable plan
that loses is the all-zero default, which loses all 5,010 MW. Plans above 600
units cannot start and would score 0 if replayed.

<!-- table:level6_plans -->
| Control % | Protection review | Automatic reactors | Cost (units) | Within 600 | MW lost | Win |
| ---: | --- | ---: | ---: | --- | ---: | --- |
| 0 | off | 0 | 0 | yes | 5010 | no |
| 0 | off | 1 | 150 | yes | 355 | yes |
| 0 | off | 2 | 300 | yes | 355 | yes |
| 0 | on | 0 | 400 | yes | 0 | yes |
| 0 | on | 1 | 550 | yes | 0 | yes |
| 0 | on | 2 | 700 | no | 0 | no |
| 10 | off | 0 | 100 | yes | 355 | yes |
| 10 | off | 1 | 250 | yes | 355 | yes |
| 10 | off | 2 | 400 | yes | 355 | yes |
| 10 | on | 0 | 500 | yes | 0 | yes |
| 10 | on | 1 | 650 | no | 0 | no |
| 10 | on | 2 | 800 | no | 0 | no |
| 20 | off | 0 | 200 | yes | 355 | yes |
| 20 | off | 1 | 350 | yes | 355 | yes |
| 20 | off | 2 | 500 | yes | 355 | yes |
| 20 | on | 0 | 600 | yes | 0 | yes |
| 20 | on | 1 | 750 | no | 0 | no |
| 20 | on | 2 | 900 | no | 0 | no |
| 30 | off | 0 | 300 | yes | 355 | yes |
| 30 | off | 1 | 450 | yes | 355 | yes |
| 30 | off | 2 | 600 | yes | 355 | yes |
| 30 | on | 0 | 700 | no | 0 | no |
| 30 | on | 1 | 850 | no | 0 | no |
| 30 | on | 2 | 1000 | no | 0 | no |
| 40 | off | 0 | 400 | yes | 0 | yes |
| 40 | off | 1 | 550 | yes | 0 | yes |
| 40 | off | 2 | 700 | no | 0 | no |
| 40 | on | 0 | 800 | no | 0 | no |
| 40 | on | 1 | 950 | no | 0 | no |
| 40 | on | 2 | 1100 | no | 0 | no |
| 50 | off | 0 | 500 | yes | 0 | yes |
| 50 | off | 1 | 650 | no | 0 | no |
| 50 | off | 2 | 800 | no | 0 | no |
| 50 | on | 0 | 900 | no | 0 | no |
| 50 | on | 1 | 1050 | no | 0 | no |
| 50 | on | 2 | 1200 | no | 0 | no |
<!-- table:level6_plans_end -->

### Human reaction limits

The reference players in the table above act without delay: they use each view
at the same simulated instant that it appears. The human-limit player adds a
reaction time and a minimum gap between actions in real seconds at Normal
speed, using the same real pacing function as the browser loop (`clockRate`,
`advanceClock` and `takeClockSteps` from `web/js/game/pacing.js`). Measured over
seeds 1-20:

| Level and settings | Reaction / gap (real s) | Wins | Mean score |
| --- | --- | --- | --- |
| 4 The network, Normal clock | 5 / 1.5 | 20/20 | 89.0 |
| 1 Balance, Normal clock | 0.5 / 0.3 | 18/20 | 95.6 |
| 5 Storm week, Normal clock | 3 / 0 | 17/20 (85%) | 65.7 |
| 1 Balance, Normal clock | 1.5 / 0.5 | 5/20 | 82.2 |
| 1 Balance, Slow clock | 1.5 / 0.5 | 18/20 | 92.8 |

### Level 4 action search

A search over 20 seeds with three 10 MW actions at 0, 1 and 2 s tested all 170
load-bus and reduced-generator shed pairs (153 valid) and all 90
generator-to-generator transfers (41 valid). For shedding, only bus 6 or bus 2
with bus 1 reduced wins every seed (20/20 each, mean score 89.0); bus 2 or bus 6
with any other generator reduced wins 9/20. For transfers without load shed,
only bus 1 to bus 2 wins 20/20 (score 100); other generators to bus 2 win 9/20.
The reason is the network topology: with line 6-10 out, bus 6 is a radial leaf
behind bus 2. Raising net injection at bus 6 or bus 2 while lowering it at
bus 1 moves supply from the sending end of overloaded line 1-2 to its receiving
side, so line 1-2 flow falls; the hint explains this rather than only naming
the answer.

## Simplifications and uncertainties

- **Teaching choices.** Costs, budgets, penalties and scores are teaching units,
  not market prices or reliability standards.
- **One-machine frequency.** Levels 1-3 and the sandbox use a single centre of
  inertia with no spatial separation, voltage dynamics, governor dead bands,
  secondary response or recovery. Demand damping is linear from the published
  350 MW at 49.5 Hz figure.
- **Level 3 calibration.** Lags are calibrated on 1 July 2019 only, while the
  static blocks were revised after the 9 August trace had been seen, so 9 August
  is not an untouched hold-out. The operator figures contain inferred losses.
- **Level 4 dispatch.** The initial dispatch is synthetic, not a historical
  snapshot. DC power flow ignores resistance, losses, reactive power and voltage
  limits. Island balancing is instantaneous and proportional. Only the seeded
  second line failure is scheduled; the 10 MW action cap is a game rule.
- **Level 5 storm choices.** Three failures from six candidate lines, five
  load levels, 1 h cascade hold and 1.4-2.2 repair scaling are game
  simplifications. The three storm failure times are almost fixed at 41, 60 and
  62 h, each jittered by ±0.25 h; only which candidate lines fail and their
  repair durations change with the storm number. Those hours were tuned so that
  the week is a fair contest among dispatch, repair order and crew choices
  rather than a lottery of failure times. The exported O1/O2 table is the real
  Python operator model output for the six candidate lines, but O2 uses a 1%
  margin inside continuous ratings in this export. Repair durations are
  exponential means in the Python operating model; here each job draws a seeded
  uniform scale on the mean. The second crew price ($200,000) and objective
  weight (10,000 USD/MWh of unserved energy) are teaching values.
- **Level 6 voltage choices.** The game uses the same frozen two-bus model as
  `gridops.voltage` with 0.1 s steps and a 90 s run. The 600-unit budget,
  10 units per percent of voltage control, 400 for protection review, 150 per
  automatic reactor, 355 MW win limit, four-command cap, 60 s command delay
  and score weights are game rules. The first three thresholds are chosen to
  match the reported trip times, so that match is not validation; the operators
  did not know the sequence and the report assigns no liability.
- **Automatic pause and phone play.** In level 5 the simulation pauses when a
  line fails, shows one sentence about that failure and a Continue button, and
  offers a checkbox to switch the automatic pause off. On a 375x812 phone the
  level 4 map, selected bus, − / + controls and Start stay above a fixed bottom
  dock; level 5 keeps the map, dispatch choices, Start or Continue and the
  pause checkbox in the same dock. Opening a level scrolls to the top.
- **Browser checks.** The game was checked from a static server in headless
  Chrome at 1280x800 and 375x812 in light and dark themes: no page-level
  sideways scrolling, no clipped text, no overlapping labels in the map or
  charts, every map loading label is drawn above the lines, and the level 1
  raise/lower/start controls and frequency reading remain visible on a 375x812
  screen. Map labels are omitted rather than placed over a bus or another label
  if no collision-free position exists.
- **Export check.** `python tools/export_game_vectors.py --check` regenerates
  the exported files in memory and fails on any structural difference, on a
  frequency-vector change above 1e-6 Hz or 1e-9 s, a network flow change above
  1e-6 MW or angle change above 1e-8 rad, a cascade change above 1e-6 MW or
  1e-6 s, or a storm-dispatch change above 0.01 USD in generation cost or
  0.001 MW in total shed. Storm cascade expectations are recomputed from the
  committed dispatch, and changing one stored frequency value makes the check
  fail.
- **Known limits.** The offline level 5 search is finite and deterministic, not
  a proved optimum. The game scores are local to this teaching model and should
  not be read as real system performance.

## Exercises

1. In level 1, why does pressing Raise once not remove the frequency offset
   immediately? Compare the 100 MW/s ramp with the 100 MW command size.
2. In level 2, why does adding inertia reduce the first fall but not change the
   final steady-state offset? Use the frequency equation.
3. In level 3, why can a pumped-storage start at 40 s save the event while the
   same 300 MW at 120 s cannot?
4. In level 4, line 6-10 is already out. Why does a second failure overload
   line 1-2 even though each single line outage alone may be safe?
5. In level 5, why can hiring the second crew be worth $200,000 on some storm
   weeks but not on every seed?
6. In level 6, why do four reactor commands at 15 s keep losses to 355 MW while
   the same commands at 20 s lose all 5,010 MW?

<details>
<summary>Short answers</summary>

1. The plant output ramps at 100 MW/s toward its target, so a 100 MW command
   takes about 1 s to arrive; several commands are needed if the demand step is
   larger than 100 MW.
2. Inertia appears in the $2E/f_0$ term and sets the initial slope of frequency
   change; in steady state the balance is set by droop and demand damping, not
   by kinetic energy.
3. Automatic demand cut is triggered at 48.8 Hz around 77 s; 300 MW arriving
   at 40 s lifts frequency before the trigger, while 300 MW at 120 s arrives
   too late.
4. The dispatch is fixed for the set of lines in service. Losing a second line
   changes the DC flow pattern and pushes line 1-2 from a moderate overload
   into its 60 s emergency tier; control actions must lower that flow before
   the timer expires.
5. The second crew shortens the time that overlapping outages keep a more
   expensive dispatch and, on some seeds, avoids a cascade; when the queue is
   short or no cascade is avoided, its fixed $200,000 cost outweighs the saved
   generation and unserved energy.
6. Each command connects 60 s after it is sent, so commands at 15 s connect
   at 75 s before the second group trips at 76.1 s; commands at 20 s connect at
   80 s, after the cascade has already run.
</details>
