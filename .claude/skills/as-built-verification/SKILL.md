---
name: as-built-verification
description: "Verifies what was built against the model and prepares as-built models - tolerances by element and standard, survey and laser-scan capture planning, registration and georeferencing of point clouds, scan-vs-BIM deviation analysis (CloudCompare cloud-to-mesh command, colour bands, scripts that sort distances into tolerance classes with percentiles and check each element for deviation and missing coverage as BCF-ready issues), measurement uncertainty against tolerance, recording and resolving deviations, updating the model to as-built, and as-built model acceptance before handover. Use when the user checks construction against the model with scans or surveys, sets tolerances, analyses deviations, or produces and accepts as-built models. Not for converting scans into a new model of an existing building (see scan-to-bim), scan registration and cleaning (see point-cloud-processing) or progress status (see progress-tracking)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# As-built verification

## 1. Agree tolerances

* Use the tolerances of the contract, the specification per trade and the execution
  standards it names (for example the concrete and steel execution standards, or
  DIN 18202 for flatness and verticality in German-speaking markets). ISO 1803 gives the
  vocabulary and principles for expressing building tolerances, not values; ISO 4463-1
  gives setting-out and measurement methods. Whether these editions are still current is
  unverified (last verified: 2026-12-17): check before citing.
* Set them per element type and check type: position, level, verticality, flatness
  (for example floor flatness classes), opening sizes, MEP routes. Many are asymmetric
  (a slab level of +5 / -10 mm): record both sides.
* Agree the acceptance rule for scans too: every scan has noise and outliers, so state
  the share of points that must be within the limits (for example 95 %).
* Record them in one table that the surveyor, the contractor and the checker all use.

## 2. Capture

| Method | Use | Accuracy note |
|---|---|---|
| Total station survey | Key points, grids, levels, anchors | Highest per point |
| Terrestrial laser scanner | Structure, MEP, facades, full rooms | Plan the scan positions and targets |
| Mobile or SLAM scanner | Large interiors, quick coverage | Check against control points |
| Drone photogrammetry | Earthworks, roofs, site | Ground control points needed |

Plan the capture at the right time: before the next trade covers the work (before the
ceiling closes, before the pour).

Set the scan accuracy you ask for with the USIBD Level of Accuracy classes (see
`point-cloud-processing`). The measurement uncertainty must be well below the tolerance:
a ratio of about 1:3 to 1:4 is the usual rule of thumb. When the scan's accuracy is close
to the tolerance, the result is "not proven", not "pass".

## 3. Register and align

Register to the **project control network**, not to the model, and report the
registration error: see `point-cloud-processing`.

## 4. Analyse deviations

* Compare the cloud with the model (Navisworks, Revit with a scan plug-in, Autodesk
  ReCap, Cintoo, Verity, CloudCompare). Produce a heat map with **tolerance classes**
  (within tolerance, warning, out of tolerance).
* **CloudCompare command line** (this skill owns the command; export the model zone as
  OBJ in the scan's coordinates and unit):

  ```bash
  CloudCompare -SILENT -NO_TIMESTAMP -O scan.e57 -O model.obj -C2M_DIST -MAX_DIST 0.10 \
      -C_EXPORT_FMT ASC -ADD_HEADER -SEP COMMA -SAVE_CLOUDS
  uv run scripts/deviation_classes.py scan-c2m.asc --tolerance 0.010 --warning 0.020
  ```

  `-C2M_DIST` gives signed distances by default (`-UNSIGNED` turns that off,
  `-FLIP_NORMS` flips the sign); `-MAX_DIST` limits the search and also applies to C2M.
  Checked against the CloudCompare source (2.14 line, last verified: 2026-12-17); older
  versions may lack options, so try the command on a small test file first. The saved
  file is named after the cloud with the options as a suffix; rename it (`scan-c2m.asc`). Points beyond `-MAX_DIST` get no true distance: never count them as within.
* `deviation_classes.py` counts points per class (within, warning, out) with
  percentages, min, max, mean, RMS and P50/P95/P99 of |d|. `--tolerance-minus` /
  `--tolerance-plus` (and the warning pair) set asymmetric limits; it exits 1 when points
  are out, or with `--max-out-percent 5` only when more than 5 % are.
* **Per element:** `deviation_by_element.py` takes the same files with an element-id
  column (or one file per element, named by GlobalId), a tolerance table per class and
  the list of elements expected, and reports per element the out share, mean and P95,
  plus `no-coverage` for elements with too few points. `--format issues` feeds
  `bcf-workflow`.

  ```bash
  uv run scripts/deviation_by_element.py c2m.asc --element-column GlobalId \
      --elements elements.csv --tolerances tol.csv --format issues > deviations.json
  ```

* **Colour bands** (one convention per project, in the legend of every heat map):
  green within tolerance, amber in the warning band, red out of tolerance; for signed
  maps, shades of blue below the model (minus) and red above it (plus), with the band
  limits at the agreed tolerance values, not at the software's automatic range.
* Check each out-of-tolerance area: is it a construction error, a design change not in
  the model, or a scan artefact?
* Record each real deviation as an issue (BCF) with the location, measured value,
  tolerance and photo.

## 5. Resolve and update

* Construction errors: the contractor fixes or the designer accepts with a decision
  recorded.
* Accepted deviations and site changes: **update the model** to the as-built position
  when they matter for operation (MEP routes, openings, risers, structural changes).
* Mark the model with the as-built status and the survey date per zone.

## 6. As-built acceptance

Before handover: model status, revision and survey reference per zone; the deviation
register closed; the client's as-built information requirements checked with IDS
(`ids-validation`); model, clouds and reports in the CDE (`cde-administration`).

## Limits

* Cloud-to-mesh measures only where there are points: an element that was not built, or
  that the scanner could not see, has no deviation. Check coverage (`no-coverage` in
  `deviation_by_element.py`, or model-to-cloud) before saying "all within tolerance".
* Point shares follow scan density, not area: surfaces near the scanner dominate.
  Subsample to a uniform spacing (for example 5 to 10 mm) before comparing shares.
* Signs come from the mesh normals: an OBJ with flipped normals swaps plus and minus.
  Check the sign on a known element before applying asymmetric limits.
* The scripts classify distances someone else computed; they cannot tell a construction
  error from a scan artefact or a design change, and keep the distances in memory
  (subsample or crop clouds of hundreds of millions of points).
* A point near two elements (a wall meeting a slab) belongs to whichever mesh was closest
  or to both, depending on how the cloud was split: read joints by eye.

## Pitfalls

* Aligning the cloud to the model by best fit hides real deviations: register to the
  control network, and use best fit only for local checks, saying so in the report.
* One run over the whole cloud lets a good slab hide a bad wall: run per element
  (`deviation_by_element.py`) or per zone, and report P95 and the share out, not only the
  mean.
* A model zone exported in internal coordinates or in mm puts every point out of
  tolerance: export the OBJ in the scan's coordinates and unit.
* A scan taken after the next trade covers the work cannot verify it: schedule the capture
  before ceilings close and before pours.
