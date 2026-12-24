# Data sources

This folder contains the untouched input files used by the package. No file in
`data/raw/` is modified by the code; all derived values and figures are written
to `results/` and `docs/img/`.

## GB system frequency and the 9 August 2019 event

- `gb_frequency_2019-07-01.csv`, `gb_frequency_2019-08-09.csv`: one-second
  Great Britain system frequency, National Energy System Operator (NESO) Data
  Portal, "System Frequency Data", July and August 2019 files cut to
  ten-minute windows. NESO Open Data Licence. Required statement: Supported
  by National Energy SO Open Data.
  https://www.neso.energy/data-portal/system-frequency-data
  Timestamps are local time (British Summer Time, UTC+1) and are kept as
  published.
- `gb_2019-08-09_events.csv`, `gb_2019_system_conditions.csv`: facts
  transcribed by hand from National Grid Electricity System Operator,
  *Technical Report on the events of 9 August 2019* (6 September 2019) and
  its appendices, published by Ofgem. The report itself is not redistributed
  here. Both the report timeline values and the operator's later model inputs
  are present because the model documents the difference between them; some
  operator model inputs were inferred from the same frequency trace.
  https://www.ofgem.gov.uk/publications/ofgem-has-published-national-grid-electricity-system-operators-technical-report
- `gb_2019_response_services.csv`: per-service response holding and measured
  30 s delivery from the report's appendices Q17, with the main report Table 3
  cross-references noted in the source column. It separates the 49.6 Hz / 1 s
  fast static blocks from the 49.7 Hz / 30 s secondary static block.

## IEEE Reliability Test System 1979

- `pglib_opf_case24_ieee_rts.m`: IEEE PES Power Grid Library v23.07,
  CC BY 4.0, (c) 1979 IEEE. 24 buses, 33 generators, 38 branches. The three
  branch columns `rateA`, `rateB` and `rateC` are used as continuous,
  long-time emergency and short-time emergency ratings.
- `rts_units.csv`, `rts_weekly.csv`, `rts_daily.csv`, `rts_hourly.csv`:
  IEEE Reliability Test System 1979 (IEEE Transactions on Power Apparatus and
  Systems, PAS-98(6), 2047-2054). Unit forced outage rates are derived as
  MTTR / (MTTF + MTTR) from the mean times to failure and repair in
  `rts_units.csv`. The load curve uses the standard 2,850 MW annual peak.
- `rts_branch_outages.csv`: branch outage rates, durations and labels,
  area A of IEEE RTS-96 Table 12, University of Washington Power Systems Test
  Case Archive. Row order matches the 38 branches in the MATPOWER case. The
  rates and mean repair durations are used as inputs to the discrete-event
  operating simulation; the branch IDs label all outage and cascade results.

## Licence

The data files keep their original terms listed above. The code is MIT
licensed (`LICENSE`).
