---
name: 4d-scheduling
description: "Builds 4D construction simulations by linking schedule tasks to model elements - preparing the schedule (WBS that matches model zones, task granularity), preparing the model (zones, pour breaks, temporary works), linking by rules or by a task-id parameter, a script that links and checks task-element links from a CSV schedule and IFC, writing IfcWorkSchedule/IfcTask links into the IFC, running the simulation in Navisworks TimeLiner, Synchro or Bonsai, and reviewing sequence, workspace and logistics clashes. Use when the user creates or checks a 4D model, links MS Project or Primavera tasks to BIM elements, or reviews a construction sequence. Not for writing the schedule logic itself (see scheduling-fundamentals), schedule updates in P6 or MS Project (see schedule-updating), cost (see cost-estimation) or actual progress (see progress-tracking)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# 4D scheduling

## 1. Make the schedule and the model meet

| Schedule side | Model side |
|---|---|
| WBS by zone, level and trade | Zones and levels modelled (a `Zone` parameter, or IfcZone) |
| Tasks no smaller than what the model can show | Elements split at pour breaks and construction joints |
| Temporary works and site tasks | Cranes, scaffolds, formwork, excavation as simple elements |
| Stable task ids (`A1020`) | A task-id parameter, or rules that select elements by class, storey and zone |

Agree the granularity first: a task per pour, per floor and trade, or per area. A 4D model
that is finer than the schedule (or coarser) cannot be read.

## 2. Link

Two methods, both checked by the script:

* **Rules (selectors):** a `selector` column in the task CSV,
  e.g. `class=IfcWall;storey=Level 1`, `type=SLB-200`, `CPset_Zone.Zone=A`, `name~CORE`,
  `Pset_WallCommon.IsExternal=true`. Easy to update when the model changes.
* **Task-id parameter:** each element carries the task id (for example
  `CPset_Construction.TaskId`). Precise, but someone must maintain it.

Name your own property sets with a project prefix (`CPset_`, or `<Org>_4D`): the `Pset_`
prefix is reserved for buildingSMART standard sets.

```bash
uv run scripts/link_schedule.py model.ifc tasks.csv --out links.csv
uv run scripts/link_schedule.py model.ifc tasks.csv --task-property CPset_Construction.TaskId
uv run scripts/link_schedule.py model.ifc p6.csv --date-format %d-%b-%y --write-ifc model-4d.ifc
```

Export the tasks as CSV with `id,name,start,finish[,selector][,type][,predecessors]`
(how to export and carry a task-id field: `ms-project`, `primavera-p6`). Dates are ISO by
default; otherwise give a `strptime` pattern, for example P6 `01-Jan-27` is
`--date-format %d-%b-%y`, MS Project `1/4/27` is `%m/%d/%y`. A leading weekday (`Mon `)
and a trailing time are dropped; `--help` lists the details.

* `type`: `task` (default), `summary`, `milestone` or `loe`. Only `task` rows must have
  elements; export WBS summary rows, milestones and level-of-effort activities with their
  type, or leave them out.
* `predecessors`: task ids separated by `;`, written as finish-to-start `IfcRelSequence`
  by `--write-ifc` (no lag, no other relationship types).
* `--unlinked-out unlinked.csv` lists every unlinked element (the finding shows ten).

Selectors compare booleans case-insensitively and numbers by value (`Width=200` matches
200.0); `storey` and `type` match the exact name, `name~` is the only partial match.

The script links leaf elements only: a curtain wall, stair or assembly is represented by
its parts, which take the storey of their aggregate, and `class=IfcCurtainWall` selects
those parts. It reports elements per task and flags duplicate tasks, bad dates, tasks with
no elements, unlinked elements, elements linked to several tasks, unknown task ids and
`sequence` (a task on a higher storey that starts before a task of the same element class
on a lower storey), and `unknown-predecessor`. Resolve every finding, or record why it is accepted (for example,
furniture is out of scope).

## 3. Simulate

* **Navisworks TimeLiner:** data sources are CSV and MPX (no scheduling software
  needed), MS Project 2007-2013 (must be installed), Primavera P6 through Web Services,
  Primavera PPM 6-8 and Asta Powerproject 11-12. **P6 XML and XER are not data
  sources**: export CSV from P6, or go through MS Project or MPX. Attach with rules or
  search sets that follow the same selectors; set task types (Construct, Demolish,
  Temporary) and appearance. (Navisworks 2026 help, last verified: 2026-12-17.)
* **Synchro:** import the schedule and the IFC, link by resource rules or the task-id
  property.
* **Bonsai / IFC:** the IFC itself holds the schedule. An `IfcWorkSchedule` controls its
  tasks (`IfcRelAssignsToControl`); each `IfcTask` has an `IfcTaskTime` (`ScheduleStart`,
  `ScheduleFinish`, later `ActualStart`, `ActualFinish`); the elements a task builds are
  its outputs, linked with `IfcRelAssignsToProduct` (RelatingProduct = the element,
  RelatedObjects = the task); inputs and resources use `IfcRelAssignsToProcess`. In
  IfcOpenShell these are `ifcopenshell.api.sequence.assign_product` and `assign_process`.
  `--write-ifc` writes the schedule, task times, output links and finish-to-start
  sequences this way. IfcOpenShell `ifc4d` converts whole P6 XML, XER, MS Project XML
  and Powerproject schedules (with calendars and WBS) into IFC when you need more.
* Use `links.csv` to set the task-id parameter in the authoring model if you want the
  link to survive model updates.

## 4. Review the simulation

* **Sequence:** nothing is built before what supports it; no element appears twice.
* **Workspace:** crews of different trades in the same zone at the same time; crane reach
  and lifting zones; access routes (see `site-logistics`).
* **Progress:** compare planned with actual dates (`progress-tracking`).
* **At the data date:** show planned against actual appearance (TimeLiner Planned vs
  Actual); tasks drawn complete while still in progress hide slippage.
* Record the issues as BCF or in the coordination meeting, with the task ids.

## 5. Deliver

A video or a set of dated snapshots per milestone, the link report from the script, and
the list of accepted exceptions. Rerun the script on every schedule or model update.

## Limits

* The IFC written by `--write-ifc` holds dates, outputs and finish-to-start links only:
  no calendar (`IfcWorkCalendar`), no WBS nesting (`IfcRelNests`), no lags or other link
  types, no resources. It is a 4D carrier, not a schedule; IfcTaskTime needs IFC4 or
  later.
* `ScheduleDuration` is elapsed calendar days, so it differs from P6 or MS Project
  working-day durations.
* Matching costs elements × selector tasks with property-set reads per element: slow on
  100 000+ elements with thousands of tasks; split the model or use `--task-property`.
* The `sequence` check compares tasks of the same element class across storeys only; it
  knows nothing of structural support, so columns built after the slab they carry pass.

## Pitfalls

* An element linked to several tasks is normal in some workflows (formwork, rebar, pour
  on one slab; install then strike a temporary prop): split the element, use task types
  (Construct, Temporary, Demolish), and record the accepted `multiple-tasks` findings.
* Navisworks selection sets attached by element break when the model is re-exported;
  attach with search sets on properties (the same selectors) or a task-id parameter.
* Unlinked elements accepted without a recorded reason hide scope missing from the
  schedule: list every exception in the delivery.
