---
name: primavera-p6
description: "Works in Oracle Primavera P6 (Professional and EPPM) for construction schedules - EPS, OBS and WBS, activity types (task dependent, resource dependent, level of effort, WBS summary, milestones), calendars, relationships and the lag calendar, constraints, activity codes and user-defined fields, schedule options (retained logic vs progress override, longest path, multiple float paths, total float calculation), the schedule log, planned vs baseline dates, baselines, updating with the data date, layouts and global change, and XER or P6 XML exchange - with a script that summarises a received XER (version, options, calendars, codes, global data). Use when the user builds, updates, reviews or exports a schedule in P6, receives an XER, or asks about a P6 setting. Not for CPM concepts in general (scheduling-fundamentals), Microsoft Project (ms-project) or metric checks (schedule-quality-check)."
license: MIT
compatibility: "Needs Oracle Primavera P6 Professional or EPPM for in-tool steps; scripts need uv and Python 3.10+."
---

# Primavera P6

Last verified: 2026-12. Oracle's Version 26 documentation (P6 Professional Version 26;
P6 EPPM 26.1 released January 2026) is the newest found; versions are numbered year.month
(Oracle, last verified: 2026-12-17). Menu names differ between P6 Professional, EPPM and
Primavera Cloud. CPM rules are in `scheduling-fundamentals`.

## 1. Structure and activity types

* EPS (company tree) → project → WBS (deliverable and location). OBS controls access.
* Activity codes for area, level, trade, phase, responsibility: group and filter without
  changing the WBS. UDFs for extra fields (model key for 4D, cost code).
* **Task dependent** by default. **Resource dependent** only when resource calendars must
  drive duration. **Level of effort** spans its links and cannot be progressed on its own;
  never let it drive. **WBS summary** rolls up a node; no logic on it.
* % complete type per activity: **Physical** with **Steps** for work measured in stages
  (form, rebar, pour), **Duration** for time-based work, **Units** for resource-loaded
  work. Agree it per activity type before the first update.

## 2. Schedule options (F9 → Options)

| Option | Recommended | Why |
|---|---|---|
| Out-of-sequence progress | Retained logic, unless the contract says otherwise | Progress override hides logic problems |
| Define critical activities as | Longest path | Total float ≤ 0 misleads with constraints and calendars |
| Compute total float as | Smallest of start and finish float | Shows the worst case (they differ with SS/FF lags and in-progress work) |
| Calendar for scheduling relationship lag | As the specification says: Predecessor, Successor, 24-hour or Project default calendar | Lags change with the calendar; P6 applies one choice to every lag |
| Calculate start-to-start lag from | Early start (the usual setting) | Actual start makes SS successors jump once the predecessor has started |
| Make open-ended activities critical | Off; report open ends instead | Hides the real path behind artificial criticality |
| Use expected finish dates | Off unless the update method agreed it | Overrides remaining duration silently |
| Level resources during scheduling | Off for submissions | Levelling moves dates for reasons the logic does not show |
| Calculate multiple float paths | On for analysis, ending on the completion milestone, 10 paths or fewer | Shows the driving path and the next paths to it |

Lag calendar choices per Oracle's P6 help; last verified: 2026-12-17. Record the options in
the basis of schedule: the receiver gets different dates with other options.

* **Schedule log:** tick *Log to file* in the F9 dialog and read the log after every run.
  It lists open ends, constraints, out-of-sequence progress and activities started before
  their predecessors: the fastest check before any metric.
* **Multiple float paths:** filter *Float Path* = 1 for the driving path to the chosen
  milestone; group by *Float Path* and sort by *Float Path Order* to read the sequence.
  By free float the most critical path equals the longest path (Oracle help, last
  verified: 2026-12-17).

## 3. Baselines and updates

* **Planned dates are not a baseline.** For a not-started activity P6 resets Planned
  Start and Finish to the early dates at every reschedule; they freeze only when the
  activity starts (Oracle P6 docs, last verified: 2026-12-17). Measure variance against
  an assigned baseline (*BL Project Finish*, *Variance - BL Project Finish Date*), never
  against Planned Finish.
* Maintain baselines: Project → Maintain Baselines; assign the project baseline for bars
  and variance columns. Keep each update as a copy or baseline named by data date.
* Update: actual dates, remaining duration, % complete per the defined type; move the data
  date; F9; read the schedule log; review path and float (`schedule-updating`).
* *Update Progress* statuses activities as if they went to plan. Use it only to seed
  dates on a copy, then overwrite with real actuals; never to status real work.
* Suspend/Resume for work that stopped, instead of stretching remaining duration.

## 4. Layouts, filters and global change

* Save layouts for: driving path (Float Path = 1 or longest path), near-critical
  (float ≤ 10 days), look-ahead (next 3-6 weeks), and the client report.
* Global change for bulk edits (codes, calendars, UDFs); test on a copy and check the
  count of changed activities.
* PDF with legend, data date and project name on every page.

## 5. Exchange

| Format | Notes |
|---|---|
| XER | Native text export; most common between parties. No baselines inside; a newer XER does not import into an older P6, so export at the receiver's version |
| P6 XML | Can carry baselines; better for EPPM, Primavera Cloud and integrations |
| MSPDI XML | For Microsoft Project; check mapping (`scheduling-tools`) |
| Excel | Bulk edits; re-import carefully with Activity IDs |

**Received an XER?** Run the summary first:

```
uv run scripts/xer_summary.py received.xer
uv run scripts/xer_summary.py received.xer --project DEMO --format json
```

`scripts/xer_summary.py` lists the P6 version, data date, schedule options, calendars
(hours per day, exception days, global or project), activity code types and their scope,
UDFs, activity counts by type and status, and links to other projects, with warnings for
global data that would land in your database. Then import into a scratch database or
check the import options before touching the live one.

**XER handover checklist:** options recorded; project calendars only (no global calendar
or code edits); baseline sent as its own project or in P6 XML; F9 run and schedule log
clean; `schedule_check.py` (in `schedule-quality-check`) run; counts of activities and
relationships stated in the cover note.

Reading XER in code: `xerparser` (Python, XER only) or MPXJ (Java, .NET, Python; also P6
XML and MPP). Libraries, examples and the XER table layout:
[references/resources.md](references/resources.md).

## Limits

* P6 has no activity-level deadline field; interim contract dates need a milestone,
  UDF or baseline comparison (`scheduling-fundamentals`).
* An XER does not carry baselines; global data in it (calendars, codes, resources) can
  overwrite the receiver's dictionary on import if the import options allow.
* P6 Professional standalone (SQLite) is single-user.
* `xer_summary.py` reads the file only: option labels follow Oracle's XER data map and
  unknown option fields are shown with raw names; calendar exception counts are
  approximate; it does not validate logic (`schedule-quality-check`).

## Pitfalls

* XER durations and float are in hours: divide by each activity's calendar hours per day,
  not a fixed 8.
* XER exports are often Windows-1252; reading them as UTF-8 garbles accented names.
* Opening several projects together with different lag-calendar settings can change the
  options of the others to the default project's; schedule each project alone.
* Logic on WBS summary or level of effort activities: they must not drive dates.
