---
name: schedule-updating
description: "Runs the schedule update cycle - setting the data date, collecting progress (actual start and finish, remaining duration, percent complete by a defined method), suspended work, out-of-sequence progress with retained logic or progress override, re-forecasting, comparing an update with the previous one and the baseline (finish, float erosion, critical path changes), a float-trend script across many updates, three to six week look-ahead schedules, progress S-curves with early and late planned curves and earned schedule SPI(t), the monthly schedule narrative template, revision control and when to re-baseline. Use when the user updates a schedule with progress, compares two updates (for example UPD06 and UPD07), prepares a look-ahead, an S-curve or a monthly report, or asks whether to re-baseline. Not for model-based progress (progress-tracking), 4D (4d-scheduling), comparing a converted schedule with its source (scheduling-tools) or claims (delay-analysis)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Schedule updating

Tool steps: `primavera-p6`, `ms-project`. Concepts (data date, float, baselines):
`scheduling-fundamentals`.

## Update cycle

1. **Copy** the last accepted update; name it with the data date (`PRJ_UPD07_2026-11-30`).
2. **Data date:** the cut-off for progress (often month end or a weekly day). All
   actuals are before it, all remaining work after it.
3. **Collect progress** per started or finished activity from site records:

| Field | Rule |
|---|---|
| Actual start / finish | Real dates from diaries, inspections, delivery notes; never planned dates copied |
| Remaining duration | Estimated by the person responsible for the work, in working days from the data date. Do not type % complete on duration-type activities: the tool recalculates remaining duration from the original estimate |
| % complete | One method agreed per activity type: physical (measured quantity), duration, or units/steps (e.g. form 30 %, rebar 30 %, pour 40 %). Record it in the plan |
| Suspended work | Suspend/Resume (P6) or split the task (MS Project); do not stretch remaining duration |
| Not started | Leave dates to logic; no actuals |

   Never status real work with the tools' auto-statusing (*Update Progress* in P6,
   *Update Project as scheduled* or *Mark on Track* in MS Project): they write planned
   dates as actuals and hide slippage.
4. **Out-of-sequence progress** (a successor started before its predecessor finished):
   *Retained logic* keeps the remaining work of the successor waiting for the
   predecessor; *progress override* ignores the link. Use retained logic by default,
   then fix the logic where the real sequence changed, with a change-log entry. Keep the
   same setting in every update: switching moves the critical path with no real change.
5. **Schedule** (F9 in P6 / recalculate) and **re-forecast**: review remaining
   durations, add new work, change logic only with a note in the change log.
6. **Check** with `schedule-quality-check` (pass the baseline file for BEI and missed
   tasks on an XER): invalid dates, open ends, dangling and out-of-sequence activities.
7. **Compare and report** (below), then issue the update and archive it unchanged.

## Compare

* **With the previous update:** use `schedule_compare.py` from the `scheduling-tools`
  skill (run it in that skill's folder) on `UPD06.xer UPD07.xer --mode update`
  (owner: `scheduling-tools`). Update mode reports date and float movement and sets exit
  code 1 only for scope and logic changes, which must appear in the change log.
* **Across all updates:** the float trend, with this skill's script:

  ```
  uv run scripts/update_trend.py UPD01.xer UPD02.xer UPD03.xer UPD04.xer
  uv run scripts/update_trend.py UPD*.xer --milestone M900 --baseline BL.xer --format csv > trend.csv
  ```

  `scripts/update_trend.py` gives one row per update: forecast finish, slip since the last
  and the first update, lowest float of open work, critical and near-critical counts,
  activities and links added or removed, critical-path churn and (with `--baseline`) BEI.
  **A steady fall in lowest float, or a rising near-critical count, is the earliest
  warning of a finish slip**, often months before the finish moves. Run it every update.
* **Against the baseline:** P6 *BL Project Finish* and *Variance - BL Project Finish
  Date* columns, baseline bars on (`primavera-p6`); MS Project Tracking Gantt and the
  Variance table (`ms-project`). Never against P6 Planned dates.

## Look-ahead (3-6 weeks)

Filter activities starting or running in the next 3-6 weeks; break them down for site
(area, crew, inputs: drawings, materials, permits, inspections). List constraints that
must be removed before each start. The look-ahead must agree with the master schedule;
a spreadsheet works (`spreadsheet-builder`).

## Progress S-curve

* Planned curves from the baseline: **early-start and late-start** cumulative curves
  (the "banana"). Earned progress below the late curve is a schedule problem whatever the
  cost indices say.
* Earned curve from progress at each data date, forecast curve from the update. Same
  weights (cost, labour hours or weighted %) for planned and earned.
* Keep one row per data date with cumulative values; copy
  [assets/s-curve.csv](assets/s-curve.csv) and chart it with `spreadsheet-builder`.
* Cost-based SPI (EV ÷ PV) drifts back to 1.0 at the end of any late project, because PV
  stops growing at the planned finish. For time use earned schedule: ES = the time at
  which the planned curve reached today's earned value; SPI(t) = ES ÷ actual time and
  SV(t) = ES − actual time, in periods. Both need the same weights as the S-curve.

## Monthly narrative

Start from [assets/monthly-narrative.md](assets/monthly-narrative.md): milestone table
(contract, baseline, last update, this update, float), critical path, float trend from
`update_trend.py`, largest float changes, progress and S-curve, delays and causes (records
feed `delay-analysis`), change log, risks and look-ahead. Tables, not only prose: the
reader compares numbers between months. Write it with `document-writer`.

## Revision control and re-baselining

* Keep every issued update unchanged: the update history is the evidence for any later
  delay analysis.
* Re-baseline only with written approval (client or contract administrator), for
  example after a granted extension of time or a major scope change. The new baseline
  passes `schedule-quality-check` before acceptance; keep the old baseline under its own
  name and record the reason. Re-baselining to absorb delay erases the variance the
  client and any claim rely on.

## Limits

* An update is only as reliable as the remaining durations from site; no tool detects
  optimistic ones. Flag activities in progress for more than two periods whose remaining
  duration has not fallen, and ask why.
* `update_trend.py` reads stored dates and float; it does not reschedule. Activities are
  matched by Activity ID (MSPDI: Unique ID), so renumbered work shows as added and removed.
  Without P6 driving-path flags, "critical" means the open activities with the lowest
  float.
* Float trends need the same scheduling options in every update; a changed option moves
  float with no change on site.
* If `--milestone` is missing from an update, its forecast finish and slip columns are
  empty and a warning names the file; total slip is not rebased to a later update (so it
  stays empty until a first update with the milestone exists).
