---
name: scheduling-fundamentals
description: "Builds sound critical path method (CPM) schedules in any tool - schedule levels (1 summary to 5 detailed), WBS and activity breakdown, activity naming and duration rules, logic (FS, SS, FF, SF), leads and lags, constraints, calendars and weather, resource-levelled paths, critical path and total and free float, milestones, baselines and the basis of schedule document - with a script that recalculates the network and runs the critical path test on an XER or MSPDI XML file. Use when the user starts or reviews a project schedule, explains CPM concepts, writes a scheduling specification, or asks, independent of any tool, why a critical path or float looks wrong. Not for tool-specific steps (primavera-p6, ms-project), metric checks of an existing schedule (schedule-quality-check), probabilistic dates (schedule-risk-analysis) or linking a schedule to a model (4d-scheduling)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Scheduling fundamentals

## 1. Schedule levels

| Level | Audience | Content |
|---|---|---|
| 1 | Client, board | Key milestones and phases on one page |
| 2 | Management | Major work by area or discipline |
| 3 | Project controls, contractor | Full CPM network for the whole project; the contract schedule |
| 4 | Site managers | Detailed work for an area or period (look-ahead) |
| 5 | Crews | Daily or hourly tasks |

Levels 1-5 are a convention (AACE RP 37R-06, Schedule Levels of Detail, describes one
version); the scheduling specification defines what each level must contain. Roll lower
levels up into higher ones through the WBS and codes, never by keeping two schedules.

## 2. WBS and activities

* WBS by deliverable and location (building → zone → level → system), consistent with
  the cost breakdown so progress and cost can be compared (`cost-estimation`).
* Activity = verb + object + location: "Pour slab L03 zone B". Unique, readable without
  the WBS path.
* Durations in working days from quantity ÷ productivity, with the basis recorded. The
  skill does not size durations: productivity comes from the trade, records or
  `cost-estimation`.
* Detailed activities usually ≤ 44 working days or two update periods. Reason: an
  activity that spans more than two updates can only be progressed by an estimated
  % complete, so its remaining duration becomes a guess.
* Milestones have zero duration: contract dates, key handovers, access dates.

## 3. Logic

* FS by default. **SS + lag needs a matching FF + lag** on the same pair, or the successor
  can finish before the predecessor. SF is almost always a modelling error.
* Every activity has a predecessor and a successor, except the start and finish milestones.
* A lag is only for real waiting (curing, approval periods), with the reason noted; a lag
  that stands for work ("10 days for formwork") or a lead (negative lag) means a missing
  activity. Split the activity and model the work.
* Record which calendar lags run on (the tool's lag-calendar setting changes every lag).

## 4. Constraints, calendars and weather

* Drive dates by logic. Use soft constraints (start on or after) for external dates such
  as access or delivery; avoid hard constraints (must start or finish on, finish on or
  before) because they override logic and create false float. If the specification
  demands one, list it as an accepted exception in the basis of schedule.
* Show contract dates without fixing them: an MS Project *Deadline*; in P6 the project
  *Must Finish By* date for completion, and for interim dates (P6 has no activity
  deadline field) a contract-date user field or baseline milestone to report against.
* Calendars: working days, hours per day, holidays; a separate calendar for 24/7 work,
  curing or approval periods. Mixed calendars change float: check float on links that
  cross calendars.
* **Weather:** model it either as non-working days in the calendar or as a contingency
  activity before completion, never both; state which in the basis of schedule.

## 5. Critical path and float

* Total float: slip allowed before the finish (or a constrained date) moves; free float:
  slip allowed before any successor moves. Float is only as good as the logic.
* With constraints or several calendars, define critical as "longest path", not
  "total float ≤ 0", in tools that offer both. Deleting a constraint to make negative
  float disappear hides a date that is still owed: show the negative float and a
  recovery plan.
* **Resource levelling** delays activities for resource reasons the logic does not show;
  after levelling the total-float path is no longer the real driver. Report the levelled
  path separately, or replace the resource dependency by logic the reader can see.
* **Merge bias:** where several paths join, the merge point waits for the latest of them,
  so the deterministic CPM date is optimistic. For a date someone must commit to, run
  `schedule-risk-analysis`.

### Recalculate and test the network

```
uv run scripts/cpm_calc.py update07.xer                       # driving path, zero-float, open ends, dangling
uv run scripts/cpm_calc.py update07.xer --delay A1040=10      # critical path test
uv run scripts/cpm_calc.py project.xml --finish 120 --format json
```

`scripts/cpm_calc.py` redoes the forward and backward pass in working days and reports the
driving path to the finish (the latest open-end activity unless `--finish` names a
milestone; a dangling SS/FF-only activity does not drive that finish). The **critical path test** delays an activity by N days and
checks that the finish moves by N less its float; a critical activity that does not move
the finish has broken logic (dangling SS/FF, open end). Exit code 1 when a test fails.
Run it before issue and after any big logic change; confirm the result in the native tool.

### When the critical path looks wrong

| Symptom | Likely cause | Check |
|---|---|---|
| Path stops mid-project or jumps | Open ends, or an activity with only SS in or only FF out (dangling) | `cpm_calc.py` open ends/dangling; `schedule-quality-check` dangling |
| Path driven by a date, not work | Hard constraint, or finish-on-or-before used for a contract date | Constraint list; replace with a deadline |
| Float jumps between neighbours | Mixed calendars (activity or lag on a 7-day vs 5-day calendar) | Calendar per activity and lag calendar setting |
| Level of effort or summary on the path | LOE or hammock linked into the network | LOE must not drive; remove logic to it |
| Path differs from what site expects | Resource levelling, or progress override on out-of-sequence work | Levelling off; retained logic; `cpm_calc.py` driving path |
| Very high float | Missing successors | High-float metric; add the real successor |
| Negative float | Plan cannot meet a constrained date | Recovery plan |

## 6. Baseline and basis

* Baseline the approved schedule, keep it unchanged, and compare every update against it
  (`schedule-updating`). Check the network with `schedule-quality-check` before issue.
* Write a basis of schedule from [assets/basis-of-schedule.md](assets/basis-of-schedule.md):
  scope, data date, options, calendars and weather, productivity, lags and constraints,
  open-end and out-of-sequence policy, risks, critical path narrative, quality-check
  results and a revision log.

## Limits

* CPM assumes fixed durations and, unless levelled, unlimited resources; one CPM date has
  a low chance of being met (use `schedule-risk-analysis` for a confidence level).
* A schedule can pass every DCMA metric and still be unbuildable: check sequence and
  durations with the people who will do the work.
* `cpm_calc.py` approximates the scheduler: working days with no holidays, constraints
  ignored, no resource levelling, in-progress work restarts at the data date (progress
  override) and lags use the predecessor's hours per day. When it disagrees with P6 or MS
  Project, find out why; do not overrule the tool.

## Pitfalls

* Two unrelated schedules for the same work (a site look-ahead in a spreadsheet beside
  the contract schedule): they diverge within weeks; roll Level 4 up from Level 3.
* Finish-on-or-before (finish no later than) for contract dates counts as a hard
  constraint in DCMA checks and in `schedule-quality-check`.
* Linking every open end to the finish milestone to pass a metric: it invents float.
