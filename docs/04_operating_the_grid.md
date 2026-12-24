# Operating the grid for a year: events, crews and operators

This page moves from single snapshots to a year of operation on the IEEE
RTS-24 system. It starts with a plain description of a discrete-event queue
and a hand-worked five-event example, then adds unit failures, branch
repairs, repair crews, hourly load and three operator policies. It assumes
basic probability, matrices and linear programming from
`03_network_and_cascades.md`.

## The idea in plain words

A year is not one power flow. Load changes every hour, generating units fail
and are repaired, branches fail and are repaired, and an overloaded line
trips after a timer runs out. We can follow the system from one event to the
next instead of stepping every second:

1. Put all known future events in a queue ordered by time.
2. Take the earliest event, update the state, and work out the operator's
   dispatch and the line flows.
3. Work out which new events follow from the state: a line overload timer, a
   crew repair completion, a re-energisation after an overload trip, a
   redispatch step, or the next hourly load step.
4. Repeat until the year ends.

Each interval between events has constant load and topology, so lost energy
and generation cost are simply power times duration. This is a
**discrete-event simulation (DES)**. The queue is implemented in
`gridops.des` without external dependencies.

## Hand-worked event queue example

Suppose five events are put in a queue:

- time 1.0 h, priority 1: load step;
- time 0.5 h, priority 0: crew available;
- time 1.0 h, priority 0: alarm;
- time 0.25 h, priority 2: branch repair;
- time 0.25 h, priority 1: unit failure.

The queue orders first by time, then by priority (smaller number first),
then by insertion order. Equal times are therefore deterministic:

<!-- table:event_queue_example -->
| Order | Time (h) | Priority | Event |
| --- | --- | --- | --- |
| 1 | 0.25 | 1 | unit_failure |
| 2 | 0.25 | 2 | branch_repair |
| 3 | 0.50 | 0 | crew_available |
| 4 | 1.00 | 0 | alarm |
| 5 | 1.00 | 1 | load_step |
<!-- table:event_queue_example_end -->

The two 0.25 h events are handled before the 0.5 h event, and the priority 0
alarm at 1.0 h is handled before the priority 1 load step at 1.0 h. In the
grid simulation, load steps have priority 0, unit events 1, branch permanent
failures 2, crew completions, re-energisation and redispatch events 3, and
overload trips 4.

## Hand-worked crew queue example

Three repair jobs arrive at one crew with a fixed travel time of 0.5 h:

- A arrives at 0 h, repair 2 h, relief score 20;
- B arrives at 0.5 h, repair 1 h, relief score 80;
- C arrives at 1.0 h, repair 2 h, relief score 100.

The crew starts A at 0 h and completes it at $0 + 0.5 + 2 = 2.5$ h. Under
first come first served (FCFS), B is chosen next at 2.5 h and completes at
4.0 h; C completes at 6.5 h. Under largest overload/shed relief first, C is
chosen at 2.5 h and completes at 5.0 h, and B completes at 6.5 h:

<!-- table:crew_hand_example -->
| Queue rule | Branch | Start (h) | Completion (h) | Wait (h) |
| --- | --- | --- | --- | --- |
| fcfs | A | 0.0 | 2.5 | 0.0 |
| fcfs | B | 2.5 | 4.0 | 2.0 |
| fcfs | C | 4.0 | 6.5 | 3.0 |
| largest relief | A | 0.0 | 2.5 | 0.0 |
| largest relief | C | 2.5 | 5.0 | 1.5 |
| largest relief | B | 5.0 | 6.5 | 4.5 |
<!-- table:crew_hand_example_end -->

Queue rules only matter when more than one job waits.

## Hand-worked two-step corrective and redispatch example

Two buses are joined by two parallel lines, each with ratings `rateA` 47 MW,
`rateB` 49.2 MW and `rateC` 60 MW. Bus 1 has a cheap 100 MW unit and bus 2 a
50 MW load plus an expensive 40 MW unit; a generator may change output by one
of its capacity per hour. With both lines in service the cheap unit supplies
50 MW and each line carries 25 MW. After one line trips, the remaining line
carries 50 MW, which is above both ratings and starts the shorter 60 s timer
for flow above `rateB` and the 900 s timer for flow above `rateA`.

At the trip the operator ramps from its previous output over the 60 s timer
budget and is allowed to relax the line limit to `rateB` for this first step.
It reaches 49.2 MW on the remaining line, just below `rateB`, and sheds
0.133 MW temporarily because the expensive unit can only ramp up by a small
amount in 60 s. The flow is still above `rateA`, so the 900 s timer runs. A
redispatch event 5 min after the corrective action ramps from the current
output over that interval and reaches the normal O1 target of 47 MW on the
line, restoring the shed load:

<!-- table:redispatch_hand_example -->
| Step | Pg 1 (MW) | Pg 2 (MW) | Line flow (MW) | Shed (MW) |
| --- | --- | --- | --- | --- |
| Base, two lines | 50.0 | 0.0 | 25.0 each | 0.0 |
| Corrective at 60 s, relaxed to rateB | 49.20 | 0.67 | 49.2 | 0.13 |
| Redispatch at 300 s, target rateA | 47.0 | 3.0 | 47.0 | 0.00 |
<!-- table:redispatch_hand_example_end -->

## Model equations and event rules

### Exogenous events and common random numbers

- **Generating units.** The 32 RTS units come from `rts_units.csv` and are
  matched to the non-zero generator rows of the MATPOWER case. Each unit
  alternates up and down with exponential durations of mean MTTF and MTTR
  from the file, starting in the stationary down state with probability
  $p = \mathrm{MTTR}/(\mathrm{MTTF}+\mathrm{MTTR})$. Unit repair is not
  limited by line crews.
- **Branches.** Permanent outages for each branch arrive as a Poisson
  process at `permanent_outages_per_year` divided by the 8,736-hour RTS year,
  multiplied by the storm multiplier in the storm experiment. Repair time is
  exponential with mean `permanent_duration_h` and needs a repair crew.
- **Overload trips.** A line tripped by its overload relay is not treated as
  damaged. In the base model it is re-energised after a fixed 1.0 h without a
  crew; this is a stated assumption. The earlier model instead sent it to a
  crew for its permanent repair time, which can be hundreds of hours. The
  sensitivity runs 0.25 h, 1 h, 4 h and the old full crew-repair case.
- **Hourly load.** The 8,736-hour RTS load curve changes at integer hours.
- **Common random numbers.** Unit timelines, branch failure arrivals and
  repair durations use per-unit or per-branch random streams seeded from the
  run seed. All operator policies with the same seed and storm multiplier
  therefore see the same exogenous failures, which makes paired differences
  meaningful.

### Overload timers inside the event queue

A branch above its continuous rating starts a timer using the same tiers as
the cascade model: 900 s between `rateA` and `rateB`, 60 s between `rateB` and
`rateC`, and 1 s above `rateC`. A timer is cancelled if the flow falls back
below `rateA` before its deadline. When the deadline arrives in the queue,
the branch trips and is either re-energised after the fixed re-energisation
time (base 1.0 h, no crew) or sent for a full crew repair in the old case. A
**cascade episode** is one timestamp at which one or more overloaded branches
trip. The **largest event** is the maximum instantaneous load shed (MW)
observed after any dispatch.

When a branch trips while a flow is above `rateB`, the corrective action is
allowed two steps: first get the flow below `rateB` before the short 60 s
timer, then below `rateA` before the 900 s timer. The first step uses the
ramp budget over the shorter timer and may relax the affected branch limit
to `rateB`; after a corrective action, redispatch events occur every 5 min,
ramp-limited from the current output, until the state reaches the selected
policy's normal target. This lets ramp-limited shed load recover between
hourly events instead of staying off until the next hour.

### Repair crews

When a branch is out of service from a permanent failure (or in the old full
repair overload case), a job enters the crew pool with its arrival time and
sampled repair duration. A crew takes a fixed travel time of 1.0 h for every
job, then the repair duration. Total outage time is therefore

$$
t_{\mathrm{out}} = t_{\mathrm{wait}} + t_{\mathrm{travel}} + t_{\mathrm{repair}}.
$$

The travel time is a stated assumption, not a geography model. The queue is
either FCFS or largest relief first. The relief score is computed from the
current state: restoring a branch is scored by the reduction in island
count weighted by the current shed load plus the reduction in total overload
above the continuous ratings. Crew counts 1, 2 and 4 are compared on the
storm week; the main runs use 2 crews, 1.0 h travel and FCFS.

### Operator policies

All policies use the same linear generation cost coefficients `c1` from the
case file and allow load shedding at a value of lost load (VOLL) of
10,000 USD/MWh. Generator lower bounds are set to zero in the operating
model because unit commitment is not represented; the low-load hours of the
RTS curve have a total load below the sum of the minimum outputs used in the
network LP.

- **O0, no action (what-if reference).** Merit-order economic dispatch
  ignoring line limits. When load or unit availability changes, the
  least-cost available units serve load up to their capacity; when a branch
  trips, the previous injections are held and islands are balanced
  proportionally. There is no corrective redispatch, so overload timers and
  cascades run their course. This is a "what if nobody acts" reference, not
  a realistic operator and never a headline: its unserved energy depends
  mostly on the overload re-energisation assumption.
- **O1, corrective.** The cheapest dispatch within continuous line ratings,
  found by a HiGHS linear program with load shedding at VOLL. After a branch
  trip, a corrective LP is solved with ramp limits and the two-step rule
  above. If the corrective LP is infeasible within the ramp budget, the
  previous injection is held and the overload timer runs. The base ramp
  assumption is 0.5 of unit capacity per hour, varied by x0.5 (0.25) and x2
  (1.0).
- **O2, preventive.** The base LP adds N-1 constraints for every active
  branch outage using line outage distribution factors (LODF). For base
  branch flow $f_l$ and outage of branch $k$, the post-contingency flow is

$$
f_l^{(k)} = f_l + \mathrm{LODF}_{l,k} f_k.
$$

  Post-contingency flows are held at or below each branch's long-time
  emergency rating `rateB`. These N-1 rows are soft: an additional slack
  variable per row direction pays 1,000 USD/MWh, well below the 10,000
  USD/MWh VOLL, so O2 does not shed base-case customers only to satisfy
  N-1. The slack is reported as hours with unmet N-1. With 1 to 4 random
  lines out, the base-case O2 shedding equals O1 to within 0.1 MW in the
  tests. After an actual trip, O2 uses the same corrective step as O1 and
  then redispatches every 5 min toward its preventive normal target. Preventive constraints are added by
  iterative constraint generation: solve with the current set, check every
  outage against full LODF rows, add violated pairs and resolve.

## Checks before the experiments

### LODF against full recomputation

`operators.OperatorModel.validate_lodf` compares post-contingency flows from
LODF with a full DC power-flow recomputation for every active branch outage
using a fixed balanced injection. For 37 of 38 outages the maximum absolute
difference is $2.6\times 10^{-12}$ MW. The remaining outage is branch 11
(7-8, position 10), which is radial and islands bus 7; its LODF denominator
is zero and so it cannot be used for that outage. The per-outage table is
`results/des_lodf_validation.csv`.

### Adequacy check with branches perfect and line limits off

Before adding network actions, the discrete-event model was run with all
branches in service, line limits and overload trips disabled, and only unit
failures and hourly load. The result must agree with the exact RTS-79
expected energy not supplied of 1,176.3 MWh/yr within its sampling
confidence interval:

<!-- table:des_adequacy -->
| Metric | Exact | DES mean | 95% CI | Years | CI contains exact |
| --- | --- | --- | --- | --- | --- |
| EENS (MWh/yr) | 1176.3 | 1204.9 | [883.1, 1562.6] | 300 | yes |
| Loss-of-load hours (h/yr) | 9.3942 | 8.5492 | [6.9286, 10.3145] | 300 | yes |
<!-- table:des_adequacy_end -->

The 300-seed mean is 1,204.9 MWh/yr with a 95% bootstrap percentile interval
from 883.1 to 1,562.6 MWh/yr, which contains the exact value. The difference
is +28.6 MWh/yr, about 2.4%, and is inside the sampling error. The
loss-of-load hours are also consistent: 8.55 h/yr with interval 6.93 to
10.31 h/yr around the exact 9.394 h/yr. Intervals for non-negative skewed
indices are bootstrap percentile intervals (2,000 resamples), not normal
intervals clipped at zero. With 300 independent years the interval is still
wide because a few high-deficit years dominate the annual indices.

## Results: ordinary years and storm weeks

![O2 minus O1 paired EENS and generation cost](img/des_operator_tradeoff.png)

The ordinary-year experiment uses 40 seeds for O1 and O2, and 8 seeds for the
O0 reference (stated because O0 is a reference only). The storm experiments
use the peak week (week 51, 168 hours) with branch permanent-outage rates
multiplied by 20, 50 and 100 over 100 seeds for O1 and O2 and 30 seeds for
O0. Ramp and crew sensitivity use 40 storm seeds. All runs use 2 crews,
1.0 h travel and FCFS unless stated, and the base ramp fraction is 0.5 per
hour. Generation cost is linear generation cost in USD, excluding the VOLL
cost of shed load; the JSON results also keep the objective that includes
VOLL and N-1 slack penalties. Intervals are 95% bootstrap percentile
intervals from 2,000 resamples. All runs were done with at most 4 processes.

<!-- table:des_ordinary -->
| Operator | EENS (MWh/yr) | Generation cost (M USD/yr) | Cascades (per yr) | Largest event (MW) |
| --- | --- | --- | --- | --- |
| O0 | 564300.2 [350104.6, 850059.5] | 116.39 [112.36, 121.02] | 2112.38 | 1215.3 |
| O1 | 1807.2 [869.5, 2958.1] | 121.36 [119.93, 122.75] | 0.12 | 165.7 |
| O2 | 1798.5 [861.1, 2949.4] | 122.29 [120.89, 123.67] | 0.07 | 146.8 |
<!-- table:des_ordinary_end -->

O0 is shown only as a "what if nobody acts" reference. With the base 1.0 h
re-energisation after an overload trip it averages 0.56 million MWh/yr of
unserved energy over 8 seeds, but that number depends mostly on the
re-energisation assumption (see the overload sensitivity below) and is not a
headline comparison. O1 corrective action cuts EENS to 1,807 MWh/yr and
cascades to 0.13 per year while raising generation cost from 116.4 to 121.4
million USD/yr. O2 preventive action costs another 0.923 million USD/yr
(+0.76%) and reduces EENS by only 8.7 MWh/yr, with an
interval that almost reaches zero.

### Decomposition of ordinary-year EENS

The same seed with branches perfect and line limits off gives the generation
shortage from unit outages alone; the residual is network-related:

<!-- table:des_decomposition -->
| Operator | Total EENS (MWh/yr) | Generation shortage (MWh/yr) | Network-related (MWh/yr) |
| --- | --- | --- | --- |
| O1 | 1807.2 [869.5, 2958.1] | 1650.8 [754.3, 2753.1] | 156.4 [88.4, 236.0] |
| O2 | 1798.5 [861.1, 2949.4] | 1650.8 [754.3, 2753.1] | 147.7 [84.1, 227.4] |
<!-- table:des_decomposition_end -->

This is a main finding: 1,651 of the 1,807 MWh/yr under O1 (about 91%) is
generation shortage that no line redispatch can remove, and only 156 MWh/yr
is network-related. O2 reduces the network-related part by about 9 MWh/yr;
the large-looking O0 reference is almost entirely network-related (562,074
of 564,300 MWh/yr) because no operator reacts to cascades.

<!-- table:des_paired -->
| Scenario | Pair | EENS difference (MWh) | Cost difference (M USD) | Cascade difference | Largest event difference (MW) |
| --- | --- | --- | --- | --- | --- |
| Ordinary | O1-O0 | -561845.5 [-845227.8, -349388.2] | 5.905 [4.839, 7.047] | -2112.38 [-3092.80, -1345.88] | -1037.7 [-1167.4, -900.0] |
| Ordinary | O2-O1 | -8.7 [-24.8, -0.3] | 0.923 [0.868, 0.982] | -0.05 [-0.15, 0.00] | -18.9 [-54.3, -0.6] |
| Ordinary | O2-O0 | -561845.5 [-845227.8, -349388.2] | 6.835 [5.744, 8.011] | -2112.38 [-3092.80, -1345.88] | -1037.7 [-1167.4, -900.0] |
| Storm 20x | O1-O0 | -38495.8 [-51087.9, -26754.4] | 0.413 [0.341, 0.489] | -136.33 [-179.14, -96.40] | -674.0 [-856.2, -500.1] |
| Storm 20x | O2-O1 | -27.7 [-53.4, -7.7] | 0.072 [0.058, 0.087] | -0.11 [-0.22, -0.02] | -57.1 [-104.0, -19.8] |
| Storm 20x | O2-O0 | -38538.8 [-51146.3, -26755.9] | 0.485 [0.404, 0.567] | -136.53 [-179.31, -96.70] | -750.2 [-927.8, -567.0] |
| Storm 50x | O1-O0 | -64964.1 [-77842.5, -51390.8] | 0.589 [0.502, 0.676] | -220.00 [-263.00, -174.70] | -753.2 [-896.0, -600.7] |
| Storm 50x | O2-O1 | -155.9 [-213.0, -102.6] | 0.195 [0.163, 0.230] | -0.48 [-0.66, -0.30] | -254.3 [-331.7, -181.3] |
| Storm 50x | O2-O0 | -65122.1 [-78032.1, -51484.1] | 0.774 [0.641, 0.925] | -220.43 [-263.70, -175.10] | -974.3 [-1120.7, -819.8] |
| Storm 100x | O1-O0 | -91656.3 [-103750.7, -78602.7] | 0.951 [0.807, 1.140] | -280.83 [-318.27, -243.47] | -642.7 [-792.3, -498.8] |
| Storm 100x | O2-O1 | -524.6 [-646.0, -410.4] | 0.386 [0.343, 0.432] | -1.64 [-2.06, -1.26] | -405.6 [-483.1, -327.4] |
| Storm 100x | O2-O0 | -92105.3 [-104348.2, -78870.9] | 1.299 [1.118, 1.519] | -282.33 [-319.70, -244.66] | -1141.4 [-1262.1, -1007.1] |
<!-- table:des_paired_end -->

In the storm weeks the picture changes:

<!-- table:des_storm -->
| Multiplier | Operator | EENS (MWh/week) | Generation cost (M USD/week) | Cascades (per week) | Largest event (MW) |
| --- | --- | --- | --- | --- | --- |
| 20x | O0 | 39437.2 [27878.0, 51656.0] | 3.43 [3.19, 3.70] | 136.57 | 794.1 |
| 20x | O1 | 374.6 [101.5, 793.3] | 3.84 [3.72, 3.98] | 0.16 | 95.6 |
| 20x | O2 | 346.8 [76.4, 759.3] | 3.91 [3.79, 4.05] | 0.05 | 38.5 |
| 50x | O0 | 66150.4 [52747.9, 78774.8] | 3.29 [3.02, 3.57] | 220.73 | 1132.7 |
| 50x | O1 | 649.7 [359.9, 1073.0] | 3.87 [3.74, 4.01] | 0.64 | 350.0 |
| 50x | O2 | 493.8 [209.3, 942.0] | 4.06 [3.94, 4.19] | 0.16 | 95.7 |
| 100x | O0 | 93935.1 [81044.5, 105252.1] | 3.09 [2.82, 3.39] | 282.57 | 1340.1 |
| 100x | O1 | 2304.1 [1657.4, 3108.0] | 4.01 [3.88, 4.14] | 2.37 | 694.6 |
| 100x | O2 | 1779.6 [1128.5, 2561.1] | 4.39 [4.26, 4.53] | 0.73 | 289.0 |
<!-- table:des_storm_end -->

O0 again has far more unserved energy (39,000 to 94,000 MWh/week) and 137
to 283 cascade episodes per week. Between the two acting policies, O2
reduces storm-week EENS relative to O1 by 27.7 MWh/week at 20x, 155.9 at 50x
and 524.6 at 100x; all three paired bootstrap intervals exclude zero with
100 seeds. O2 also reduces cascade episodes from 0.16 to 0.05, 0.64 to 0.16
and 2.37 to 0.73 per week. Its generation cost is 0.072, 0.195 and 0.386
million USD/week higher in the 20x, 50x and 100x storms. O1 versus O0 also
shows the same large benefit of having any corrective action at all.

### Hours with unmet N-1

Because O2's N-1 rows are soft at 1,000 USD/MWh, the LP can leave a small
post-contingency violation instead of shedding base-case load. The model
records the time during which any post-contingency flow exceeds `rateB`:

<!-- table:des_n1 -->
| Scenario | O0 (h) | O1 (h) | O2 (h) |
| --- | --- | --- | --- |
| Ordinary year (per yr) | 3112.2 | 3261.4 | 1.9 |
| Storm 20x (per week) | 37.3 | 55.3 | 0.6 |
| Storm 50x (per week) | 34.1 | 72.9 | 2.5 |
| Storm 100x (per week) | 32.6 | 96.4 | 8.1 |
<!-- table:des_n1_end -->

O1 ignores N-1 by design and is exposed to an N-1 violation for roughly
3,261 h/yr in ordinary operation; O2 reduces that to 1.9 h/yr, and to 0.6,
2.5 and 8.1 h/week in the 20x, 50x and 100x storms. O0's figure is only the
fraction of time its held injections happen to leave every outage secure.

### Overload re-energisation sensitivity (O0 reference)

The O0 ordinary-year reference is especially sensitive to how long a line
tripped by its overload relay stays out. The four-seed sensitivity compares
0.25 h, 1 h, 4 h fixed re-energisation without a crew and a full
crew-repair case:

<!-- table:des_overload -->
| Re-energise setting | Seeds | EENS (MWh/yr) | Cascades (per yr) | Overload trips | Trips to crew |
| --- | --- | --- | --- | --- | --- |
| 0.25 h | 4 | 316036.5 [147204.1, 411474.9] | 4512.75 | 7833.25 | 0.00 |
| 1 h | 4 | 520743.0 [451419.8, 581760.8] | 1937.75 | 3429.75 | 0.00 |
| 4 h | 4 | 825949.7 [387512.9, 1455356.7] | 777.75 | 1484.25 | 0.00 |
| full repair | 4 | 3059550.5 [2845991.1, 3449074.8] | 266.25 | 366.50 | 366.50 |
<!-- table:des_overload_end -->

With full crew repair, the four-seed O0 EENS is 3.06 million MWh/yr; with
quick fixed re-energisation it falls by roughly an order of magnitude, to
between 0.32 and 0.83 million MWh/yr over 0.25 to 4 h (0.52 million at the
1 h base). The O0 number therefore mostly measures this assumption and is
reported only as a "what if nobody acts" reference, never as a headline.
In the full-repair case, multi-day transformer repair times dominate the result.

### Ramp sensitivity

Varying the ramp assumption on the 50x storm week over 40 seeds:

<!-- table:des_ramp -->
| Operator | Ramp fraction | EENS (MWh/week) | Generation cost (M USD/week) | Cascades (per week) |
| --- | --- | --- | --- | --- |
| O1 | 0.25 | 1033.7 [376.6, 2119.3] | 3.84 [3.65, 4.07] | 1.07 |
| O1 | 0.5 | 959.0 [290.7, 1941.1] | 3.84 [3.65, 4.06] | 0.80 |
| O1 | 1 | 781.0 [125.9, 1881.9] | 3.84 [3.65, 4.08] | 0.65 |
| O2 | 0.25 | 906.5 [241.5, 1918.3] | 4.04 [3.84, 4.26] | 0.70 |
| O2 | 0.5 | 787.8 [107.0, 1849.1] | 4.04 [3.84, 4.29] | 0.33 |
| O2 | 1 | 745.1 [66.5, 1809.5] | 4.04 [3.84, 4.29] | 0.23 |
<!-- table:des_ramp_end -->

Tighter ramps (0.25 per hour) increase EENS and cascade episodes for both
acting policies; doubling the ramp (1.0 per hour) reduces them. O1 EENS
moves from 1,034 to 959 to 781 MWh/week and O2 from 907 to 788 to 745
MWh/week as the ramp fraction rises from 0.25 to 0.5 to 1.0. Generation cost
is essentially unchanged in this sample, and the differences between ramp
levels are smaller than the uncertainty intervals.

### Crew sensitivity

![Crew and ramp sensitivity in the peak storm week](img/des_crews_ramp.png)

More line crews reduce queuing, repair time and unserved energy:

<!-- table:des_crew -->
| Queue rule | Crews | EENS (MWh/week) | Generation cost (M USD/week) | Max queue | Total wait (h) |
| --- | --- | --- | --- | --- | --- |
| fcfs | 1 | 1324.3 [503.0, 2541.7] | 3.91 [3.72, 4.13] | 3.83 | 129.1 |
| fcfs | 2 | 959.0 [290.7, 1941.1] | 3.84 [3.65, 4.06] | 1.80 | 26.7 |
| fcfs | 4 | 888.1 [233.8, 1872.0] | 3.81 [3.63, 4.04] | 1.00 | 0.8 |
| largest relief | 1 | 1307.2 [498.6, 2516.7] | 3.90 [3.71, 4.12] | 3.77 | 119.8 |
| largest relief | 2 | 977.9 [309.4, 1967.8] | 3.83 [3.65, 4.06] | 1.82 | 26.9 |
| largest relief | 4 | 888.1 [233.8, 1872.0] | 3.81 [3.63, 4.04] | 1.00 | 0.8 |
<!-- table:des_crew_end -->

With one crew, total waiting time averages about 129 h per storm week under
FCFS and EENS is 1,324 MWh/week; with four crews waiting falls to 0.8 h and
EENS to 888 MWh/week. The largest-relief rule is close to FCFS at one crew
(1,307 MWh/week), slightly worse at two crews (978), and identical at four
when queues are rare. This is a property of the stated relief heuristic,
not a general statement about priority rules.

## Answering the question in money

<!-- table:des_money -->
| Metric | Value | 95% interval |
| --- | --- | --- |
| N-1 extra cost (million USD/yr) | 0.923 | [0.868, 0.982] |
| Avoided EENS (MWh/yr) | 8.7 | [0.3, 24.8] |
| Implied cost per avoided MWh (USD/MWh) | 105846 | [37588, 2211652] |
| Break-even storm weeks/yr, 20x | 4.49 | [2.01, 41.75] |
| Break-even storm weeks/yr, 50x | 0.68 | [0.48, 1.12] |
| Break-even storm weeks/yr, 100x | 0.19 | [0.15, 0.25] |
<!-- table:des_money_end -->

In ordinary years, O2 preventive security costs 0.923 million USD/yr more
than O1 corrective operation and avoids 8.7 MWh/yr of unserved energy. The
implied cost is about 106,000 USD per avoided MWh, with a bootstrap interval
from 37,600 to 2.2 million USD/MWh; the lower end is still well above the
10,000 USD/MWh value of lost load, so N-1 security does not pay for itself in
ordinary years on this model. The avoided energy is small and uncertain
because almost all ordinary-year EENS is generation shortage, which N-1
dispatch does not change.

In storms the trade changes. Each storm week avoided EENS is 27.7, 155.9 and
524.6 MWh at 20x, 50x and 100x; after subtracting the extra storm generation
cost, the net saving at a 10,000 USD/MWh VOLL is 0.206, 1.364 and 4.860
million USD/week. Dividing the ordinary-year extra cost by that weekly net
saving gives the number of such storm weeks per year at which N-1 pays for
itself: 4.49 weeks/yr [2.01, 41.75] at 20x, 0.68 [0.48, 1.12] at 50x and 0.19
[0.15, 0.25] at 100x. All three are determined from the bootstrap samples;
the 20x interval is wide and its weekly saving is positive in 97.8% of
resamples, so the 20x break-even is the least certain.

## Assumptions and limitations

- The operating model uses a single RTS-24 area with DC flows, linear
  generation costs, zero generator lower bounds and a fixed 10,000 USD/MWh
  value of lost load. Unit commitment, voltage, reactive power and reserve
  markets are not modelled.
- Random permanent outages and repair durations use exponential
  distributions from `rts_branch_outages.csv`. A line tripped by an overload
  relay is not damaged: the base model re-energises it after a fixed 1.0 h
  without a crew, and the 0.25-4 h and full-repair sensitivity shows that
  the O0 reference depends mostly on this assumption. O0 is presented only
  as a "what if nobody acts" reference.
- Crew travel is a fixed 1.0 h for every job; there is no geography, no shift
  pattern and no spare-parts constraint. The largest-relief score is a
  heuristic based on island reconnection and overload reduction.
- The N-1 preventive LP skips the radial outage that islands bus 7 because
  its LODF denominator is zero; LODF itself agrees with full recomputation
  on all 37 non-islanding outages. Its N-1 rows are soft at 1,000 USD/MWh,
  so O2 reports hours with unmet N-1 instead of shedding base-case load for
  N-1 alone.
- Corrective action uses two discrete steps (below `rateB` before the 60 s
  timer, then below `rateA` before the 900 s timer) and redispatch events
  every 5 min; there is no continuous ramp trajectory between events. When
  the corrective LP is infeasible within the ramp budget, previous
  injections are held and timers run.
- Sample intervals are 95% bootstrap percentile intervals (2,000 resamples),
  not normal intervals clipped at zero. Counts are 40 ordinary years and 100
  storm weeks per multiplier for O1 and O2, 8 ordinary years and 30 storm
  weeks for the O0 reference, 40 storm weeks for ramp and crew sensitivity,
  4 ordinary seeds for the overload-re-energisation sensitivity and 300 years
  for the adequacy check; all counts are recorded in `results/des_results.json`.
- The 300-year adequacy check is a sampling check against the exact
  capacity-outage-table result, not a replacement for it. Its bootstrap
  interval is wide and is shown as calculated.

## Exercises

1. In the five-event queue example, which event is processed second and why?
2. In the crew example, why does C complete at 5.0 h under largest relief but
   at 6.5 h under FCFS?
3. A branch carries 180 MW with ratings 175, 193 and 200 MVA. Which overload
   timer starts, and what happens to the timer if flow later falls to 150 MW?
4. For an outage of branch $k$, write the post-contingency flow on branch
   $l$ in terms of the base flows and the LODF.
5. In the ordinary-year results, what does N-1 security cost, what EENS does
   it save between O1 and O2, and how does the implied cost per avoided MWh
   compare with the 10,000 USD/MWh VOLL? Why is the answer different in a
   storm?
6. If a storm week has 7 branch permanent failures, what repair crew count
   would you choose from the 50x results, and what does it do to waiting
   time?
7. Why does the two-step example shed 0.13 MW at the 60 s corrective step,
   and where does that shed load go at the 300 s redispatch?
8. Why is the ordinary-year O0 EENS not treated as a headline result?

<details>
<summary>Short answers</summary>

1. The branch repair at 0.25 h with priority 2, because it has the same time
   as the unit failure (priority 1) but is processed immediately after it.
2. Under FCFS, B arrives earlier and is chosen after A at 2.5 h, so C waits
   until 4.0 h and completes at 6.5 h. Under largest relief, C has higher
   score (100 against 80), starts at 2.5 h and completes at 5.0 h.
3. Flow 180 MVA is between `rateA` and `rateB`, so the 900 s timer starts.
   If flow later falls to 150 MW below `rateA`, the timer is cancelled.
4. $f_l^{(k)} = f_l + \mathrm{LODF}_{l,k} f_k$ for $l$ different from $k$.
5. In ordinary years O2 costs 0.923 million USD/yr more than O1 and avoids
   8.7 MWh/yr, an implied 106,000 USD per avoided MWh against the 10,000
   USD/MWh VOLL. In storms, O2 avoids 28 to 525 MWh per week and pays for
   itself after about 4.5, 0.68 or 0.19 storm weeks per year at 20x, 50x or
   100x severity because the preventive dispatch stays secure when several
   outages overlap.
6. Four crews reduces EENS to about 888 MWh/week and total waiting to about
   0.8 h in this sample, compared with 1,324 MWh/week and 129 h for one crew.
   The choice balances the extra crew cost, which is not modelled here.
7. The expensive unit can ramp up by only 0.67 MW in 60 s, so with the line
   limited to `rateB` 49.2 MW it can serve only 49.2 MW on the line and the
   rest of the 50 MW load is shed temporarily. At the 300 s redispatch the
   ramp budget allows the expensive unit to reach 3 MW, the line falls to
   `rateA` 47 MW and all 50 MW is served again.
8. Its value is dominated by the overload re-energisation assumption: the
   four-seed EENS falls from 3.06 million MWh/yr with full crew repair to
   0.52 million MWh/yr with the 1 h fixed re-energisation, and ranges from
   0.32 to 0.83 million over 0.25 to 4 h. It is a "what if nobody acts"
   reference, not an operating policy comparison.

</details>
