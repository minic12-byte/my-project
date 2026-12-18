---
name: scheduling-tools
description: "Helps choose a scheduling tool and move schedules between tools - Primavera P6, Primavera Cloud, Microsoft Project, Asta Powerproject, Synchro, Tilos linear scheduling, spreadsheet Gantt charts and schedule analytics tools - with exchange formats (XER, P6 XML, MSPDI XML, MPP, PP), conversion pitfalls (calendars, lags, constraint mapping, IDs, codes, LOE, progress), linear and time-location scheduling, a conversion checklist and a compare script (counts, relationship pairs, constraints, calendars, critical set, dates and float per activity). Use when the user selects a planning tool, converts or imports a schedule between tools, or checks that a converted schedule still matches its source. Not for working inside one tool (primavera-p6, ms-project), comparing two monthly updates (schedule-updating) or CPM concepts (scheduling-fundamentals)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Scheduling tools and exchange

## Comparison

Licensing, pricing and editions change: check vendor terms and the current version.

| Tool | Typical use | Strengths | Exchange formats |
|---|---|---|---|
| Primavera P6 Professional | Contractor and owner schedules on large projects; often required by contract | Multi-project database, activity codes, multiple float paths, resource and cost loading | XER, P6 XML, MSPDI XML import/export |
| Primavera P6 EPPM | Enterprise, web-based portfolio of projects | Central database, access control, portfolio reporting | XER, P6 XML |
| Oracle Primavera Cloud | Cloud planning with scenarios and risk | Collaboration, scenario planning | Imports XER and P6 XML from P6 (1 GB per file) and exports both; an XER can be imported as a project, baseline or scenario (Oracle docs, last verified: 2026-12-17) |
| Microsoft Project (desktop) | Small to medium projects, design and owner schedules | Familiar, quick to build | MPP, MSPDI XML |
| Asta Powerproject (Eleco, formerly branded Elecosoft; 2026) | Contractors, strong in the UK and Europe | Bar chart editing, multiple bars per line, 4D options | PP, XER, MSPDI XML |
| Synchro | 4D sequencing and construction simulation | Schedule linked to the model, can also be the master schedule | XER, P6 XML, MSPDI XML, IFC |
| Tilos | Linear / time-location plans | Time-chainage diagrams for roads, rail, pipelines, tunnels | Imports and links P6 and MS Project schedules (check current formats) |
| Smartsheet / spreadsheet Gantt | Simple trackers, look-aheads, small works | Easy to share and fill in | CSV, XLSX; weak or no CPM |
| Schedule analytics (Deltek Acumen Fuse, Schedule Validator, SmartPM, Nodes & Links and similar) | DCMA-style checks, trends and forensic views across many updates | Ready-made metrics and dashboards over XER/MSPDI | Read XER, P6 XML, MSPDI; not scheduling tools |

Pick the tool the contract or client requires first, then the one the team can run
well. A spreadsheet Gantt is not a CPM schedule: no float, no driving logic. This
plugin's scripts cover the core checks (`schedule-quality-check`, `schedule-updating`);
analytics products add breadth, dashboards and support.

## Linear scheduling

For roads, rail, pipelines and tunnels, plan in time-location (chainage on one axis,
time on the other) so production rates, crew spacing and conflicts between crews show
as slopes and gaps. Keep the CPM schedule as the contract schedule; link linear
activities to it by ID, or use a tool that holds both.

## After every conversion

```
uv run scripts/schedule_compare.py source.xer converted.xml --match name
uv run scripts/schedule_compare.py source.xer converted.xer --format json > compare.json
```

`scripts/schedule_compare.py` checks steps 1-7 below. Use `--match code` when IDs survived
the move and `--match name` across tools where IDs change (duplicate names are not paired;
rename them or check `unmatched_duplicates` by hand). Exit code 0 means no differences.
For two updates of one schedule use `--mode update` (owner: `schedule-updating`). Flags:
`--help`.

1. Count activities, milestones and relationships (by type) in source and target.
2. Relationship pairs (predecessor, successor, type, lag in days) added or lost.
3. Calendars: same names and hours per day; spot-check holidays by hand.
4. Project start, finish and data date are equal.
5. Start, finish and total float of every activity; list differences over one day.
6. The critical set (open activities with float ≤ 0): which left or joined; then check
   the order of the driving path in the target tool.
7. Constraints count by type (one vocabulary: P6 Start On and Mandatory Start both count
   as must-start-on; secondary constraints included).
8. Codes, WBS and resource totals present.
9. Run `schedule-quality-check` on both and compare the results.
10. Record the conversion settings and the differences accepted.

## Conversion pitfalls

| Item | What goes wrong | Check |
|---|---|---|
| Calendars | Hours per day, holidays and exceptions lost or renamed; tasks fall back to the default calendar | Calendar list and assignments per activity |
| Lags | Stored in hours or minutes; converted with a different hours-per-day; lag calendar differs (P6 option) | Relationship pairs with lag in the compare |
| Constraints | P6 Start On / Finish On and Mandatory Start / Finish map to MS Project Must Start / Finish On; a P6 **secondary constraint has no MS Project equivalent and is lost** | Constraint count by type |
| Activity IDs | MS Project ID renumbers; P6 Activity ID is text; MSPDI may carry only Unique ID | Map IDs to a stable text field before export |
| WBS and codes | Outline becomes WBS or flat list; P6 activity codes become text or outline fields, or vanish | WBS levels and code values |
| Level of effort | P6 LOE becomes a normal task in MS Project and can join the critical path | LOE list; remove its logic or re-type it |
| Summary tasks | MS Project summaries with logic become P6 WBS (logic lost) or dummy activities | No logic on summaries before export |
| Resources and costs | Units, rates, curves and roles differ; often worth re-creating | Totals of units and cost |
| Progress | % complete types (duration, physical, units) map to one type; actuals and remaining duration shift | Data date, actual dates, remaining duration |
| Relationships to other projects | External links dropped | Count of external links |
| Float settings | Critical by total float or longest path; open ends handled differently | Critical set in the compare |
| Baselines | XER carries none; P6 XML can | Send the baseline as its own project or in P6 XML |

## Limits

* `schedule_compare.py` compares stored values and does not reschedule. Calendars are
  compared by name and hours per day (MSPDI has one project-level `MinutesPerDay`, not
  one per calendar), not by working days or holidays inside calendars. It does not
  compare activity codes, resources or the order of the driving path; steps 3 (holidays),
  6 (order) and 8 stay manual.
* MSPDI lags in elapsed or percent formats are compared in raw working-time units, so
  such lags may show as differences after a correct conversion.
* Level-of-effort activities are kept in the compare (a conversion must carry them),
  unlike `schedule-quality-check`, which excludes them from its metrics.

## Resources

Libraries, SDKs, samples and tools: [references/resources.md](references/resources.md).
