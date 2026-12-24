# Basics: frequency, adequacy and networks in plain words

This page is for a reader with basic Python and secondary-school algebra.
No power-system background is assumed. After reading it you should be able to
explain the three questions in this repository, write the main equations in
words, and check a small calculation by hand.

The reading path is:

1. `00_basics.md` (this page): the ideas, units and worked examples.
2. `01_frequency.md`: the 2019 Great Britain frequency events and validation.
3. `02_adequacy.md`: capacity adequacy and the IEEE RTS-79 benchmark.
4. `03_network_and_cascades.md`: DC and AC power flow, redispatch and line
   outages.
5. `04_operating_the_grid.md`: a year of discrete-event operation, repair
   crews and operator policies.
6. `data.md`: sources, licences and processing rules.
7. `api.md`: the public Python interface.

Prerequisites: sections 1 to 4 need secondary-school algebra; `02` also uses
basic probability; `03` and `04` use matrices and linear programming. Python
is used for the worked checks but every main calculation is also shown by
hand.

## One grid, three questions

A power grid must match generation to demand at every instant. Three separate
questions follow:

- **Frequency.** If a generator or import suddenly disappears, does the
  system frequency stay inside its operating limits while automatic response
  catches up? Frequency is a system-wide quantity in hertz (Hz); Great Britain
  runs at a nominal 50 Hz.
- **Adequacy.** Over a year, how often is installed generation, after random
  outages, insufficient to meet the load? This ignores the network and asks
  about the balance of total capacity and demand.
- **Network and cascades.** Given the network, can power be routed from
  generators to loads without overloading lines? If lines trip, which islands
  form and how much load is lost?

The three models are deliberately simple and transparent. They are building
blocks for a tested simulator rather than forecasts of a particular day.

## Units

- Power $P$ is in megawatts (MW) or gigawatts (GW), with
  $1\ \mathrm{GW} = 1000\ \mathrm{MW}$.
- Energy $E$ in the frequency equation is kinetic energy stored in rotating
  machines, quoted in gigavolt-ampere-seconds (GVA.s). One GVA.s is
  1000 MVA.s.
- Frequency $f$ is in hertz. The nominal frequency is $f_0 = 50$ Hz.
- Demand damping $D$ is in MW/Hz.
- Adequacy indices are loss of load expectation (LOLE) in hours per year and
  expected energy not supplied (EENS) in megawatt-hours per year (MWh/yr).

## Worked example: initial frequency slope

When a loss of $L$ megawatts happens, the first instant is set by inertia
alone because automatic response takes seconds to act. The one-machine
equation is

$$
\frac{2E}{f_0}\frac{df}{dt} = P_{\mathrm{response}}(t) - L(t) + D(f_0 - f).
$$

Take $E = 210$ GVA.s, $f_0 = 50$ Hz and $L = 1000$ MW. Immediately after the
loss, $P_{\mathrm{response}} = 0$ and $f \approx f_0$, so

$$
\frac{df}{dt} = -\frac{f_0 L}{2E} = -\frac{50\times 1000}{2\times 210000} = -0.119\ \mathrm{Hz/s}.
$$

This is the initial slope with no response and no demand effect. It is one of
the two naive benchmarks used on 9 August 2019.

## Worked example: steady-state droop

Suppose automatic primary response delivers $1022$ MW when the frequency is
$0.5$ Hz below nominal, and demand falls by $350$ MW at $49.5$ Hz. The demand
damping is

$$
D = \frac{350\ \mathrm{MW}}{0.5\ \mathrm{Hz}} = 700\ \mathrm{MW/Hz}.
$$

If response were instantaneous, its slope would be
$1022/0.5 = 2044$ MW/Hz. With demand damping the total slope is
$2044 + 700 = 2744$ MW/Hz, so a $1000$ MW loss would settle at

$$
\Delta f = -\frac{1000}{2744} = -0.364\ \mathrm{Hz},
$$

or $f = 49.636$ Hz. This "steady-state droop only" takes no account of inertia,
lags or emergency demand disconnection; it is the second naive benchmark.

## Worked example: two generating units

Suppose a system has one 100 MW unit that is unavailable 10% of the time and
one 50 MW unit unavailable 20% of the time. Load is 120 MW for one hour.
Assuming independent outages, the four capacity states are:

- both available: 150 MW, probability $0.9\times 0.8 = 0.72$;
- only the 100 MW unit: probability $0.9\times 0.2 = 0.18$, deficit 20 MW;
- only the 50 MW unit: probability $0.1\times 0.8 = 0.08$, deficit 70 MW;
- neither: probability $0.1\times 0.2 = 0.02$, deficit 120 MW.

The loss-of-load probability is the sum of the deficit states:
$0.18 + 0.08 + 0.02 = 0.28$. For one hour, LOLE is 0.28 h and expected energy
not supplied is

$$
\mathrm{EENS} = 0.18\times 20 + 0.08\times 70 + 0.02\times 120 = 11.6\ \mathrm{MWh}.
$$

The full convolution method and the 8,736-hour RTS benchmark are in
`02_adequacy.md`.

## Worked example: a three-bus DC power flow

For a lossless line between buses $i$ and $j$ with reactance $x$, the DC
approximation says the active power flow from $i$ to $j$ is

$$
P_{ij} = \frac{\theta_i - \theta_j}{x},
$$

in per unit, multiplied by a 100 MVA base to obtain MW. Take three buses with
a slack bus 1 and loads of 50 MW at buses 2 and 3. Lines 1-2, 1-3 and 2-3 have
reactances 0.1, 0.2 and 0.4 per unit. Solving the two nodal equations gives
$\theta_2 = -0.05714$ rad and $\theta_3 = -0.08571$ rad, so the line flows
from bus 1 to bus 2 and from bus 1 to bus 3 are $57.14$ MW and $42.86$ MW,
and the flow from bus 2 to bus 3 is $7.14$ MW. The sign convention and the
hand-written B-matrix are explained in `03_network_and_cascades.md`.

## Assumptions shared by the models

- The frequency model is a single centre of inertia; it does not model
  geographic distribution, voltage or protection beyond proportional dynamic
  and enhanced response and latched static response blocks.
- The adequacy benchmark uses two-state units, independent outages and no
  transmission network.
- The network models use steady-state phasors; the DC model ignores
  resistance, voltage magnitudes and reactive power, and the cascade model
  uses a documented overload-time rule rather than relay dynamics.
- The operating model adds unit and branch failures, repair crews and hourly
  load; its choices are stated on `04_operating_the_grid.md`.

## Exercises

1. Using $E = 100$ GVA.s and $L = 500$ MW, compute the initial slope of
   frequency in Hz/s.
2. With $D = 700$ MW/Hz and an instantaneous response slope of 1000 MW/Hz,
   what steady-state frequency follows a 750 MW loss?
3. In the two-unit example, what are LOLE and EENS if the 50 MW unit has a
   10% outage rate instead of 20%?
4. In the three-bus DC example, what is the flow on line 1-3 if the load at
   bus 3 increases by 10 MW while the load at bus 2 stays at 50 MW? State
   whether you did the full linear solve.

<details>
<summary>Short answers</summary>

1. $\frac{df}{dt} = -50\times 500/(2\times 100000) = -0.125$ Hz/s.
2. Total slope is 1700 MW/Hz, so $\Delta f = -750/1700 = -0.441$ Hz and
   $f = 49.559$ Hz.
3. With $p_2 = 0.1$: LOLP $= 0.9\times 0.1 + 0.1\times 0.9 + 0.01 = 0.19$,
   and EENS $= 0.09\times 20 + 0.09\times 70 + 0.01\times 120 = 9.3$ MWh.
4. The flow changes are linear in the injections. Solving the same two nodal
   equations with injections $-50$ and $-60$ MW gives $\theta_3 = -0.1$ rad,
   so the flow from bus 1 to bus 3 is $50$ MW and the flow from bus 2 to bus 3
   is $10$ MW.

</details>
