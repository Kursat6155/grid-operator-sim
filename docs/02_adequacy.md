# Capacity adequacy: exact outage tables and sequential simulation

This page explains generating adequacy from the idea of a coin toss to an
exact capacity-outage convolution and a chronological Monte-Carlo check on
the IEEE Reliability Test System 1979 (RTS-79). It assumes basic probability
and Python. The benchmark is the published RTS-79 result.

## The idea in plain words

Suppose a system has enough installed capacity for its peak load, but units
fail at random. At any hour the available capacity is the installed capacity
minus whichever units are out of service. If available capacity is below
demand, some load cannot be served. Two standard annual indices summarise
this:

- **LOLE** (loss of load expectation): expected number of hours per year in
  which available capacity is below load, in hours per year (h/yr).
- **EENS** (expected energy not supplied): expected unserved energy, in
  megawatt-hours per year (MWh/yr).

The model ignores the transmission network. It answers a planning question:
"given unit sizes and forced outage rates, how reliable is the generation
fleet against the hourly load shape?"

## Hand-worked two-unit example

Take two units: 100 MW with forced outage rate 0.1 and 50 MW with forced
outage rate 0.2. Load is constant at 120 MW for one hour. With independent
outages the capacity states are:

<!-- table:hand_example -->
| Available capacity (MW) | Probability | Deficit at 120 MW (MW) | Expected unserved (MWh/h) |
| --- | --- | --- | --- |
| 0 | 0.02 | 120 | 2.40 |
| 50 | 0.08 | 70 | 5.60 |
| 100 | 0.18 | 20 | 3.60 |
| 150 | 0.72 | 0 | 0.00 |

<!-- table:hand_example_end -->

The loss-of-load probability is $0.02 + 0.08 + 0.18 = 0.28$, so for a
one-hour period LOLE is 0.28 h and

$$
\mathrm{EENS} = 0.02\times 120 + 0.08\times 70 + 0.18\times 20
= 2.4 + 5.6 + 3.6 = 11.6\ \mathrm{MWh}.
$$

This is the same result as the short example in `00_basics.md`, written as a
state table. The code returns it in `adequacy.two_unit_hand_example()`.

## Method: capacity outage table

Each unit group has capacity $c$, count $n$ and forced outage rate $p$. The
forced outage rate is derived from mean time to failure and mean time to
repair:

$$
p = \frac{\mathrm{MTTR}}{\mathrm{MTTF} + \mathrm{MTTR}}.
$$

For one group, the probability of $k$ units being out is the binomial term
$\binom{n}{k}p^k(1-p)^{n-k}$, giving outage capacity $kc$. Groups are
combined by convolution: if the current table has state $o$ with probability
$q_o$ and a group has state $g$ with probability $r_g$, the new probability
at $o+g$ increases by $q_o r_g$. The RTS-79 fleet has 32 units in nine size
groups; the exact convolution produces 3180 capacity states spanning 0 to
3405 MW.

For an hourly load $L_h$, let $C$ be available capacity with probability
distribution $p_C$. Then

$$
\mathrm{LOLP}(L_h) = \Pr(C \lt L_h),
\qquad
\mathrm{EENS}(L_h) = \mathrm{E}\left[\max(L_h - C, 0)\right].
$$

The annual indices are sums over the 8,736 hourly load values:

$$
\mathrm{LOLE} = \sum_{h=1}^{8736}\mathrm{LOLP}(L_h),
\qquad
\mathrm{EENS} = \sum_{h=1}^{8736}\mathrm{EENS}(L_h),
$$

with each hourly value in MW and one hour per step, so EENS is in MWh. The
IEEE RTS year is 52 weeks of 7 days of 24 hours, equal to 8,736 hours; no
8760-hour rescaling is applied.

## Building the 8,736-hour load curve

The load table in `data/raw/` gives percentages, not MW. The curve uses the
standard RTS-79 annual peak of 2850 MW. Each hour is

$$
L_h = 2850 \times p_{\mathrm{week}} \times p_{\mathrm{day}}
\times p_{\mathrm{hour}},
$$

where all three percentages are divided by 100. Weeks 1 to 8 and 44 to 52
are winter, weeks 18 to 30 are summer, and the remaining weeks are
spring/fall. Each week starts on Monday; Monday to Friday use the weekday
hourly shape and Saturday and Sunday the weekend shape. The resulting curve
has 8,736 values, peak 2850 MW, mean about 1751 MW.

## Method: sequential Monte Carlo

The second method simulates the units in time instead of convolving
probabilities. Each unit alternates between up and down states with
exponential durations of mean MTTF and MTTR. At $t = 0$ each unit is placed
up or down with stationary probability $1-p$ or $p$; because exponential
durations are memoryless, the residual time is still exponential with the
same mean. The resulting capacity is compared with the hourly load to count
deficit hours and sum unserved energy for each simulated year.

The implementation uses independent years with a fixed seed, so results are
reproducible. With $N$ years, the sample mean has standard error
$s/\sqrt{N}$, where $s$ is the sample standard deviation of the annual
indices. The 95% interval is reported as

$$
\bar{x} \pm 1.96\frac{s}{\sqrt{N}}.
$$

The example uses 2000 years with seed 20190809.

## Results on the IEEE RTS-79 data

The exact reproduction of the published values is:

- LOLE = **9.3942 h/yr** against the published 9.394 h/yr.
- EENS = **1176.3 MWh/yr** against the published 1176 MWh/yr.

The sequential simulation agrees within its sampling interval:

<!-- table:adequacy_results -->
| Metric | Exact | Sequential Monte Carlo mean | 95% CI | Published |
| --- | --- | --- | --- | --- |
| LOLE (h/yr) | 9.3942 | 9.391 | [8.654, 10.128] | 9.394 |
| EENS (MWh/yr) | 1176.3 | 1201.7 | [1064.3, 1339.1] | 1176 |

<!-- table:adequacy_results_end -->

![Sequential Monte Carlo convergence to the exact RTS-79 indices](img/adequacy_convergence.png)

The convergence figure shows the running mean with its 95% confidence band
against the exact value. Both exact values lie inside the intervals. The
relative width is still noticeable after 2000 years because a small number
of high-deficit years dominate both indices: annual LOLE has standard
deviation about 16.8 h and EENS about 3135 MWh, so the confidence interval is
about 1.5 h/yr wide for LOLE and about 275 MWh/yr wide for EENS. A tighter
interval needs more years, not fewer; the fixed seed makes the reported run
repeatable.

The hand example returns LOLE 0.28 h and EENS 11.6 MWh. The exact code checks
the state probabilities 0.02, 0.08, 0.18 and 0.72 directly.

## Limitations

- Units have two states and independent outages. Common-cause outages,
  derating, start-up failures and maintenance schedules are not included.
- The load curve is deterministic and repeats the weekly and seasonal shapes
  without weather or load uncertainty.
- The network is omitted; transmission limits and geographic dispatch are
  separate questions handled in `03_network_and_cascades.md`.
- The Monte Carlo confidence interval assumes independent simulated years;
  the sequential years are independent by construction, but only one seed is
  reported. Changing the seed moves the mean within the stated interval.
- The RTS-79 benchmark is a small 32-unit fleet; the relative sampling error
  would be smaller for a larger, more diversified fleet.

## Exercises

1. In the two-unit example, what are LOLE and EENS if load rises to 110 MW?
2. A single 100 MW unit has forced outage rate 0.05 and supplies 120 MW for
   two hours. What are LOLP, LOLE and EENS?
3. For the RTS-79 exact run, how many capacity states are in the outage
   table and what is the total installed capacity?
4. Why is the 95% confidence interval for LOLE about 1.5 h/yr wide even
   after 2000 simulated years?
5. Convert 9.394 h/yr into an approximate expected number of loss-of-load
   events per year if each event lasts one hour.

<details>
<summary>Short answers</summary>

1. A 110 MW load is served only when both units are up (150 MW), so LOLP is
   $0.28$ still, but the deficit states become 110, 60 and 10 MW:
   EENS $= 0.02\times 110 + 0.08\times 60 + 0.18\times 10 = 8.8$ MWh.
2. LOLP is 0.05 each hour; LOLE $= 2\times 0.05 = 0.1$ h; EENS
   $= 2\times 0.05\times 20 = 2$ MWh.
3. 3180 capacity states and 3405 MW total capacity.
4. Annual indices are highly variable: most years have no loss of load, and
   rare high-deficit years dominate the mean; the standard deviation is much
   larger than the mean.
5. About 9.4 one-hour loss-of-load events per year in expectation; LOLE does
   not count events when one event lasts several hours.

</details>
