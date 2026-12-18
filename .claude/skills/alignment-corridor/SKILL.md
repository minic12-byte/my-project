---
name: alignment-corridor
description: "Designs and checks road and rail alignments and corridors as data - design criteria and their source, horizontal and vertical geometry, transitions, superelevation, stationing and station equations, typical sections and corridor regions, and exchange through LandXML and IFC 4.3. Scripts check LandXML alignments (gaps, tangency, clothoid closure, radii, grades, K-values, spirals, superelevation) and compare a LandXML alignment with its IFC 4.3 export point by point. Use when the user lays out or reviews an alignment, checks alignment geometry from LandXML, sets up typical sections and corridors, or verifies that an exported alignment matches the design. Not for Civil 3D commands (civil3d), Civil 3D .NET or Dynamo code (civil3d-api), OpenRoads (microstation-openroads), IFC 4.3 file validation (ifc-infrastructure), cut and fill (earthworks), bridge placement (bridge-bim) or georeferencing (gis-bim)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Alignments and corridors

## 1. Criteria before geometry

Write the design criteria with their source before laying out: design speed, minimum
radius for the maximum superelevation, transition length or clothoid parameter
A (A² = R x L), maximum and minimum grades, crest and sag K-values (sight distance,
comfort, headlights), lane and shoulder widths, crossfall. Take each from the clause of the
road or rail standard in force (edition checked) or the client's requirements, never from
memory or this skill, and pass them to the script as criteria.

## 2. Geometry rules that decide

* Horizontal: tangent, transition, arc, transition, tangent, tangent at every joint. Avoid
  broken-back curves and short tangents between curves in the same direction: list the
  tangents between curves from the element table and compare them with the standard's
  minimum, as the script does not judge them.
* Vertical: grades joined by parabolic curves (circular arcs in some rail practice);
  coordinate crests and sags with horizontal curves and check sight distance in 3D at
  critical places (intersections, crests under structures).
* Stationing: one start station per alignment; station equations only when unavoidable,
  documented in the design report with their back and ahead stations.
* Rail transitions are often not clothoids (Bloss, cubic parabola, sine, Helmert).
  Check which type the design uses and whether every tool in the chain supports it.

## 3. Check alignment geometry (LandXML)

```bash
uv run scripts/landxml_alignment.py road.xml --min-radius 250 --tolerance 0.005
uv run scripts/landxml_alignment.py road.xml --max-grade 6 --min-k-crest 30 --min-k-sag 20
uv run scripts/landxml_alignment.py road.xml --min-spiral-length 60 --max-superelevation 7 --min-runoff 40
uv run scripts/landxml_alignment.py road.xml --min-radius 250 --format issues > alignment_issues.json
```

Horizontal: each element (type, station, length, radius; spirals with start and end
radius and type). Findings: `gap`, `missing-point`, `tangency` (direction change at a joint,
unless `--allow-kinks`), `spiral-closure` (a clothoid integrated from its start does not
reach its End: wrong rot, radii, length or PI), `min-radius`, `no-length` (curves are
recomputed as R x delta), `length-sum`, `sta-equation`. Station equations with
`staInternal` are applied to the reported stations.

Vertical (`Profile/ProfAlign`): grades between PVIs in %, and per ParaCurve,
UnsymParaCurve or CircCurve the K-value K = L / |g2 - g1| in the file's unit per %
(`K_m_per_percent` in SI). Findings: `max-grade`, `min-k-crest`, `min-k-sag`,
`curve-overlap`. Transitions and superelevation: `short-spiral`, `max-superelevation`,
`short-runoff`. Exit code 1 on findings; `--format issues` writes issues@1 with a stable
`data.key`.

Whole-file summary (surfaces, profiles, pipes): `landxml_summary.py` in `civil3d`.

## 4. Does the IFC export match the design?

```bash
uv run scripts/alignment_compare.py road.xml road.ifc --step 10 --tolerance 0.01
uv run scripts/alignment_compare.py road.xml road.ifc --alignment ML --output samples.csv --format issues
```

Evaluates both alignments every `--step` metres and at every element end, by distance
along from their starts: LandXML Line, Curve, clothoid Spiral and the profile; IFC LINE,
CIRCULARARC, CLOTHOID and CONSTANTGRADIENT, PARABOLICARC, CIRCULARARC. The IFC points go
through the model's IfcMapConversion first. Findings: `position`, `direction`, `elevation`
(over the tolerances), `length`, and `unsupported` segment types that were skipped. Run it
on every IFC 4.3 export before issue; then `ifc_alignment_info.py` (`ifc-infrastructure`)
checks the IFC rules.

## 5. Typical sections and corridors

* Build typical sections from components (lanes, kerbs, shoulders, ditches, daylight)
  with width, crossfall and slope parameters; one section per road type.
* Corridor regions follow changes of typical section; targets drive widenings and
  daylight to the existing ground.
* Sample every 5-10 m on tangents and closer on curves and transitions (follow the
  project's rule); check cross sections at critical stations (start and end of
  superelevation, intersections, structures).
* Corridor surfaces (top, datum) feed `earthworks` and drainage design.

## 6. Exchange

* LandXML 1.2 (2008) is the last released schema; a 2.0 draft (2014) was never released
  (source: Wikipedia; landxml.org could not be reached; last checked 2026-12-17). Tools
  differ in how they write spirals (`spiType`), station equations and profile stations:
  treat every export as untrusted until the script and a spot check of three stations in
  the source tool agree.
* IFC 4.3 alignments for BIM coordination (`ifc-infrastructure`); compare them with the
  design using `alignment_compare.py`.
* One owner per alignment; other disciplines reference it, never redraw it.

## Units

* `landxml_alignment.py` reports lengths, stations and K in the file's linear unit (as
  stations are quoted that way) and adds `metres_per_unit`, `length_m` and
  `K_m_per_percent`. Give criteria in the file's unit: a metric K of 30 m/% against a file
  in ft/% passes crest curves about three times too short. US survey foot and
  international foot differ by 2 ppm (6 mm over 3 km).
* `alignment_compare.py` works in metres and degrees whatever the file units.

## Limits

* The scripts check geometry data, not design quality: no sight distance, no 3D
  coordination of horizontal and vertical curves, no crossfall of typical sections, no
  lane widths, no broken-back curves.
* Only clothoid spirals are integrated (Simpson's rule, sub-millimetre over 100 m). Other
  `spiType` values leave the following joint in `unchecked_joints`; check it in the
  design tool. A spiral without PI takes its start direction from the previous element.
* `--format issues` keys each finding on the full detail (rule, alignment and finding
  text including station), not on the profile name: several min-K, grade or overlap
  findings on one profile stay separate BCF topics.
* Profile PVI stations are assumed to be internal stations (unverified for every
  exporter: export one alignment with a station equation from your tool and compare
  before relying on profile findings after an equation).
* CircCurve profiles are reported with K; `alignment_compare.py` treats them as
  parabolas of the same length, which differs by millimetres on long, sharp curves.
* A LandXML Curve defined by Start + PI + End (no Center) is accepted; a curve whose
  spiral radius is 0 is treated as a tangent end. `alignment_compare.py` reports
  `no-profile` (exit 1) when only one side has a vertical profile, so a 2D export cannot
  pass a 3D design check; it also warns when the LandXML declares no unit (metres assumed).
* `alignment_compare.py` compares by distance along, not by station label; check the
  start stations it reports. It ignores IFC representation curves and LandXML
  superelevation, and skips segment types it does not evaluate.

## Pitfalls

* No findings is not a pass when `unchecked_joints` is above 0.
* A corridor sampled too coarsely on curves and transitions cuts corners in surfaces and
  in the volumes `earthworks` takes from them.
