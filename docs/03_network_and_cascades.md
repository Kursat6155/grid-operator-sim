# Network flows, redispatch and cascading line outages

This page moves from a single bus to the IEEE RTS-24 network. It starts with
the DC power-flow idea and a three-bus hand solution, then covers the AC
Newton check, linear redispatch with minimum load shedding, and a
quasi-static cascading outage model. It assumes matrix algebra and basic
linear programming; the hand examples need only arithmetic.

## The idea in plain words

Power does not choose its path like road traffic; in an alternating-current
network it follows Kirchhoff's laws and the line impedances. A common
planning approximation is the **DC power flow**: assume voltages are all one
per unit, ignore resistance and reactive power, and let active power on a
line be proportional to the angle difference between its ends. It gives a
linear system of equations.

Three operational questions follow:

- **Power flow.** For a given generation and load, what are the line flows?
  We check DC against an AC Newton-Raphson solution that includes resistance,
  voltage magnitudes and reactive power.
- **Redispatch and load shedding.** If line limits are binding, can cheaper
  generation be moved or, as a last resort, can some load be shed? This is a
  linear program with HiGHS.
- **Cascades.** If an overloaded line trips after a time that depends on how
  far it is above its rating, and the network splits into islands, how much
  load is lost with no operator action?

## Hand-worked three-bus DC solution

Consider three buses with bus 1 as slack. Buses 2 and 3 each have a 50 MW
load. Three lossless lines have reactances 0.1, 0.2 and 0.4 per unit on a
100 MVA base. For a line from $i$ to $j$, the DC flow in MW is

$$
P_{ij} = \frac{100}{x_{ij}}(\theta_i - \theta_j).
$$

The nodal injections sum to zero at each non-slack bus. With $\theta_1 = 0$:

$$
\frac{100}{0.1}(\theta_2) + \frac{100}{0.4}(\theta_2 - \theta_3) = -50,
$$

$$
\frac{100}{0.2}(\theta_3) + \frac{100}{0.4}(\theta_3 - \theta_2) = -50.
$$

Equivalently $1250\theta_2 - 250\theta_3 = -50$ and
$-250\theta_2 + 750\theta_3 = -50$. Solving gives

$$
\theta_2 = -0.0571429\ \mathrm{rad}, \qquad
\theta_3 = -0.0857143\ \mathrm{rad}.
$$

The line flows from the from-bus to the to-bus are then

$$
P_{12} = 1000(\theta_1 - \theta_2) = 57.14\ \mathrm{MW},
$$

$$
P_{13} = 500(\theta_1 - \theta_3) = 42.86\ \mathrm{MW},
$$

$$
P_{23} = 250(\theta_2 - \theta_3) = 7.14\ \mathrm{MW}.
$$

Power leaves the slack bus 1 towards buses 2 and 3. Bus 2 receives 57.14 MW
from line 1-2 and sends 7.14 MW on line 2-3, a net of 50 MW, matching its
load. Bus 3 receives 42.86 MW from line 1-3 and 7.14 MW from line 2-3, a
net of 50 MW. The test suite checks these values to $10^{-8}$ MW.

## Method: parser and DC power flow

`network.parse_matpower` is a small parser for the MATPOWER `.m` case file.
It reads the `bus`, `gen`, `branch`, `gencost`, `areas` and `baseMVA`
sections, strips `%` comments and maps columns to dataclasses. For the RTS-24
case it finds 24 buses, 33 generators, 38 branches, a 100 MVA base, total
load 2850 MW and total generator capacity 3405 MW.

The DC model builds the branch susceptance $b_l = 1/(x_l t_l)$, where $t_l$
is the transformer tap ratio (one when the file gives zero). With the branch
incidence matrix $C$ (one row per active branch, +1 at the from bus and -1 at
the to bus) and $W = \mathrm{diag}(100 b_l)$, the bus susceptance matrix and
line-flow matrix are

$$
B_{\mathrm{bus}} = C^{\mathsf{T}} W C, \qquad F = W C.
$$

Given bus injections $P$ in MW, the angle vector satisfies
$B_{\mathrm{bus}}\theta = P$. One slack angle per connected island is fixed
to zero and the remaining equations are solved with NumPy. Each island must
have zero net injection; otherwise the solver raises an error, which is why
the cascade model balances islands separately. DC flows are $F\theta$.

## Checking DC against an AC Newton solution

The AC model builds the complex admittance matrix $Y$ including resistance,
line charging, tap ratios and bus shunts, then solves the polar power-flow
equations with a Newton-Raphson iteration. It uses 24 buses, 33 generators,
one slack bus at bus 13 and fixed voltage magnitudes at PV buses. The solver
converges in 4 iterations with a maximum mismatch below $10^{-8}$ per unit;
total active loss is 44.53 MW.

To compare the two models fairly, the AC solution supplies the net bus
injections and the AC total loss is subtracted from the slack injection, so
the DC system has zero net injection. DC flows are then compared with AC
active power at the from end of each branch:

<!-- table:network_validation -->
| Metric | Value |
| --- | --- |
| AC Newton iterations | 4 |
| AC total loss (MW) | 44.53 |
| DC versus AC median absolute error (MW) | 1.46 |
| DC versus AC maximum absolute error (MW) | 10.70 |
| Median error (share of rating) | 0.63% |
| Maximum error (share of rating) | 2.14% |

<!-- table:network_validation_end -->

The typical (median) line error is 1.46 MW, or 0.63% of a line rating; the
worst line error is 10.70 MW on a 500 MW line (2.14% of rating), while the
AC total losses are 44.53 MW. The per-branch table is saved in
`results/network_validation.csv`. The DC model is therefore a reasonable
screening approximation, with the expected bias of ignoring resistance and
losses.

## Redispatch and minimum load shedding LP

For each bus we choose generator outputs $P_g$ and shed load $s_i$. Variables
are generator outputs, bus load shedding and bus angles with one reference
angle fixed. The constraints are:

- active power balance at every non-reference bus and total generation plus
  shedding equal total load;
- generator bounds $P_g^{\min} \le P_g \le P_g^{\max}$;
- branch flows from $F\theta$ within $\pm$ the continuous rating `rateA`;
- non-negative shedding up to the local load.

The objective is

$$
\min \sum_g c_{1,g} P_g + \mathrm{VOLL}\sum_i s_i,
$$

where $c_{1,g}$ is the linear marginal cost coefficient from the case file
(quadratic terms are ignored because the solver is a linear program) and
VOLL is a value of lost load of 10,000 USD/MWh. The largest generator marginal
cost is 130 USD/MWh, so VOLL is above every marginal cost: the LP minimises
total shed energy first and redispatch cost second. HiGHS solves the LP.

A small hand case: two buses, bus 1 has a cheap 100 MW generator at 10 USD/MWh,
bus 2 has an 80 MW load and an expensive 100 MW generator at 100 USD/MWh, and
the line has a 30 MW limit. The optimum sends 30 MW from bus 1, generates
50 MW at bus 2, sheds nothing and costs $30\times 10 + 50\times 100 = 5300$ USD/h.
If the line limit drops to 10 MW and the expensive unit is capped at
40 MW, the LP must shed 30 MW at bus 2.

On the RTS-24 case, both annual peak load and a stressed 110% load level are
served with zero shedding:

<!-- table:dispatch -->
| Case | Load (MW) | Shed (MW) | Linear generation cost (USD/h) | Maximum branch loading (%) |
| --- | --- | --- | --- | --- |
| Annual peak (100%) | 2850 | 0.00 | 47737.1 | 73.2 |
| Stressed (110%) | 3135 | 0.00 | 61056.2 | 92.9 |

<!-- table:dispatch_end -->

The 110% case is close to a line limit (92.9% of rating), so it is a useful
stressed starting point for outages. At 120% of peak the LP begins to shed
load, but that level is not used for the main outage tables.

## Cascade rule and island balancing

This rule is a **modelling choice**, not a protection standard. Each branch
has three ratings from the case file: continuous `rateA`, long-time emergency
`rateB` and short-time emergency `rateC`. A line starts an overload timer
when its absolute flow exceeds `rateA`. While it remains overloaded the trip
time depends on the tier:

- between `rateA` and `rateB`: trips after 900 s;
- between `rateB` and `rateC`: trips after 60 s;
- above `rateC`: trips after 1 s.

The timers are latched from the start of the overload; if a line falls back
below `rateA` before its deadline, the timer is cancelled. If its loading
jumps to a higher tier after the shorter limit has already passed, it trips at
once. A flow within 1 kW of a rating counts as on the rating. When several lines
reach their deadline together they trip together. After each topology
change, connected components are found with a simple graph search. Each
island is balanced separately:

- if demand exceeds generation, load is shed proportionally to bus load;
- if generation exceeds demand, generation is tripped proportionally to bus
  generation.

No operator redispatch is allowed, and generation and load are otherwise
fixed. The DC flow is then solved per island, overloads are re-evaluated and
the process repeats until no line is overloaded (stable) or the step limit
is reached. Every island's net balance and the bus injection-to-flow
conservation is recorded; the maximum residual across all scenarios is about
$10^{-11}$ MW.

## Results for all N-1 and N-2 branch outages

All 38 single-branch outages and all 703 pairs of branch outages were run at
annual peak and at 110% of peak load:

<!-- table:cascade_summary -->
| Load level | N-1 cases | N-1 with shed | N-1 max shed (MW) | N-2 cases | N-2 with shed | N-2 max shed (MW) | Worst pair | Extra trips | Conservation max (MW) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Annual peak | 38 | 1 | 68.0 | 703 | 77 | 1023.0 | 7+21 | 3 | 7.28e-12 |
| Stressed 110% | 38 | 1 | 162.5 | 703 | 70 | 1255.9 | 7+18 | 6 | 5.46e-12 |

<!-- table:cascade_summary_end -->

At annual peak, only one N-1 outage loses load: outage of the radial 7-8
circuit islands bus 7. Its local generation exceeds its 125 MW load, so the
island trips 68 MW of generation and the main island must shed 68 MW because
that surplus could not be exported. At 110% load the same outage sheds
162.5 MW, again because the isolated bus has surplus generation.

For N-2 outages, 77 of 703 pairs at peak and 70 of 703 pairs at the stressed
level lose load. Fewer pairs shed load at 110% load than at annual peak
because the base dispatch is re-optimised: `base_operation` solves the
redispatch and minimum-shedding LP separately at each load level, so the
110% starting injections are a different, more economical pattern rather
than a proportional scaling of the peak flows. The worst peak pairs shed
1023.0 MW (35.89% of load); the worst stressed pairs shed 1255.9 MW (40.06%).
Several pairs tie at the worst value; the table reports the first eight by
load shed and then outage position. Branch 7 is the 3-24 tie and appears in
many severe pairs; branch 18 is 11-13 and branch 21 is 12-23.

<!-- table:worst_pairs -->
| Load level | Rank | Outage pair | Load shed (MW) | Load shed share (%) | Extra trips | Extra trip branches | Cascade time (s) | Islands |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Annual peak | 1 | 7+21 | 1023.0 | 35.89% | 3 | 23, 22, 28 | 901.0 | 3 |
| Annual peak | 2 | 7+22 | 1023.0 | 35.89% | 3 | 23, 21, 28 | 901.0 | 3 |
| Annual peak | 3 | 21+23 | 1023.0 | 35.89% | 2 | 22, 7 | 60.0 | 2 |
| Annual peak | 4 | 21+26 | 1023.0 | 35.89% | 3 | 23, 22, 28 | 901.0 | 3 |
| Annual peak | 5 | 22+23 | 1023.0 | 35.89% | 2 | 21, 7 | 60.0 | 2 |
| Annual peak | 6 | 22+26 | 1023.0 | 35.89% | 3 | 23, 21, 28 | 901.0 | 3 |
| Annual peak | 7 | 21+22 | 1023.0 | 35.89% | 5 | 23, 2, 6, 7, 26 | 2.0 | 4 |
| Annual peak | 8 | 25-1+25-2 | 767.0 | 26.91% | 1 | 27 | 1.0 | 2 |
| Stressed 110% | 1 | 7+18 | 1255.9 | 40.06% | 6 | 23, 15, 17, 21, 28, 11 | 1801.0 | 4 |
| Stressed 110% | 2 | 18+26 | 1255.9 | 40.06% | 6 | 23, 15, 17, 21, 28, 11 | 1801.0 | 4 |
| Stressed 110% | 3 | 7+21 | 1143.6 | 36.48% | 3 | 23, 22, 11 | 902.0 | 3 |
| Stressed 110% | 4 | 7+22 | 1143.6 | 36.48% | 3 | 23, 21, 11 | 902.0 | 3 |
| Stressed 110% | 5 | 21+26 | 1143.6 | 36.48% | 3 | 23, 22, 11 | 902.0 | 3 |
| Stressed 110% | 6 | 22+26 | 1143.6 | 36.48% | 3 | 23, 21, 11 | 902.0 | 3 |
| Stressed 110% | 7 | 21+22 | 1135.4 | 36.22% | 6 | 23, 2, 6, 7, 26, 11 | 121.0 | 5 |
| Stressed 110% | 8 | 21+23 | 1135.4 | 36.22% | 6 | 22, 2, 6, 7, 26, 11 | 961.0 | 5 |

<!-- table:worst_pairs_end -->

![IEEE RTS-24 schematic with worst N-2 pairs](img/network_map_worst_n2.png)

The map uses fixed schematic coordinates chosen by hand, not geographic
positions. Parallel branches between the same pair of buses share one
coordinate pair and overlap on the map, so not every branch can be traced
separately from the drawing. It highlights the worst peak pair (7+21) and the
worst stressed pair (7+18). The full tables for all 38 N-1 and 703 N-2
scenarios per load level are in `results/cascade_n1.csv` and
`results/cascade_n2.csv`.

### Example cascade: outages 7+18 at 110% load

![Cascade example timeline for outages 7+18](img/cascade_example.png)

The worst stressed pair is 7 (3-24) and 18 (11-13). Removing those two lines
creates overloads; the sequence is:

- t = 900 s: line 23 trips;
- t = 1800 s: lines 15, 17, 21 and 28 trip together, splitting the network
  into 3 islands and shedding 1010.6 MW;
- t = 1801 s: line 11 trips, leaving 4 islands and a final load shed of
  1255.9 MW.

The full event timeline and island balances are saved in
`results/cascade_example.json`. In every island, served load equals
generation to machine precision; the runaway generation is tripped
proportionally, so total load shed equals total generation tripped.

## Limitations

- DC power flow ignores resistance, losses, reactive power and voltage
  limits. The AC Newton check is one case with no reactive limits enforcement;
  it is a model comparison, not an AC feasibility study.
- The redispatch LP uses linear marginal costs only and a single fixed value
  of lost load; quadratic cost terms and startup costs are omitted.
- The cascade rule with 900 s, 60 s and 1 s tiers is a modelling choice, not
  a relay or thermal model. It uses the three MATPOWER ratings directly.
- Islands are balanced instantly by proportional shedding or generation
  tripping. Real underfrequency load shedding, governor response, protection
  zones and operator actions are not modelled.
- Only branch outages are enumerated. Generator outages, simultaneous
  unrelated faults, maintenance states, repair and cascading events beyond
  the line list are out of scope.
- Worst pairs tie: many pairs cause the same load loss because the same
  dominant tie and islands are cut. The table shows the top of a tie group,
  not a unique physical ranking.
- Schematic bus coordinates are illustrative and not geographic.

## Exercises

1. In the three-bus DC example, which line carries 7.14 MW and in which
   direction?
2. A line has ratings 175, 193 and 200 MVA. State the trip time for flows of
   180, 197 and 205 MVA under the cascade rule.
3. Why did the N-1 outage of 7-8 cause load shedding on the main island even
   though bus 7 had more generation than load?
4. After the 110% example cascade, how much generation was tripped and how
   does it compare with load shed?
5. Why does the linear LP use a VOLL above the largest generator marginal
   cost?

<details>
<summary>Short answers</summary>

1. Line 2-3 carries 7.14 MW from bus 2 to bus 3.
2. 180 MVA: 900 s; 197 MVA: 60 s; 205 MVA: 1 s (strictly above each rating).
3. Isolating bus 7 removes its generation surplus from the main island; the
   surplus cannot be exported, so the main island loses 68 MW of load and the
   island trips 68 MW of generation.
4. 1255.9 MW of generation was tripped, equal to the 1255.9 MW load shed,
   because the sum of island surpluses equals the sum of island deficits.
5. So that shedding one MWh costs more than any generation redispatch and the
   LP minimises shed energy first, generation cost second.

</details>
