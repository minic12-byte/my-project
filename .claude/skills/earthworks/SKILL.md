---
name: earthworks
description: "Calculates and plans earthworks from surfaces - existing ground and design surfaces from survey, corridors and grading, cut and fill by grid, TIN-to-TIN or average end area, swell and compaction factors, topsoil and unsuitable material, mass haul and balance, staging, and volumes for payment with their accuracy. Scripts compute cut and fill between two LandXML TIN surfaces (boundaries, voids, strip depth, SI output, cell convergence check) and a mass haul diagram with balance points and haul from section areas. Use when the user computes cut and fill, balances earthworks, prepares a mass haul, or checks contractor volumes. Not for alignment and corridor design (alignment-corridor), Civil 3D grading commands (civil3d), building quantities (quantity-takeoff), pricing (cost-estimation), haul roads and laydown (site-logistics), progress against the schedule (progress-tracking) or processing drone point clouds (point-cloud-processing)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Earthworks

## 1. Surfaces first

* **Existing ground (EG):** from a survey with date, method and vertical accuracy (RMSE).
  Check it for spikes, holes and long thin triangles at the edge before using it.
* **Design (FG):** corridor, grading and platform surfaces combined into one final
  surface, at formation (subgrade) level where volumes are measured to formation.
* Both surfaces in the same coordinates, units and height datum (`gis-bim`).

## 2. Accuracy decides what you can report

* **Survey error dominates.** A systematic vertical bias of 5 cm over 1 ha is 500 m³.
  State the survey accuracy with every payment volume, and do not report volumes to more
  precision than area x vertical accuracy.
* **Method.** Grid sampling converges to the TIN-to-TIN volume as the cell shrinks; run
  `--check-convergence` and use a smaller cell when cut or fill changes by more than
  0.5 %. Average end area overestimates the prismoidal volume when consecutive end areas
  differ greatly, and on curves the sections are not parallel: apply the prismoidal and
  curvature (eccentricity) corrections where the contract asks for them.
* **Factors.** Swell (bank to loose) and shrinkage (bank to compacted) vary by material
  and compaction method: carry one factor per material layer from the geotechnical
  report, never one site factor from memory.
* Agree the payment method in the contract and report every volume with its method,
  surfaces and dates.

| Method | Use | Notes |
|---|---|---|
| Grid sampling (`cut_fill.py`) | Quick checks, any two surfaces, heatmaps | Converges with smaller cells |
| TIN-to-TIN (composite volume surface) | Design and payment quantities | Standard in civil tools |
| Average end area (cross sections) | Linear works, measurement by section | Depends on section spacing; corrections above |

## 3. Compute cut and fill

```bash
uv run scripts/cut_fill.py existing.xml design.xml --cell 1.0 --check-convergence
uv run scripts/cut_fill.py site.xml site.xml --existing-surface EG --design-surface FG \
    --swell 1.25 --fill-factor 1.10
uv run scripts/cut_fill.py eg.xml fg.xml --boundary stage1.csv --grid-csv cells.csv --strip-depth 0.3
```

Samples both TIN surfaces on a grid and reports compared area, cut (bank), fill
(compacted), `fill_minus_cut`, cut loose volume for haulage (`--swell`), bank volume
needed for the fill (`--fill-factor`) and `balance` = cut bank - fill bank needed
(positive = surplus), in the file's units and in SI (`*_m2`, `*_m3`).

* Surface boundaries in the LandXML (outer, void, island) are honoured; faces flagged
  invisible are skipped.
* `--boundary` is a CSV of `easting,northing` vertices (contract, stage or payment
  limit). Cells are kept by their centre point, so the compared area differs from the
  polygon area by up to about a cell along the edge; both are reported.
* `--strip-depth` removes topsoil from the existing ground (`topsoil_strip`) and computes
  cut and fill from the stripped ground. Unsuitable material and rock need their own
  surfaces: run the script per layer.
* `--grid-csv` writes `easting,northing,dz` per cell for a heatmap; check it for spikes.

## 4. Balance and mass haul

```bash
uv run scripts/mass_haul.py sections.csv --fill-factor 1.15 --cut-usable 0.9 --free-haul 300
uv run scripts/mass_haul.py sections.csv --output ordinates.csv --format json
```

Input: `station,cut_area,fill_area` from the civil tool's section volume report. Output:
volumes per interval (average end area), the mass haul ordinate (cut usable minus fill
bank needed, cumulative), balance points, the final surplus or import, and per balanced
stretch the volume moved, the haul (volume x distance) and the average haul distance. With
`--free-haul` an overhaul estimate (volume x average haul beyond free haul); contracts often
define overhaul by the free-haul chord method instead, so confirm before paying on it.
`--output` writes the ordinates for a chart. Compare the totals with the civil tool's
TIN-to-TIN volume; a difference of more than a few percent means a surface, boundary or
section spacing problem.

* Separate the materials: topsoil (reused), unsuitable (to disposal), rock, suitable fill.
* Minimise import and disposal; haul routes and stockpiles belong to `site-logistics`.

## 5. Staging and control

* Stage surfaces (bulk excavation, formation, temporary works) for 4D and progress.
* Survey during the works and recompute against the design and the previous survey;
  progress reporting belongs to `progress-tracking`.
* Keep each volume report with surfaces, dates, accuracy, method, factors and the
  command, so it can be rerun and audited.

## Units

* `cut_fill.py` reads `linearUnit` from each file's `Units` element, stops if they differ,
  and reports file units plus SI fields. US files give ft³; convert to yd³ explicitly.
* `mass_haul.py` keeps the units of its input (m and m² give m³ and m³·m).

## Limits

* `cut_fill.py` samples a grid: it is not a TIN-to-TIN volume, and thin slivers along
  boundaries are lost or gained by up to a cell. Pure Python: about a million cells per
  run take seconds to tens of seconds.
* One swell and one fill factor per run; no material layers, no bulking of rock.
* Breaklines are only used through the TIN faces in the file; the script does not
  re-triangulate.
* `mass_haul.py` uses average end area without prismoidal or curvature correction, one
  balance line at zero, no borrow or spoil sites along the line, and an approximate
  overhaul.
* Neither script knows the survey accuracy: the uncertainty statement in section 2 is
  yours to make.

## Pitfalls

* Measuring to the finished road top instead of formation under-reports cut by the
  pavement thickness.
* Without `--boundary` the script compares the overlap of the two surfaces, which is
  rarely the payment area.
* Bank, loose and compacted volumes are not comparable: never balance cut bank against
  fill compacted directly.
