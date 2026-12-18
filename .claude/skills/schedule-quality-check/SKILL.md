---
name: schedule-quality-check
description: "Checks the quality of a CPM schedule before submission or after each update, using DCMA 14-point style metrics - missing logic, leads, lags, relationship types, hard constraints, high float, negative float, high duration, invalid dates, missed tasks, baseline execution index (BEI) against a baseline file, critical path length index (CPLI), dangling and out-of-sequence activities - with a script that reads Primavera P6 XER and Microsoft Project XML and writes a table, JSON, CSV or issues JSON. Resources and the critical path test stay manual. Use when the user reviews a contractor's schedule, prepares a schedule for submission, or wants a pass or fail report on schedule health. Not for building the schedule (scheduling-fundamentals), the monthly update process (schedule-updating) or comparing two schedules (scheduling-tools)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Schedule quality check

## 1. Run the script

```
uv run scripts/schedule_check.py project.xer
uv run scripts/schedule_check.py update07.xer --baseline baseline.xer   # BEI and missed tasks
uv run scripts/schedule_check.py multi.xer --project DEMO               # XER with several projects
uv run scripts/schedule_check.py project.xml --format json > schedule-check.json
uv run scripts/schedule_check.py project.xer --format csv --all-examples > findings.csv
uv run scripts/schedule_check.py project.xer --format issues > issues.json   # bim-skills/issues@1
uv run scripts/schedule_check.py project.xer --contract-finish 2027-12-31    # adds CPLI
```

Reads P6 XER and Microsoft Project XML (MSPDI; save as XML from Project). Exit code 0 means
all metrics pass, 1 some fail, 2 a read error (or several XER projects and no `--project`).
Counting rules, units and exclusions are in `uv run scripts/schedule_check.py --help`. Use
`--format csv --all-examples` when the reviewer needs every flagged activity (the table
shows 5 per metric), and `--format issues` to feed `bcf-workflow` or an issue tracker (each
finding has a stable `data.key`).

**BEI and missed tasks on an XER need `--baseline`.** An XER does not carry the baseline,
and P6 resets the Planned Finish of every not-started activity to its early finish at each
reschedule (Oracle P6 docs, last verified: 2026-12-17), so Planned Finish never falls due and
BEI would look perfect. Without `--baseline` the script skips both metrics for an XER and
says so. Export the accepted baseline as its own XER (or P6 XML) and pass it. MSPDI uses the
Baseline 0 finish in the file.

## 2. Metrics

| Metric | Script | Common threshold | What a failure means |
|---|---|---|---|
| Missing logic | ✅ | ≤ 5 % | Open ends; float and critical path unreliable |
| Leads | ✅ | 0 | Negative lags hide overlap; split activities instead |
| Lags | ✅ | ≤ 5 % | Hidden work or waiting; justify each |
| Relationship types | ✅ | FS ≥ 90 % | Too many SS/FF; check pairs and SF |
| Hard constraints | ✅ | ≤ 5 % | Dates forced instead of driven by logic (includes finish-on-or-before / FNLT) |
| High float (> 44 days) | ✅ | ≤ 5 % | Missing successors |
| Negative float | ✅ | 0 | The plan misses a constrained date; needs a recovery plan |
| High duration (> 44 days) | ✅ | ≤ 5 % | Original duration, not remaining; too coarse to progress |
| Invalid dates | ✅ | 0 | Actuals after the data date or forecasts before it |
| Missed tasks | ✅ (baseline) | ≤ 5 % | Due by the data date per the baseline and not finished on time |
| BEI | ✅ (baseline) | ≥ 0.95 (a ratio) | Activities completed ÷ activities due by the data date |
| Dangling (not DCMA) | ✅ | ≤ 5 % | Start not driven (no FS/SS in) or finish drives nothing (no FS/FF out) |
| Out of sequence (not DCMA) | ✅ | 0 | Started while an FS predecessor is unfinished or an SS predecessor unstarted |
| CPLI | ✅ with `--contract-finish` | ≥ 0.95 | (Critical path length + total float) ÷ length; calendar days, not DCMA's working days |
| Resources | Manual | If required | Activities without resources or cost when loading is required |
| Critical path test | Manual (`cpm_calc.py --delay` in `scheduling-fundamentals`) | Pass | Delay a critical activity; the finish must move by the same amount |

Sources: DCMA 14-Point Assessment (DCMA-EA PAM 200.1, October 2012) and the GAO Schedule
Assessment Guide (GAO-16-89G). GAO treats the DCMA thresholds as a starting point for
analysis, not compliance triggers. Whether PAM 200.1 is still in force is unverified (a
2017 DCMA briefing called it "pending rescission"); the metrics stay in common use.

## 3. Review the result

1. Fix open ends and leads first; they change every other metric.
2. Read each failure before rejecting a schedule: explain it (accepted exception, method
   choice) or return it with the activity list. A threshold miss is a question, not a verdict.
3. Check relationships the script ignored (warning on stderr): links to other projects or
   to LOE/WBS activities make an activity look like it has missing logic.
4. Review each lag and hard constraint with its reason; remove or document it.
5. **Mandatory, not optional:** run the critical path test (`cpm_calc.py --delay` in
   `scheduling-fundamentals`, then confirm in P6 or MS Project) and read the driving path:
   continuous from data date to finish, through the work you expect, driven by logic
   rather than constraints. A schedule can pass every metric and still have a wrong path.
6. Compare with the previous update (`schedule-updating`).
7. Report: metric table, flagged activities, actions, owner and due date
   (`spreadsheet-builder` or `document-writer`).

## Limits

* The script reads stored dates and float; it does not reschedule, so results describe the
  file as last scheduled in P6 or Project. Schedule (F9) before exporting.
* It cannot run the critical path test, check calendars for missing holidays, judge
  whether durations or productivity are realistic, or check resource loading.
* It cannot read a baseline from inside an XER; pass the baseline file. Baseline matching
  is by Activity ID: renumbered activities count as new work and are left out of BEI.
* MSPDI holds one project hours-per-day (`MinutesPerDay`), not one per task calendar, so
  day thresholds on mixed-calendar MS Project files are approximate (`--hours-per-day`).
* CPLI uses calendar days and the latest early finish in the file, not a chosen milestone.
* External relationships (other projects, LOE, WBS summaries) are dropped, not checked.
* Inactive MS Project tasks (`Active=0`) are excluded: they do not schedule, though they
  remain in the XML.

## Pitfalls

* Wrong hours per day in a calendar shifts every day threshold (44 days, lags); check the
  calendars or pass `--hours-per-day`.
* Linking every open end to the finish milestone passes Missing logic but invents float;
  check High float and the critical path afterwards.
* Reporting against DCMA defaults when the scheduling specification sets other
  thresholds; use the specification's numbers.
* BEI ≥ 0.95 with many activities still due: BEI counts any completed activity, including
  work done early; read Missed tasks with it.

## Resources

Libraries, SDKs, samples and tools: [references/resources.md](references/resources.md).
