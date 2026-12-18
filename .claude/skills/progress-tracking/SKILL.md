---
name: progress-tracking
description: "Tracks construction progress against the model and schedule - defining what \"done\" means per element and task, capturing progress (site updates on tablets, photos, 360 capture, drones, laser scans), writing status and dates back to model elements (a script that writes a progress CSV into an IFC property set with date checks against the data date, and a script that turns status into percent complete with a rule of credit weighted by model quantities), rules of credit, planned vs actual in 4D, earned value (SPI, CPI) and earned schedule (SPI(t)), and progress dashboards and reports. Use when the user measures or reports site progress with BIM, compares planned and actual progress, builds a progress dashboard, or sets up reality capture for progress. Not for building the 4D model (see 4d-scheduling), updating the schedule in P6 or MS Project (see schedule-updating) or checking geometry deviations (see as-built-verification)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Progress tracking

## 1. Define progress first

* **Status values** per element, agreed with the planner and the QS, for example
  `Not started`, `In progress`, `Installed`, `Inspected`, `Accepted`, each with a
  definition.
* **Rule of credit** per work type, agreed before tracking starts: units complete (m³
  poured), 0/100 for short tasks, 50/50, or weighted milestones (drywall, for example:
  studs 30 %, board one side 30 %, board two sides 20 %, taping 20 %). Status values map
  to those milestones.
* **Unit of progress:** element, zone or task. Elements give detail; zones are faster to
  update. Match it to the 4D link granularity.
* **Properties** on each element: `Status`, `ActualStart`, `ActualFinish`, `UpdatedBy`,
  `UpdatedOn`, in one project property set such as `CPset_Progress` (the `Pset_` prefix
  is reserved for buildingSMART sets).
* With an IFC 4D schedule, actual task dates also belong in `IfcTaskTime.ActualStart` and
  `ActualFinish` of each `IfcTask` (see `4d-scheduling`).

## 2. Capture

| Method | Good for | Watch out |
|---|---|---|
| Site updates in the field tool (`field-bim`) | Element or zone status, daily | Discipline: someone owns the update |
| Photos linked to locations | Evidence, disputes | Volume; name and date them automatically |
| 360 capture (walk-through) | Interior progress, comparing with the model | Needs alignment to the model |
| Drone photogrammetry | Earthworks, structure, roofs, site logistics | Permits, weather, accuracy checks |
| Laser scanning | Precise progress and quality (`as-built-verification`) | Processing time and cost |
| Automatic AI progress tools | Large repetitive projects | Validate per class on sample zones against a manual walk (precision and recall); list what it cannot see (inside walls, above ceilings, behind insulation) |

## 3. Write status back

Update the status properties on the elements (in the authoring model, the federated
model, or the platform's own layer). With IFC, write the field export back:

```bash
uv run scripts/progress_to_ifc.py model.ifc progress.csv -o model-progress.ifc \
    --status-values "Not started,In progress,Installed,Inspected,Accepted"
```

`progress.csv` has `GlobalId` and one column per property
(`GlobalId,Status,ActualStart,ActualFinish,UpdatedBy,UpdatedOn`; ISO dates). Every column
becomes a text property of `CPset_Progress` (`--pset` to change). The script reports
unknown GlobalIds, duplicate rows (it keeps the newest: latest `UpdatedOn`, else the last
row), status values outside the agreed list and dates that are not ISO, and never
overwrites the input. With `--tasks` it also writes `IfcTaskTime.ActualStart` and
`ActualFinish` of the IfcTasks assigned to the elements (a 4D model from
`link_schedule.py --write-ifc`): the earliest element start, and the latest finish once
every element of the task has one. Dates are written as `IfcDate` (IFC4 and later).

Date checks: `--data-date 2027-01-31` rejects rows with dates after the data date
(`future-date`) and rows whose finish is before their start (`finish-before-start`); both
are data errors and are not written. `status-without-date` flags Installed, Inspected or
Accepted without ActualFinish (`--finished-statuses`). `--history` reads an append-only
log, where repeated GlobalIds are normal. For one-off edits by selector use
`ifc_bulk_edit.py` of the `ifc` skill.

Percent complete from the written status, with the rule of credit and a quantity weight:

```bash
uv run scripts/progress_summary.py model-progress.ifc --class IfcWall --weight NetSideArea \
    --credit "Not started=0,In progress=0.5,Installed=1" --group-by storey,class
```

It reports per group the weight total, the earned weight and the percent complete, and
counts elements with no status, a status outside `--credit`, or no weight quantity
(exit 1), so the percentage is never silently off.

## 4. Analyse

* **Planned vs actual:** the 4D model with actual dates (`4d-scheduling`); show behind,
  on and ahead of plan by colour.
* **Quantities done:** model quantities (`quantity-takeoff`) × status gives quantities
  installed per period, by trade and zone.
* **Earned value:** planned value (PV) from the cost-loaded schedule, earned value (EV)
  from quantities installed × budget rates, actual cost (AC) from accounts. Schedule
  performance SPI = EV / PV, cost performance CPI = EV / AC (below 1 means behind
  schedule or over budget); report them per trade. Explain the method in the report; the
  numbers are only as good as the status updates.
* **SPI drifts to 1.0 at completion** even on a late project, because EV ends equal to
  PV. From about two thirds of the duration report Earned Schedule, SPI(t) = ES / AT
  (the time at which the current EV was planned, over the actual time), and always the
  forecast finish date. Schedule forecasting itself belongs to `schedule-updating`.

## 5. Report

A weekly page per project: overall percent complete with its basis, behind-plan zones
and trades with reasons, a look-ahead of critical tasks, and photos as evidence. A
dashboard (`powerbi-bim` in the data plugin) reading the model status and the schedule
keeps the numbers out of hand-made slides.

## Limits

* `progress_to_ifc.py` follows elements by GlobalId only: an element deleted and
  re-created in the authoring tool loses its progress (reported as `unknown-guid`).
* It does not check the order of status values (Accepted before Installed) or that
  statuses agree with the 4D task dates. `ActualStart`, `ActualFinish` and `UpdatedOn`
  must all be ISO dates; an invalid one is a `bad-date` finding and the row is not
  written.
* `progress_summary.py` credits whole elements: a wall half built is whatever status it
  carries; split elements or use zones for finer progress.
* Reality capture shows surfaces, not completion: a fixed but uninspected element and an
  inspected one look the same.

## Pitfalls

* Percent complete by element count overweights small elements: weight by quantity
  (`--weight`) or budget and state the basis.
* Status written into an IFC export is gone in the next export: keep the progress CSV as
  the master and re-apply it to each new model revision with `progress_to_ifc.py`.
* GlobalIds change when elements are deleted and re-created in the authoring tool: rows
  reported as unknown GlobalIds are lost progress, not noise.
* "Installed" counted at delivery inflates progress: installed means fixed in its final
  position, as the planner and the QS agreed.
