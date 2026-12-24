# System frequency: response, inertia and the 2019 GB events

This page starts with the idea in plain words and a hand-worked calculation,
then gives the model equations, the validation design and the results on the
two recorded 2019 events in Great Britain. It assumes secondary-school
algebra; the equation uses one first-order differential equation.

## The idea in plain words

The grid is balanced when generation equals demand. Frequency is the common
speed of all synchronised machines, so when something is lost the machines
slow down together and frequency falls. Several automatic actions then push
it back:

1. **Inertia** of rotating machines buys time; more inertia means a slower
   initial fall.
2. **Dynamic primary response** and **enhanced frequency response** increase
   output in proportion to how far frequency has fallen, with time lags.
3. **Static response** consists of blocks that wait for their own trigger
   frequency and then deliver over their own time. On 9 August there were two
   static blocks: 231 MW at 49.6 Hz delivered within 1 s and 285 MW of
   secondary static at 49.7 Hz delivered within 30 s.
4. **Demand damping** means that some demand falls naturally as frequency
   falls.
5. **Low frequency demand disconnection (LFDD)** disconnects blocks of demand
   if frequency reaches a much lower threshold such as 48.8 Hz.

The model represents the whole synchronous area as one machine. It does not
model voltage, individual generators or protection details. That is enough to
compare measured and simulated frequency on a real event, and to answer
"what would more inertia or more fast response have done?"

## A hand-worked example

Suppose response is switched off, $E = 210$ GVA.s, $D = 700$ MW/Hz and the
loss is $L = 737$ MW. Starting at $f(0) = 50$ Hz, the equation

$$
\frac{2E}{f_0}\frac{df}{dt} = -L + D(f_0 - f)
$$

has the closed-form solution

$$
f(t) = f_0 - \frac{L}{D}\left(1 - e^{-t/\tau}\right),
\qquad
\tau = \frac{2E}{f_0 D}.
$$

Here $L/D = 737/700 = 1.053$ Hz and
$\tau = 2\times 210000/(50\times 700) = 12$ s. At $t = 5$ s the exponential is
$e^{-5/12} = 0.659$, so

$$
f(5) = 50 - 1.053\times(1 - 0.659) = 49.641\ \mathrm{Hz}.
$$

The initial slope is $-50\times 737/(2\times 210000) = -0.0877$ Hz/s. The
same closed form is used as an analytic check of the fixed-step integrator.

## Model equations

The state is frequency $f$, the delivered dynamic and enhanced response, and
one state for each static block. With inertia $E$ in MVA.s (the input is in
GVA.s and multiplied by 1000), the balance in MW is

$$
\frac{2E}{f_0}\frac{df}{dt} = P_{\mathrm{dyn}} + P_{\mathrm{enh}} + \sum_j P_{\mathrm{static},j} + P_{\mathrm{LFDD}} - L(t) + D(f_0 - f).
$$

Demand damping is scaled from the published figure of 350 MW at 49.5 Hz for
29 GW of demand:

$$
D = \frac{350}{0.5}\times\frac{P_{\mathrm{demand}}}{29000}
\ \mathrm{MW/Hz}.
$$

For 29 GW this gives 700 MW/Hz; for the 28 GW demand on 1 July 2019 it gives
675.9 MW/Hz.

Dynamic and enhanced response are proportional to the frequency deviation and
saturate at full output when the deviation reaches 0.5 Hz:

$$
P_k^*(t) = P_k^{\max}\min\left(\max\left(\frac{f_0 - f}{0.5},0\right),1\right),
\qquad
\tau_k\frac{dP_k}{dt} = P_k^* - P_k.
$$

The two time constants $\tau_{\mathrm{dyn}}$ and $\tau_{\mathrm{enh}}$ are the
only calibrated parameters. Each static block is an independent latched
block: when frequency first falls to its trigger frequency it turns on and
ramps linearly from zero to its MW over its own delivery time. The API
supports any number of blocks with separate trigger, delivery time and MW.
LFDD is latched when frequency first falls to 48.8 Hz and adds its step once.
A delivery scale multiplies dynamic, enhanced and every static block; the
event runs instead use explicit per-service MW for "as held" and "as
delivered" cases, so no uniform percentage is imposed.

The response services on 9 August are in
`data/raw/gb_2019_response_services.csv`. Summing the held primary values
gives 564 MW dynamic (284 mandatory and 280 firm), 227 MW enhanced, 231 MW
fast static (200 MW interconnectors and 31 MW low-frequency auction) and
285 MW of secondary static at 49.7 Hz. Some report tables list 543 MW of
dynamic primary and 261 MW of secondary static; the service file is the
per-service source used here. The "as delivered" case uses the MW actually
delivered within 30 s: 497 MW dynamic, 165 MW enhanced, 230 MW fast static
and 198 MW slow static. "As delivered" is the main case.

Integration uses fixed-step classical RK4 in `gridops.frequency`, with a step
of 0.05 s for validation. A loss event is applied at the first grid point at
or after its timestamp. The initial frequency is set to the measured value at
the first sample ($t = 0$); what-if runs start at 50 Hz.

## Validation design

The two lags were chosen on 1 July only, before looking at 9 August errors:

1. **1 July 2019, 1,000 MW step: calibration only.** Only the total holding
   of 1,087 MW is published for that day. Every 9 August as-held service,
   including the 285 MW secondary static block, is scaled by 1087/1022. This
   split is an assumption and is labelled in all results. The two lags are
   chosen on a coarse grid:
   $\tau_{\mathrm{dyn}} \in \lbrace 1, 2, 4, 6, 8, 10, 12, 15, 20 \rbrace$ s
   and $\tau_{\mathrm{enh}} \in \lbrace 0.5, 1, 2, 3, 4, 6 \rbrace$ s,
   restricted to $\tau_{\mathrm{enh}} < \tau_{\mathrm{dyn}}$. The objective is
   the root-mean-square error over 0 to 85 s at 1-second samples. The dynamic
   grid was extended by 1.0 s because the first calibration optimum was on
   its lower edge at 2.0 s. The enhanced grid was not extended. Held response
   (full delivery) is used for calibration.
2. **9 August 2019, "timeline" account.** Only the report timeline values are
   used: Hornsea and embedded losses, Little Barford steam turbine, the later
   gas turbine trip and LFDD at 48.8 Hz. The operator's inferred items (the
   -100 MW drift, -200 MW protection effect at 49.0 Hz and the change of the
   RoCoF loss from 350 to 430 MW) are left out. Both "as held" and "as
   delivered" response are run. The lags were set on 1 July only, but see the
   revision note below about the static triggers.
3. **9 August 2019, "operator inputs" account: partly circular.** This uses
   the operator's later model inputs. The -100 MW drift is a timed loss, the
   -200 MW protection item is applied when the simulated frequency reaches
   49.0 Hz, and the net +350 MW LFDD item is applied at 48.8 Hz. Some inputs
   were inferred from the same frequency trace, so agreement with the trace is
   not an independent test; the account quantifies how much those inferred
   inputs matter.

For each run the first 85 s after the fault are compared. **First nadir** is
the first local minimum at least 0.05 Hz below the initial value and followed
by a rise of at least 0.02 Hz, searched with a two-second window; **minimum**
is the lowest value in the 85 s window. **Time to 48.8 Hz** is the first
interpolated crossing of the 48.8 Hz threshold. **MAE** is the mean absolute
error over the one-second samples in 0 to 85 s. The two naive benchmarks are
(1) a straight line from the initial slope with no response and no demand
effect, and (2) the algebraic steady-state droop with no inertia or lags,
using the latched static blocks and no LFDD.

## Revision of the static response representation

An earlier version of this project used one lumped static block at 49.7 Hz
with 30 s delivery. That gave a deceptively good timeline MAE of 0.039 Hz at
89% delivery, because two errors cancelled: the lumped block mistimed the
fast static response while the reduced 89% delivery hid the mistake. The
static triggers and delivery times were then corrected from the published
response-services table, after the 9 August trace had been seen. As a result,
9 August is no longer an untouched hold-out for the static blocks; the two
lags are still set on 1 July only. The revision is reported here because it
changes how the 9 August comparison should be read.

## Calibration result

The best grid point on 1 July is

$$
\tau_{\mathrm{dyn}} = 2.0\ \mathrm{s}, \qquad
\tau_{\mathrm{enh}} = 0.5\ \mathrm{s},
$$

with RMSE 0.0150 Hz and MAE 0.0125 Hz on 1 July. The enhanced lag lies on the
lower boundary of its grid, so it is resolved only as "0.5 s or faster"; the
dynamic lag is interior after the grid extension from 2.0 s to 1.0 s. The
full grid is in `results/frequency_calibration.csv`.

On the calibration event the model reaches a minimum of 49.597 Hz at 6.5 s
against the measured 49.620 Hz at 6 s. The steady-state droop benchmark has
MAE 0.046 Hz and the initial-slope benchmark is far below the measurement.

## Results on 9 August 2019

![Measured and simulated frequency for 1 July and 9 August 2019](img/frequency_validation.png)

<!-- table:frequency_runs -->
| Run | Account | Delivery | MAE (Hz) | First nadir (Hz) | Nadir time (s) | Minimum (Hz) | Minimum time (s) | Time to 48.8 Hz (s) | End (Hz) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| july1_model | calibration | as held | 0.0125 | 49.5970 | 6.5 | 49.5970 | 6.50 | no | 49.8087 |
| july1_initial_slope | benchmark | n/a | 5.0655 | 39.4209 | 85.0 | 39.4209 | 85.00 | 9.59 | 39.4209 |
| july1_steady_state_droop | benchmark | n/a | 0.0461 | 49.8087 | 0.0 | 49.8087 | 0.00 | no | 49.8087 |
| aug9_timeline_as_held | timeline | as held | 0.3799 | 49.4452 | 11.2 | 49.4452 | 11.15 | no | 49.4579 |
| aug9_timeline_as_delivered | timeline | as delivered | 0.2122 | 49.3177 | 19.7 | 49.1721 | 85.00 | no | 49.1721 |
| aug9_timeline_delivered_initial_slope | benchmark | n/a | 6.6501 | 35.0087 | 85.0 | 35.0087 | 85.00 | 6.78 | 35.0087 |
| aug9_timeline_delivered_steady_state_droop | benchmark | n/a | 0.2252 | 48.8743 | 85.0 | 48.8743 | 85.00 | no | 48.8743 |
| aug9_operator_inputs_as_held | operator_inputs | as held | 0.2800 | 49.3840 | 14.3 | 49.2235 | 85.00 | no | 49.2235 |
| aug9_operator_inputs_as_delivered | operator_inputs | as delivered | 0.0495 | 49.2295 | 22.4 | 48.7996 | 77.45 | 77.42 | 48.9392 |
| aug9_operator_inputs_delivered_initial_slope | benchmark | n/a | 7.0548 | 34.1992 | 85.0 | 34.1992 | 85.00 | 6.43 | 34.1992 |
| aug9_operator_inputs_delivered_steady_state_droop | benchmark | n/a | 0.1250 | 48.6171 | 85.0 | 48.6171 | 85.00 | 84.32 | 48.6171 |
<!-- table:frequency_runs_end -->

The measured 9 August trace has first nadir 49.126 Hz at 19 s, reaches
48.8 Hz at 75.5 s by interpolation (76 s at the sample grid), and reaches a
minimum of 48.787 Hz at 76 s before LFDD recovers it.

- **Timeline, as delivered (main account):** MAE is 0.212 Hz and the minimum
  is 49.172 Hz. It stays clearly above the measured trace and **never reaches
  48.8 Hz**. With the published reserves and the listed timeline losses the
  model does not explain the depth of the event.
- **Timeline, as held:** with more response held than delivered, the minimum
  is 49.445 Hz and MAE is 0.380 Hz, even further above the measurement.
- **Operator inputs, as delivered:** MAE is 0.0495 Hz, the minimum is
  48.800 Hz and the model reaches 48.8 Hz at 77.4 s, triggering LFDD. It is
  close to the measured trace and reaches the threshold.
- **Operator inputs, as held:** minimum 49.224 Hz and MAE 0.280 Hz; without
  the delivered-response reduction the extra inferred losses are not enough
  to reach 48.8 Hz in the model.

The timeline account totals 1,878 MW of loss before its 931 MW LFDD step.
The operator-inputs account totals 2,258 MW before a net 350 MW LFDD step,
including the -200 MW item applied at 49.0 Hz. The difference is about
380 MW of further losses (`2258 - 1878 = 380`), which the operator inferred
from the frequency trace. With the published reserves the listed losses
alone do not explain the depth of the event; those inferred losses are
needed. The last run is therefore an explanation, not a prediction. The
steady-state droop benchmark stays at 48.874 Hz for the timeline account
because it has no lags; its MAE is 0.225 Hz, worse than the dynamic timeline
run.

## What-if results (model results, not observations)

The inertia sweep starts from the operator-inputs account as delivered and
runs for 180 s, with and without the **second loss** (defined here as all
post-fault loss events after the first two seconds, including the later
Little Barford trips). These are model results, not extra data:

<!-- table:inertia_sweep -->
| Inertia (GVA.s) | Minimum with second loss (Hz) | Minimum without second loss (Hz) | Below 48.8 Hz (with / without) |
| --- | --- | --- | --- |
| 100 | 48.799 | 49.134 | yes / no |
| 125 | 48.799 | 49.163 | yes / no |
| 150 | 48.800 | 49.187 | yes / no |
| 175 | 48.800 | 49.206 | yes / no |
| 200 | 48.799 | 49.223 | yes / no |
| 210 | 48.800 | 49.229 | yes / no |
| 225 | 48.799 | 49.238 | yes / no |
| 250 | 48.800 | 49.252 | yes / no |
| 275 | 48.800 | 49.265 | yes / no |
| 300 | 48.799 | 49.276 | yes / no |
<!-- table:inertia_sweep_end -->

Without the second loss, raising inertia from 100 to 300 GVA.s lifts the
minimum from 49.134 to 49.276 Hz, as expected. With the second loss the
minimum is about 48.799 Hz for every inertia value: the system is limited by
steady-state energy balance, not by how fast it falls, so inertia alone
cannot keep it above 48.8 Hz while the lost generation is held fixed. That
fixed-loss assumption is a limitation: in reality RoCoF protection at
0.125 Hz/s trips less at higher inertia.

A simple RoCoF experiment adds that effect. The 430 MW RoCoF block is
allowed to trip only if the simulated 500 ms average RoCoF after the first
loss exceeds 0.125 Hz/s; otherwise it stays on line. The experiment uses the
same fixed losses otherwise. The threshold between tripping and not tripping
is at 172.2 GVA.s. Below it the minimum is 48.799 Hz with the block tripping;
above it the block stays on line and the minimum rises to 49.231 Hz:

<!-- table:frequency_rocof -->
| Inertia (GVA.s) | 500 ms average RoCoF (Hz/s) | RoCoF block trips | Minimum (Hz) | Below 48.8 Hz |
| --- | --- | --- | --- | --- |
| 100 | 0.2113 | yes | 48.799 | yes |
| 125 | 0.1705 | yes | 48.799 | yes |
| 150 | 0.1430 | yes | 48.800 | yes |
| 175 | 0.1231 | no | 49.231 | no |
| 200 | 0.1080 | no | 49.231 | no |
| 210 | 0.1030 | no | 49.232 | no |
| 250 | 0.0868 | no | 49.232 | no |
| 300 | 0.0726 | no | 49.232 | no |
<!-- table:frequency_rocof_end -->

For the operator-inputs as-delivered run, the smallest extra fast response
that would have kept frequency at or above 48.8 Hz was found by bisection,
adding enhanced-lag response and disabling LFDD in the search so that the
answer is the response needed before any demand disconnection. Over a 180 s
horizon it is **268 MW**; over only the first 85 s it is **32 MW**, because
the last 187 MW trip arrives at the end of the 85 s window. The protection
trigger at 49.0 Hz is included, so the 180 s answer jumps to a point where
the trigger no longer fires. Both horizons are model results, and the
difference shows why the horizon must be stated.

## Numerical verification

With response switched off, the integrator matches the analytic exponential
solution of the 737 MW case to $2.6\times 10^{-10}$ Hz at a step of 0.2 s and
to $9.8\times 10^{-13}$ Hz at 0.05 s. With response, two static blocks and
LFDD active, halving the step from 0.05 to 0.025 s changes the 1-second
sampled trajectory by at most $8.4\times 10^{-6}$ Hz; the larger differences
at coarser steps are dominated by the timing of latched triggers at grid
points. The checks are saved in `results/frequency_results.json`.

## Limitations

- The model is one machine; it has no spatial separation, voltage dynamics,
  governor dead bands, secondary response or recovery of demand.
- Dynamic and enhanced response share the same proportional shape; only
  their lags differ. The static blocks are latched and use the published
  49.6 Hz / 1 s and 49.7 Hz / 30 s settings from the service table.
- The 1 July response split is assumed by scaling the 9 August as-held
  services by 1087/1022. The enhanced lag lies on the lower edge of its grid.
- The static blocks were corrected after the 9 August trace had been seen, so
  9 August is not an untouched hold-out for the static structure; the lags
  are still set on 1 July only.
- The operator-inputs account is partly circular and needs about 380 MW of
  losses inferred from the trace; it explains the event but does not predict
  it. The timeline account never reaches 48.8 Hz.
- LFDD is a single step; the model does not reduce demand damping after
  disconnection or model later LFDD stages.
- The measured data are one-second samples; event times inside a second are
  approximated by the fixed step grid and the first sample of the window.

## Exercises

1. Compute the demand damping $D$ on 1 July 2019 for 28 GW of demand.
2. For 1 July, use the 1087 MW holding split (held response) and compute the
   algebraic steady-state frequency after a 1000 MW loss when static blocks
   are ignored.
3. Check the hand calculation in this page: what is $f(10)$ s with no
   response, $E = 210$ GVA.s, $D = 700$ MW/Hz and $L = 737$ MW?
4. Why does the timeline account as delivered stay above the measured trace
   and never reach 48.8 Hz?
5. Why is the 180 s extra-response answer larger than the 85 s answer?
6. What is the inertia threshold above which the 430 MW RoCoF block stays on
   line in the simple experiment?

<details>
<summary>Short answers</summary>

1. $D = 700\times 28/29 = 675.9$ MW/Hz.
2. Response slope is $1087/0.5 = 2174$ MW/Hz; total slope is
   $2174 + 675.9 = 2849.9$ MW/Hz; $\Delta f = -1000/2849.9 = -0.351$ Hz, so
   $f = 49.649$ Hz.
3. $e^{-10/12} = 0.435$, so $f(10) = 50 - 1.053\times(1 - 0.435) = 49.405$ Hz.
4. The timeline loss account has less loss than the operator account and the
   delivered response only partly compensates; the simulated minimum is
   49.172 Hz, above 48.8 Hz, and MAE is 0.212 Hz.
5. 32 MW over 85 s versus 268 MW over 180 s. The last 187 MW trip occurs at
   85 s, so a 180 s horizon includes its effect while the 85 s window barely
   sees it.
6. 172.2 GVA.s. At 0.125 Hz/s the 500 ms average crosses the threshold there
   in the simple model.

</details>
