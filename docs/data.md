# Data: sources, processing and limits

This page records what enters the models and what is derived. It assumes
basic Python and spreadsheet arithmetic. No file in `data/raw/` is modified;
every derived number and figure is produced by the example scripts and saved
in `results/` or `docs/img/`.

## Sources and licences

- **GB system frequency.** `gb_frequency_2019-07-01.csv` and
  `gb_frequency_2019-08-09.csv` are one-second National Energy System
  Operator (NESO) Data Portal frequency records cut to ten-minute windows,
  each with 601 samples. NESO Open Data Licence. Required statement:
  Supported by National Energy SO Open Data.
  https://www.neso.energy/data-portal/system-frequency-data
  Timestamps are local British Summer Time (UTC+1) and are kept as
  published; relative event times use the documented origin in
  `01_frequency.md`.
- **9 August 2019 events and conditions.** `gb_2019-08-09_events.csv`,
  `gb_2019_system_conditions.csv` and `gb_2019_response_services.csv` were
  transcribed by hand from National Grid Electricity System Operator,
  *Technical Report on the events of 9 August 2019* (6 September 2019) and
  its appendices (published by Ofgem). The report is not redistributed here.
  Both the report timeline and the operator's later model inputs are included
  because the model compares them. The response-services file gives held
  primary and secondary values and 30 s delivered MW for each service,
  including the 49.6 Hz / 1 s and 49.7 Hz / 30 s static blocks.
- **IEEE RTS-79 network.** `pglib_opf_case24_ieee_rts.m` is from IEEE PES
  Power Grid Library v23.07, CC BY 4.0, (c) 1979 IEEE. It has 24 buses, 33
  generators and 38 branches. The three branch ratings are `rateA`
  continuous, `rateB` long-time emergency and `rateC` short-time emergency.
- **IEEE RTS-79 adequacy data.** `rts_units.csv`, `rts_weekly.csv`,
  `rts_daily.csv` and `rts_hourly.csv` are the IEEE Reliability Test System
  1979 tables (IEEE Transactions on Power Apparatus and Systems, PAS-98(6),
  2047-2054). The fleet has 32 units and 3,405 MW of installed capacity.
  The standard annual peak load is 2,850 MW and the load curve has 8,736
  hours (52 weeks of 7 days and 24 hours).
- **Branch outage data.** `rts_branch_outages.csv` gives branch outage
  rates, durations and labels from area A of IEEE RTS-96 Table 12
  (University of Washington Power Systems Test Case Archive). Its 38 rows
  share the branch order of the MATPOWER case. It labels the N-1/N-2 cascade
  results and supplies the permanent outage rates, mean repair durations and
  labels for the discrete-event operating simulation.

## The two 9 August accounts

The event file deliberately contains two columns that answer different
questions:

- The **timeline** account uses the report timeline values. It gives a total
  of 1,878 MW of generation and import loss before low frequency demand
  disconnection, with 931 MW of demand disconnected at 48.8 Hz. Inferred
  items are absent. In our model the timeline LFDD step is triggered at
  48.8 Hz as a 931 MW step.
- The **operator inputs** account uses the operator's later model inputs.
  Some of these were inferred from the same frequency trace: RoCoF loss
  changes from 350 to 430 MW, a -100 MW drift appears over 30 s, a -200 MW
  effect is applied when frequency reaches 49.0 Hz, and the net LFDD step is
  +350 MW at 48.8 Hz. It totals 2,258 MW of loss before LFDD. It is shown
  for transparency and is partly circular; it is not an independent
  validation of the frequency model.

The 1 July 2019 event supplies the calibration data for the two response
lags. Only the total holding of 1,087 MW is published for that day; every
9 August as-held service, including the 285 MW static block, is scaled by
1087/1022 and labelled as an assumption throughout. On 9 August the response
services are modelled as separate static blocks: 231 MW at 49.6 Hz within
1 s and 285 MW at 49.7 Hz within 30 s as held, or 230 MW and 198 MW as
delivered within 30 s.

The operating simulation takes unit MTTF and MTTR from `rts_units.csv`, hourly
load from the load curve, and branch permanent outage rates and durations from
`rts_branch_outages.csv`. Unit outage timelines use per-unit random streams;
branch failures use per-branch streams; the same seed therefore gives common
random numbers to the operator policies.

## Processing rules

- Frequency files are read without smoothing; the validation comparison uses
  the one-second samples from time zero to 85 s after the fault.
- Event timestamps are converted to seconds after midnight and then to
  seconds relative to the time origin of each event. An event takes effect
  at the first fixed integration step at or after its timestamp.
- RTS forced outage rates are computed as
  $\mathrm{MTTR}/(\mathrm{MTTF}+\mathrm{MTTR})$ from `rts_units.csv`. For
  example, the 12 MW unit group has $60/(2940+60)=0.02$ and the 400 MW group
  has $150/(1100+150)=0.12$.
- The 8,736-hour load curve multiplies the 2,850 MW peak by the weekly,
  daily and hourly percentages. Weeks 1 to 8 and 44 to 52 are winter, weeks
  18 to 30 summer and the rest spring/fall; Monday first, weekend on Saturday
  and Sunday.
- MATPOWER rows are parsed without evaluating code. Generation cost uses the
  linear `c1` coefficient in `gencost`; the quadratic `c2` term is retained
  in the parsed data but ignored by the linear LP.
- No missing or anomalous raw row is silently filled or changed. Derived
  differences, assumptions and choices are written to JSON/CSV metadata.

## Checks on the data

The reproduction checks in `tests/` and `tools/check_readme.py` include:

- 601 samples in each frequency file, with the 9 August minimum at 48.787 Hz
  and the 1 July minimum at 49.62 Hz;
- 32 RTS units and 3,405 MW total capacity;
- exact LOLE 9.3942 h/yr and EENS 1,176.3 MWh/yr, matching the published
  9.394 h/yr and 1,176 MWh/yr;
- 24 buses, 33 generators and 38 branches with total load 2,850 MW in the
  MATPOWER case;
- exact agreement of the 3-bus DC test with the hand solution and a
  conservation residual below $10^{-6}$ MW in every island of every N-1 and
  N-2 cascade;
- LODF agreement with full DC recomputation on every non-islanding outage,
  and a discrete-event adequacy check whose 300-year bootstrap interval
  contains the exact 1,176.3 MWh/yr.

The 9 August event discussion is factual and neutral; the model is a
simplified engineering description and is not an attribution of
responsibility.

## Data limitations

- Two events are a small validation set, and one of them is used for
  calibration and one for comparison. Their system conditions differ. The
  static blocks were corrected after the 9 August trace had been seen, so
  9 August is not an untouched hold-out for the static structure; the lags
  are still set on 1 July only.
- The 9 August frequency trace is measured at one-second resolution; the
  fault time and protection events happen within seconds and are partly
  inferred in the source report.
- The operator-inputs account contains values inferred from the frequency
  trace, so fitting it is not independent validation.
- RTS-79 is a small 1979 test system with deterministic load shapes and
  two-state units, used here as a transparent benchmark.
- The branch outage rate file supplies permanent outage rates and mean
  durations for the operating simulation; the cascade study still enumerates
  all N-1 and N-2 branch outages without probabilities.
- The discrete-event operating model uses exponential repair durations, a
  fixed 1 h line-crew travel time, fixed 1 h re-energisation after an
  overload trip without a crew and 5-minute redispatch steps after corrective
  action. Its unit commitment, crew geography, soft N-1 slack penalty and
  value-of-lost-load assumptions are listed on `04_operating_the_grid.md`.
