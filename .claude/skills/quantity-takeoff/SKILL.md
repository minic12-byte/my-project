---
name: quantity-takeoff
description: "Takes off quantities from BIM models in a way that can be traced and checked - agreeing the measurement rules first (NRM 2, CESMM4, the contract's method), what the model can and cannot give (net vs gross, exporter deductions, joins, openings, items not modelled such as rebar and formwork), exporting base quantities, a takeoff script that groups IFC quantities by class, type and storey in SI units without double counting aggregates and counts elements missing the quantities you price, a script that compares two takeoff revisions item by item, reconciliation against manual or 2D takeoff, and a takeoff report with assumptions. Use when the user needs quantities or a bill of quantities from Revit or IFC models, checks model quantities, compares quantities between model revisions, or prepares quantities for cost estimating. Not for pricing (see cost-estimation), 4D links (see 4d-scheduling) or embodied carbon (see embodied-carbon)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Quantity takeoff from BIM

## 1. Agree the rules before you extract

| Question | Why |
|---|---|
| Which measurement method? (NRM 2, 2nd edition 2021; CESMM4 Revised, 2019; the method the contract or a published norm requires, with its work codes; POMI only on legacy jobs) | It decides net or gross, deductions for openings, units, rounding and item breakdown; work codes become item codes `cost-estimation` can price |
| Which model, which version, which level of information need? | Quantities are only as good as the model; record the source |
| Which items are **not** modelled? | They need another method (see section 4) |
| How are items coded? (classification, work breakdown, cost codes) | So quantities map to bill items without retyping |

Editions last verified: 2026-12-17 (RICS: earlier NRM editions are not for new projects).

## 2. Get quantities into the model

* **Revit:** schedules with calculated fields for quick checks; for IFC, export with
  *Export base quantities* switched on.
* **IFC from any tool:** base quantities are in `Qto_*BaseQuantities` sets. If missing,
  compute them (Bonsai, or IfcOpenShell `ifc5d` `qto`) and record that they were computed.
* **The exporter decides the numbers**, not the measurement method: wall `NetSideArea`
  deducts openings by the exporter's rules, which may differ from the method's
  minimum-opening rule. Reconcile one wall type by hand before issuing.
* **Joins move volume between elements:** wall and floor join order decides which
  element owns the overlap. Two models with different join priority give different
  concrete per element but should give the same total: check the total.
* Prefer **net** quantities for most items, gross where the method measures gross. Never
  mix them in one bill item.

## 3. Extract

```bash
uv run scripts/qto_from_ifc.py model.ifc --group-by class,type,storey --require NetVolume --csv qto.csv
uv run scripts/qto_from_ifc.py model.ifc --class IfcWall --class IfcSlab --group-by type --format csv
```

It sums additive quantities (areas, volumes, weights, counts, `Length` and perimeters;
never `Width`, `Height` or `Thickness`) per group in SI, takes each quantity once per
element (a `Qto_*` set wins over `BaseQuantities`), converts each kind with its own unit,
and counts aggregates once, on their parts. `--help` has the details.

Missing data never looks complete: `count_missing` per group counts elements with no
quantity set, and `--require NetVolume,NetSideArea` adds `missing_NetVolume` per group for
elements whose set lacks the quantity you will price. Both set exit code 1 and the
table lists the elements. Do not issue totals until they are resolved or excluded on
purpose.

Compare two revisions before pricing them:

```bash
uv run scripts/qto_compare.py qto-rev1.csv qto-rev2.csv --key class,type,storey --tolerance 3
```

It lists per item and quantity the old and new value and the percent change, flags
changes above the tolerance and items that are new or removed (exit 1), largest first.

## 4. What the model does not measure

State each as a separate line with its method:

* rebar: kg/m³ ratios per element type until a rebar model exists;
* formwork: contact area (sides and soffits), rarely modelled;
* waste, laps and cutting allowances: percentages by trade, never in model quantities;
* temporary works, excavation working space, small fixings, finishes not modelled.

## 5. Check before you issue

* **Completeness:** element counts per class against the model health report; elements
  with no storey or type are usually modelling errors.
* **Plausibility ratios:** concrete m³ per m² of floor, rebar kg per m³, wall area per
  floor area, against similar projects.
* **Reconcile:** compare 3 to 5 major items with a manual or 2D takeoff; a difference
  above the agreed tolerance (for example 3 %) needs an explanation.
* **Rounding:** round to the method's unit and precision per bill item only, never per
  element.

## 6. Report

Issue the quantities with the source models (file, date, revision) and method; the
table by item code with unit and quantity; assumptions and exclusions; the
reconciliation result; and the change from the previous revision. Keep the CSV and the
command, so the takeoff can be rerun and compared. Hand the table to `cost-estimation`.

## Limits

* The script sums what the model carries. It does not compute quantities, apply
  measurement rules (deductions, minimum openings, measured-gross items) or check that
  geometry and quantities agree.
* `Length` is summed for every class: meaningful for walls, beams and pipes, a dimension
  for slabs; ignore such columns.
* Storey is the `IfcBuildingStorey` an element belongs to, climbing through an `IfcSpace`
  or aggregate; an element contained in a space is not labelled with the space name.
* Types are grouped by `Name`: two types with the same name in different families merge.
* `IfcQuantityTime` and `IfcQuantityNumber` (IFC4X3) are not summed.
* `qto_compare.py` matches items by key text: a renamed type appears as one removed and
  one new item.

## Pitfalls

* Double counting: finishes modelled both as layers and as separate elements, slabs in
  both the structural and the architectural model.
* Never square or cube the length scale: a Revit export in millimetres usually has m²
  and m³ already (rules in `ifc`).
* Missing base quantities are not zero: such elements drop out of the sums while they
  still count in `count`; read `count_missing`.

## Resources

Tools and libraries: [references/resources.md](references/resources.md).
