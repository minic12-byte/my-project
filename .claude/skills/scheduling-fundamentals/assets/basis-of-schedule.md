# Basis of schedule - [Project name]

| Item | Value |
|---|---|
| Schedule file and version | [file name, revision] |
| Data date | [date and time] |
| Schedule level | [1-5] and purpose (baseline, update, recovery) |
| Prepared by / approved by | [names, dates] |
| Tool and scheduling options | [P6 / MS Project version; retained logic or progress override; critical = longest path or TF ≤ x; total float as start/finish/smallest] |
| Lag calendar | [predecessor / successor / 24-hour / project default] |
| Open-end policy | [only the start and finish milestones are open; exceptions listed in section 4] |
| Out-of-sequence policy | [retained logic by default; how corrected logic is recorded] |

## 1. Scope and WBS

[Scope covered, exclusions, WBS structure (deliverable → zone → level → system), link to cost breakdown.]

## 2. Calendars and weather

| Calendar | Days / hours per day | Holidays | Used for |
|---|---|---|---|
| [5d x 8h] | | | |

Weather is modelled as: [non-working days in calendar X / contingency activity Y], not both.

## 3. Durations and productivity

| Work type | Quantity source | Productivity (unit/day/crew) | Crews | Source of the rate |
|---|---|---|---|---|
| | | | | |

## 4. Logic, lags and constraints

* Key sequence and its reasons (access, structure, permits, procurement).
* Every lag: activity pair, value, calendar, reason.
* Every constraint and deadline: activity, type, date, contract clause. Contract dates use
  deadlines, not hard constraints; any accepted hard constraint is listed here.
* Resource levelling: [not used / used for X, levelled path reported in section 7].

## 5. Milestones and interfaces

| Milestone | Date | Source (contract clause, client, third party) |
|---|---|---|
| | | |

## 6. Assumptions, risks and exclusions

| # | Assumption or risk | Impact on time | Owner |
|---|---|---|---|
| | | | |

Schedule risk analysis: [not run / P50 and P80 dates, see report].

## 7. Critical path narrative

[Activities on the critical path, why they drive, near-critical paths (float < 10 days).
Critical path test: activity delayed, days, finish movement.]

## 8. Quality check (fill from `schedule-quality-check`)

| Metric | Threshold | Result | Comment |
|---|---|---|---|
| Missing logic | ≤ 5 % | | |
| Leads | 0 | | |
| Lags | ≤ 5 % | | |
| FS relationships | ≥ 90 % | | |
| Hard constraints | ≤ 5 % | | |
| High float (> 44 d) | ≤ 5 % | | |
| Negative float | 0 | | |
| High duration (> 44 d) | ≤ 5 % | | |
| Invalid dates | 0 | | |
| Missed tasks (updates) | ≤ 5 % | | |
| BEI (updates) | ≥ 0.95 | | |
| CPLI | ≥ 0.95 | | |
| Dangling | ≤ 5 % | | |
| Critical path test | Pass | | |

## 9. Revision log

| Revision | Date | Change | Reason | Approved by |
|---|---|---|---|---|
| | | | | |
