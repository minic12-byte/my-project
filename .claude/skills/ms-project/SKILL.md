---
name: ms-project
description: "Builds and maintains construction schedules in Microsoft Project desktop (.mpp) - auto-scheduled tasks, project, task and resource calendars, summary tasks and outline as WBS, links and lags, constraints, honor-constraint and auto Start-No-Earlier-Than traps, deadlines, durations, task types and effort-driven scheduling, baselines, tracking against a status date, split in-progress tasks, total slack and driving-path views, reports, MSPDI XML export for exchange and checking, differences from Planner and the retired Project Online, and common errors. Use when the user creates, reviews, updates or exports a schedule in MS Project (.mpp or XML), or asks about slack, status date or tasks that do not move. Not for CPM theory (scheduling-fundamentals), DCMA-style checks (schedule-quality-check) or Primavera (primavera-p6)."
license: MIT
compatibility: "Needs Microsoft Project desktop (Windows)."
---

# Microsoft Project for construction schedules

Concepts (logic, float, calendars, baselines) live in `scheduling-fundamentals`; this
skill is how to do them well in MS Project desktop.

## Set up (File > Options > Schedule and Advanced)

| Setting | Do |
|---|---|
| Task mode | **Auto Scheduled** for every task (new tasks Auto). Manual tasks ignore logic and calendars; use them only for placeholders, then convert. |
| *New tasks are effort driven* | Off. Otherwise adding a resource shortens the task. |
| *Tasks will always honor their constraint dates* | Off for a logic-driven network: when on, a hard constraint beats logic and the conflict shows only as negative slack. If the contract wants it on, review every negative-slack task each update. |
| *Split in-progress tasks* | On. Without it the status-date options under Calculation do nothing. |
| Project calendar | Working days, hours per day and holidays of the site. Set *hours per day / week* to match, or day durations convert wrongly. |
| Task calendars | For work with different hours (night shifts, curing over weekends); tick *Scheduling ignores resource calendars* only on purpose. |
| Start date | Project Information: schedule from Start (not from Finish), status date set. |

Check the defaults on your build; they have changed between versions.

## Structure and logic

* **Outline = WBS:** summary tasks by zone, level and trade. Show the WBS code (or an
  outline code) and keep a stable activity ID in a text field; *ID* renumbers when rows
  move, *Unique ID* does not.
* **Links on detail tasks only**, never on summary tasks. Every task has a predecessor
  and a successor except start and finish milestones.
* **Link types:** FS by default; SS/FF with a lag where work overlaps. Lags are in
  working time unless typed as elapsed (`3ed`). Avoid negative lags; split the task.
* **Constraints:** keep *As Soon As Possible* and drive dates with logic. Use a
  **Deadline** for a contractual date (indicator when missed, affects slack) instead
  of *Must Finish On*.
* **Typing a Start date, or dragging a bar, on an auto-scheduled task silently sets
  *Start No Earlier Than*** (Microsoft, last verified: 2026-12-17). After every editing
  session, filter Constraint Type ≠ As Soon As Possible and remove the accidental ones.
* **Inactive tasks** (Task > Inactivate) do not schedule but stay in the file and the XML;
  delete them or flag them before exchange.

## Durations and resources

* Durations in working days; estimated durations (`5d?`) are cleared before baseline.
* **Task type:** Fixed Duration for most construction tasks; Fixed Work / effort-driven
  only when crew size really changes duration.
* **Resources and costs** are worth it for histograms, crew levelling or cost-loaded
  S-curves; otherwise use a text field for trade or crew. Do not level automatically;
  review over-allocations and fix by logic. Costs: `cost-estimation`.

## Baseline and tracking

* **Set Baseline** once logic is checked and approved. Baseline (0) plus Baseline 1-10
  give 11 sets; Baseline (0) drives the variance columns; record which is the approved
  baseline. *Clear Baseline* only for errors before approval.
* **Status date** = data date. Update with the Tracking table: actual start, actual
  finish, remaining duration. Prefer them over typing % complete, which recalculates
  remaining duration from the original estimate.
* Options > Advanced > Calculation: move completed parts after the status date back and
  incomplete parts before it forward (needs *Split in-progress tasks*).
* *Update Project* "as scheduled" and *Mark on Track* write planned dates as actuals; use
  them only on a copy to seed dates. Update cycle and reporting: `schedule-updating`.

## Views and reports

| Need | How |
|---|---|
| Critical tasks | Gantt Chart Format > Critical Tasks; filter *Critical*; set *tasks are critical if slack is less than or equal to* 0 (Options > Advanced) |
| Several critical paths | Options > Advanced > *Calculate multiple critical paths* |
| Driving path | Select the finish milestone, Task Path > *Driving Predecessors*; follow it back. MS Project has no longest-path calculation: *Critical* means Total Slack ≤ threshold, which misleads with deadlines, constraints or several calendars |
| Float | *Total Slack* and *Free Slack* columns; group or sort by Total Slack |
| Variance | Tracking Gantt; table *Variance*; Start/Finish Variance columns |
| Reports | Report tab (Critical Tasks, Late Tasks, Cost Overview), or export to Excel (`spreadsheet-builder`) |

A VBA macro that lists every task with a constraint other than ASAP, manual tasks and
inactive tasks: [references/constraint-audit.md](references/constraint-audit.md). Run it
before each baseline and each issue.

## Exchange and checking

* **File > Save As > XML (MSPDI)** carries tasks, links, lags, calendars, constraints,
  baselines and resources; it is the format `schedule-quality-check` and `scheduling-tools`
  read, and that P6, Asta and Synchro import. Navisworks TimeLiner:
  use the Microsoft Project data source (needs Project installed on the same machine) or
  CSV, see `4d-scheduling`. Project desktop cannot open or save MPX (Microsoft, last
  verified: 2026-12-17); if a tool needs MPX, convert with MPXJ.
* Keep the .mpp as master; send PDF with the legend, status date and baseline named.

## Desktop vs online

Last verified: 2026-12.

* Project Online (PWA) retired on 30 Sep 2026: its projects, schedules, timesheets and
  enterprise data are no longer accessible, and Project desktop can no longer open or
  publish to it. Recover schedules from your own .mpp or MSPDI copies (Microsoft Learn,
  last verified: 2026-12-17).
* Project for the web is now Planner (premium plans). It has fewer scheduling features
  (calendars, constraint types; baselines cannot be imported). No documented MSPDI export
  was found (unverified): check before relying on Planner for a contract schedule.
* Project desktop and Project Server Subscription Edition continue.

Use the desktop .mpp or MSPDI XML for contract schedules.

## Limits

* No activity codes like P6: use outline codes and custom fields.
* One baseline (Baseline 0) drives the variance columns; others need custom views.
* No retained-logic / progress-override switch like P6; how out-of-sequence work schedules
  depends on *Split in-progress tasks* and the Calculation options (unverified in detail:
  test on a copy).
* MSPDI holds one project hours-per-day value, not one per task calendar, so external
  checks that convert hours to days are approximate on mixed calendars.
* No multi-user, multi-project database without Project Server.

## Pitfalls

* Task does not move with its predecessor: manually scheduled or constrained (often the
  hidden Start No Earlier Than above); set Auto Scheduled and *As Soon As Possible*.
* Durations like 0.6d: hours per day in Options do not match the project calendar.
* Dates jump when resources are assigned: the task is effort driven; set Fixed Duration
  and clear *Effort driven*.
* Progress in the future or work left in the past: no status date, or the Calculation
  options are off.

## Resources

Libraries, SDKs, samples and tools: [references/resources.md](references/resources.md).
