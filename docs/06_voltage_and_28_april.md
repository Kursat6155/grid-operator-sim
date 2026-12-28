# Voltage, reactive power and the 28 April 2025 Iberian overvoltage cascade

This page starts with the plain idea of why voltage can become too high,
works a two-bus example by hand, and then applies a frozen teaching model to
the overvoltage cascade reported for 28 April 2025. It assumes basic algebra
and the power-flow idea from `03_network_and_cascades.md`; the hand examples
need only a calculator.

**Source for event facts.** The only source used for the event is the ENTSO-E
Expert Panel media presentation on the Final Report, 20 March 2026, "28 April
2025 Blackout in Spain and Portugal"
([presentation](https://eepublicdownloads.blob.core.windows.net/public-cdn-container/clean-documents/Publications/2025/iberian-blackout/260318_Final%20report_press%20%62riefing%20PPT_Final.pdf)).
Slide numbers are given in brackets. The 472-page Final Report itself was not
read, so this page uses only the selected facts in the presentation and does
not claim a full account of the event. It assigns no blame: the presentation
states that the report assigns no liability [slide 4] and that there is no
single root cause [slides 12, 24].

## The idea in plain words

An alternating-current transmission grid must keep both active power and
reactive power balanced at every bus. Voltage magnitude is closely tied to the
local reactive balance. Two effects matter on a lightly loaded 400 kV
transmission corridor:

- **Line charging raises voltage.** A long overhead line has capacitance to
  earth. When active power flow falls, the series reactive drop and loss along
  the line fall, while the charging injection remains, so the receiving-end
  voltage rises. The presentation states that lower line loading raised voltage
  [slides 16, 18].
- **Shunt reactors absorb reactive power.** Reactors switched to earth lower
  the voltage. In the presentation, reactors were switched manually, about
  58% of the reactive capacity of Spanish shunt reactors was connected at
  12:32, and the rest could not be connected in time [slide 19].

Voltage control is not automatic for every plant. In the presentation,
renewables operating at a fixed power factor have reactive output that follows
active output rather than voltage [slide 14]. Some conventional units
diverged from the reactive output required of them [slide 15], and many
protection settings diverged from requirements or were not aligned with
system needs [slide 20]. The presentation gives upper voltage limits at 400 kV:
435 kV in Spain as a value that may occur on occasion, and 420 kV in Portugal
[slide 13].

The event is reported as the first blackout of its kind in Europe caused by
overvoltage [slide 6]. The sequence in the presentation is:

- 12:32:57: 355 MW lost at Granada, from wind, photovoltaic and thermo-solar
  plants [slide 8].
- 12:33:16: 727 MW lost at Badajoz, from photovoltaic and thermo-solar plants
  [slide 8].
- 12:33:17: 928 MW lost across Segovia, Huelva, Badajoz, Sevilla and Caceres,
  from photovoltaic and wind plants [slide 8].
- 12:33:19: frequency falls and synchronism is lost; 12:33:21: AC lines to
  France and Morocco are disconnected; automatic load shedding ran but could
  not stop an overvoltage collapse [slide 9].

No other numbers about the event are used on this page.

## Two-bus example by hand

Use a 1 GVA base and a 400 kV base. A stiff grid at voltage $E$ behind
reactance $X$ feeds a southern area bus at voltage $V$. The bus exports active
power $P$ to the grid, injects reactive power $Q$ (negative means absorption),
and has net shunt susceptance $b$ (line charging minus reactors). All
quantities are per unit. The magnitude equation is

```math
(E V)^2 = (P X)^2 + ((1 - b X) V^2 - Q X)^2 .
```

With $k = 1 - b X$, this is a quadratic in $V^2$. The upper (normal operating)
root is

```math
V^2 = \frac{2 k Q X + E^2 + \sqrt{(2 k Q X + E^2)^2 - 4 k^2 X^2 (P^2 + Q^2)}}{2 k^2} .
```

There is no solution when the expression under the square root is negative or
when $k = 0$; the package raises a clear error in those cases.

**A first hand case with no power transfer.** Put $P = 0$ and $Q = 0$,
$E = 1.02$, $X = 0.04$ and $b = 1.8$. Then $k = 1 - 1.8 \times 0.04 = 0.928$
and

```math
V = \frac{E}{1 - b X} = \frac{1.02}{0.928} = 1.0991\ \mathrm{p.u.} = 439.7\ \mathrm{kV} .
```

Line charging alone would lift this bus to 439.7 kV, above the Spanish limit
of 435 kV in the presentation [slide 13].

**The model at its starting point.** Put $P = 5.51$ GW (the eight groups plus
the initial 0.5 GW ramp term), fixed power factor 0.98, so
$Q = -\tan(\arccos 0.98) P = -1.1189$ GVar, and keep $b = 1.8$. The upper
root is $V = 1.027636\ \mathrm{p.u.} = 411.1$ kV. The large reactive absorption
of the fixed-power-factor plant brings the bus below the no-transfer value.

In the model the reactive injection is

```math
Q = -\tan(\arccos 0.98) P (1 - c) - 0.33 u c P ,
```

```math
u = \mathrm{clip}\left(\frac{V_{\mathrm{kV}} - 400}{20}, -1, 1\right) ,
```

where $c$ is the share of connected plant on voltage control. The model solves
for $V$ by bisection on the interval from 0.8 to 1.4 p.u. with 45 halvings,
evaluating $Q$ at each trial voltage.

## Why losing a plant raises voltage here

Losing a group of renewable plants raises the voltage in this model for two
separate reasons. Take the first group, 0.355 GW at the instant before it
trips at 57.1 s. Just before the trip the model has $f = 57.1 / 80 = 0.71375$,
$b = 1.8 + 0.4 f = 2.0855$, $P = 5.153125$ GW and
$Q = -\tan(\arccos 0.98) P$, giving $V = 419.36$ kV.

1. **It stops absorbing reactive power.** Hold $P$ at 5.153125 GW and remove
   the lost plant's reactive absorption of
   $\tan(\arccos 0.98) \times 0.355 = 0.0721$ GVar. The voltage rises from
   419.36 kV to 420.67 kV, an increase of **1.30 kV**.
2. **It unloads the line.** Now reduce active export by 0.355 GW to
   4.798125 GW while keeping reactive output at the new fixed-power-factor
   value. The voltage rises from 420.67 kV to 421.87 kV, a further increase of
   **1.20 kV**.

The two effects add to 2.50 kV at the same instant; the next 0.1 s step after
the trip shows 421.88 kV because the slow ramp also reduces $P$. This is why
the loss of a plant that was absorbing reactive power can start an upward
voltage spiral: each trip raises voltage, which brings more groups above
their protection thresholds.

## The frozen model

The model in `src/gridops/voltage.py` is deliberately small and frozen; the
constants were not tuned beyond the choices listed below. It runs from
$t = 0$ to 90 s with step 0.1 s, where $t = 0$ is the model clock 12:32:00.

- **Network.** 1 GVA and 400 kV bases, $E = 1.02$ p.u., $X = 0.04$ p.u.,
  fixed power factor 0.98, and voltage-control gain 0.33.
- **Generation and shunt susceptance.**

```math
P(t) = \sum_{\mathrm{connected}} P_g + 0.5 (1 - f), \qquad f = \min\left(\frac{t}{80}, 1\right) ,
```

```math
b(t) = 1.8 + 0.4 f - 0.15 n_{\mathrm{reactors}} .
```

- **Groups and trip timers.** Eight groups have sizes 0.355, 0.727, 0.928,
  0.6, 0.6, 0.6, 0.6 and 0.6 GW, summing to 5.01 GW. The first three sizes
  come from the presentation [slide 8]; the five 0.6 GW groups are assumed.
  A group trips when its bus voltage is at or above its threshold for 0.5 s
  (five steps of 0.1 s, counting the current step).
- **Thresholds.** The thresholds are 419.3, 424.5, 426, 427, 428, 429, 430
  and 431 kV. The first three thresholds were **chosen** so that the model
  trips at the reported times 57.1, 76.1 and 76.6 s (about 57, 76 and 77 s
  after 12:32:00); the later thresholds are also chosen. With protection
  review, every threshold is 440 kV.
- **Reactors.** A manual command at time $q$ connects one reactor step 60 s
  later. Automatic reactors have $n$ steps; one connects each time the
  voltage has stayed at or above 420 kV for 5 s, then the timer restarts.
- **Step order.** In each step the voltage is solved first, then automatic
  reactor timers update, then group trip timers update.

The player of this simulation knows what is coming; the operators in the
event did not. That asymmetry is the point of the what-if measures below, not
a claim that the operators could have known the future sequence.

### What is reported, chosen or assumed

| Item | Status | Value or note |
| --- | --- | --- |
| Three group sizes | Reported [slide 8] | 0.355, 0.727, 0.928 GW and their reported times; model puts them at 57.1, 76.1, 76.6 s after its 12:32:00 start |
| First three trip thresholds | Chosen | 419.3, 424.5, 426 kV so model trip times match the reported times; agreement is not validation |
| Remaining five group sizes | Assumed | 0.6 GW each, 3.0 GW total |
| Remaining five thresholds | Chosen | 427, 428, 429, 430, 431 kV |
| Protection review | What-if | All thresholds 440 kV |
| $E$, $X$ | Assumed | 1.02 p.u., 0.04 p.u. on 1 GVA, 400 kV |
| Power factor, voltage-control gain | Assumed | 0.98; 0.33 per unit voltage deviation |
| $b$ at $t = 0$, final rise of $b$ | Assumed | 1.8; plus 0.4 over the 80 s ramp |
| Ramp | Assumed | 0.5 GW falling linearly over 80 s |
| Reactor step, manual delay | Assumed | 0.15 susceptance step; 60 s |
| Automatic reactor rule | Assumed | One step after 5 s at or above 420 kV |
| Trip dwell | Assumed | 0.5 s |
| Event facts and slide numbers | Reported | Presentation on the Final Report, 20 March 2026; 472-page report not read |

## Results

With no action, the starting voltage is 411.1 kV, the maximum is 447.4 kV,
the first three groups trip at 57.1, 76.1 and 76.6 s, and all 5.01 GW is
lost. The three reported trip times agree with the model because the first
three thresholds were chosen to produce them, so this agreement is **not
validation**.

![Voltage against time for no action, manual commands at 15 s and 20 s, and 50% voltage control](img/voltage_cascade.png)

<!-- table:voltage_measures -->
| Measure | First trip (s) | MW lost | Maximum voltage (kV) |
| --- | --- | --- | --- |
| No action | 57.1 | 5010.0 | 447.37 |
| Voltage control 10% | 64.5 | 355.0 | 424.07 |
| Voltage control 20% | 71.8 | 355.0 | 423.01 |
| Voltage control 30% | 78.9 | 355.0 | 421.95 |
| Voltage control 50% | none | 0.0 | 418.22 |
| Protection review (440 kV) | none | 0.0 | 422.68 |
| Automatic reactors, 1 step | 57.1 | 355.0 | 422.58 |
| Automatic reactors, 2 steps | 57.1 | 355.0 | 422.58 |
| 1 manual command at 0 s | 57.1 | 355.0 | 422.26 |
| 4 manual commands at 10 s | 57.1 | 355.0 | 423.68 |
| 4 manual commands at 15 s | 57.1 | 355.0 | 424.39 |
| 4 manual commands at 20 s | 57.1 | 5010.0 | 447.36 |

<!-- table:voltage_measures_end -->

The first group still trips in every manual and automatic measure because
the response begins after the first threshold has been reached. Four manual
commands issued at 15 s connect at 75 s, before the second group trips at
76.1 s, and keep total loss to 0.355 GW; four commands at 20 s connect at
80 s, after the cascade has already run, and lose all 5.01 GW. In the
simulation the commands at 20 s give a maximum of 447.36 kV, almost identical
to no action, because their connection is too late to change the cascade.

### Latest manual command time

<!-- table:voltage_latest -->
| Manual steps issued | Latest command time (s) | Voltage at command (kV) | First trip (s) | MW lost |
| --- | --- | --- | --- | --- |
| 1 | 16.1 | 413.4 | 57.1 | 355.0 |
| 2 | 16.1 | 413.4 | 57.1 | 355.0 |
| 4 | 16.1 | 413.4 | 57.1 | 355.0 |

<!-- table:voltage_latest_end -->

At 0.1 s resolution the latest command time is 16.1 s for 1, 2 and 4 steps:
it connects at 76.1 s, just before the second group's 0.5 s trip timer
finishes. The voltage at that moment is 413.4 kV, still a normal-looking
value. One reactor step is already enough if it arrives in time, which is
why 1, 2 and 4 steps share the same latest time. Do not read it as a
deadline that the real operators missed: it depends on the assumed 60 s delay and the chosen protection
thresholds.

## The browser level

Level 6 of *Keep the Lights On* runs this same frozen model from 12:32:00 for
90 s with 0.1 s steps. Before starting, the player chooses plants on voltage
control (0-50% in steps of 10, 10 teaching units per percent), protection
review (400 units) and automatic reactors (0-2, 150 units each) within a
600-unit budget. During the run the player may send up to four free reactor
commands, each connecting one reactor 60 s after it is sent. The win rule is
no more than 355 MW lost at 90 s (one group) within budget; the score is 0 if
not won, otherwise round(60 + 25 if nothing is lost + 15 (1 - cost / 600)).
The screen plots voltage from 400 to 450 kV with the 420 kV Portugal and
435 kV Spain lines, draws the three reported trips as ticks on the time axis
and always states that the model is a teaching model with chosen numbers, the
operators did not know what was coming, and the report assigns no liability,
with links to the ENTSO-E presentation and this page.

## Robustness over random parameters

The study draws 500 independent uniform random cases with seed 2025: $X$ from
0.03 to 0.05, power factor from 0.97 to 0.99, final rise of $b$ from 0.3 to
0.5, ramp from 0.3 to 0.7 GW, reactor step from 0.10 to 0.20, each of the
eight thresholds shifted by plus or minus 1.5 kV and then sorted, and manual
delay from 45 to 75 s. The $b$ value at $t = 0$ stays 1.8. Each measure from
the table above is run on every case.

<!-- table:voltage_robustness -->
| Measure | Cascade share (%) | Lose everything share (%) | Cases worse than no action |
| --- | --- | --- | --- |
| No action | 56.0% | 56.0% | 0 |
| Voltage control 10% | 43.6% | 43.6% | 0 |
| Voltage control 20% | 30.8% | 30.8% | 0 |
| Voltage control 30% | 19.4% | 19.4% | 0 |
| Voltage control 50% | 1.4% | 1.4% | 0 |
| Protection review (440 kV) | 0.0% | 0.0% | 0 |
| Automatic reactors, 1 step | 28.2% | 28.2% | 0 |
| Automatic reactors, 2 steps | 12.0% | 12.0% | 0 |
| 1 manual command at 0 s | 31.4% | 31.0% | 0 |
| 4 manual commands at 10 s | 40.0% | 39.4% | 0 |
| 4 manual commands at 15 s | 44.6% | 44.0% | 0 |
| 4 manual commands at 20 s | 50.6% | 49.8% | 0 |

<!-- table:voltage_robustness_end -->

![Share of random cases with a cascade for each measure](img/voltage_robustness.png)

A cascade here means losing more than 0.355 GW; "lose everything" means all
5.01 GW of groups trip. In this sample no measure lost more than no action in
any of the 500 cases, so the cases where a measure is worse than doing nothing
are zero for every measure. The results are still modest in several places:
no action cascades in only 56.0% of the random cases, so in 44.0% of them the
frozen model does not start a cascade at all; voltage control at 50% still cascades in 1.4% of cases, and the manual
measures issued later than 0 s do worse than a single command at 0 s because
the random delay can push their connection past the second trip. Protection
review has zero cascades in all 500 cases because a 440 kV threshold was
never reached, not because the overvoltage disappeared. This result is partly
built in: the model stops pushing the voltage up after 80 s. A push that went
on for longer would reach 440 kV as well, so read it as "more margin buys
time", not as "protection settings solve the problem".

## Related open work and limitations

Other open projects on the same event include
[Malborne2/iberian-blackout-pscad](https://github.com/Malborne2/iberian-blackout-pscad),
[brmurray/apagon_april28](https://github.com/brmurray/apagon_april28) and
[allan1821/spain-blackout-explainer](https://github.com/allan1821/spain-blackout-explainer).
This page does not claim to be the first model of the event; it is a small
teaching simulation with a frozen set of assumptions.

- The model is a single two-bus equivalent, not a full AC network with
  hundreds of buses, tap changers, limiters or actual plant controllers.
- The trip thresholds, their dwell time, the electrical parameters, the
  reactor delays and the five later groups are assumptions or choices. The
  first three thresholds were chosen to match the three reported times; that
  match is not validation.
- The reactive model uses one power factor for fixed-power-factor plant and a
  linear voltage-control term for the rest. It does not model field-current
  limits, overexcitation protection, dynamic voltage stability or frequency
  variation after 12:33:19.
- The event facts come from a media presentation on the Final Report; the
  472-page report itself was not read. No liability is assigned and no
  single root cause is asserted.
- The 500 random cases vary only the listed parameters, independently and
  uniformly within ranges chosen for this study. They are sensitivity cases,
  not calibrated probabilities.

## Exercises

1. With $P = Q = 0$, $E = 1.02$, $X = 0.04$ and $b = 1.8$, what are $V$ in
   per unit and in kV on the 400 kV base?
2. Using the upper-root formula at $P = 5.51$ GW, $b = 1.8$, $E = 1.02$,
   $X = 0.04$ and power factor 0.98, what is the bus voltage in kV?
3. For the first 0.355 GW group, how many kV of the trip-time voltage rise
   come from stopping reactive absorption and how many from unloading the
   line?
4. What is the latest manual command time at 0.1 s resolution that keeps
   losses at or below 0.355 GW, and what is the voltage at that moment?
5. In the 500 random cases, what share of cases cascades with no action and
   what share cascades with protection review, and why does a single manual
   command at 0 s do better than four commands at 15 s?

<details>
<summary>Short answers</summary>

1. $V = 1.0991$ p.u., which is 439.7 kV.
2. $V = 1.027636$ p.u., which is 411.1 kV.
3. Stopping reactive absorption raises voltage by 1.30 kV and unloading the
   line raises it by 1.20 kV, a total of 2.50 kV at that instant.
4. 16.1 s; the voltage at that moment is 413.4 kV. The command connects at
   76.1 s, just before the second group trips.
5. No action cascades in 56.0% of cases and protection review in 0.0%; the
   command at 0 s connects earlier in the random 45-75 s delay window, so it
   has a lower cascade share (31.4%) than four commands at 15 s (44.6%).

</details>
