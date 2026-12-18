---
name: ifc-infrastructure
description: "Works with IFC 4.3 (ISO 16739-1:2024, schema IFC4X3_ADD2) for infrastructure - facilities and facility parts (IfcRoad, IfcRailway, IfcBridge, IfcMarineFacility), alignments with horizontal, vertical and cant layouts, stationing with IfcReferent and Pset_Stationing, linear placement, and how to test what an exporter writes. A script summarises facilities and checks alignments offline against the buildingSMART ALB/ALS validation rules (aggregation to the project, layout combinations, zero-length end segments, tangency and gaps, vertical radius, business logic vs geometry) with issues@1 output. Use when the user exports, receives or validates IFC 4.3 road, rail or bridge models, or asks how alignments and stationing work in IFC. Not for general IFC querying (ifc), LandXML alignments (alignment-corridor), georeferencing (gis-bim), modelling a bridge (bridge-bim) or writing IDS (ids-authoring)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# IFC 4.3 for infrastructure

## 1. What IFC 4.3 adds

| Concept | Classes | Notes |
|---|---|---|
| Facilities | IfcRoad, IfcRailway, IfcBridge, IfcMarineFacility, IfcFacility | Used instead of IfcBuilding for infrastructure (IfcBuilding is itself an IfcFacility) |
| Facility parts | IfcRoadPart, IfcRailwayPart, IfcBridgePart, IfcMarinePart, IfcFacilityPartCommon | IfcFacilityPart is abstract; the kind of part is `PredefinedType` |
| Alignment | IfcAlignment nests IfcAlignmentHorizontal / Vertical / Cant, which nest IfcAlignmentSegment | Business logic in `DesignParameters`; geometry in IfcCompositeCurve / IfcGradientCurve / IfcSegmentedReferenceCurve |
| Linear placement | IfcLinearPlacement, IfcReferent | Place elements by distance along an alignment |
| Road and rail elements | IfcPavement, IfcCourse, IfcKerb, IfcRail, IfcTrackElement, IfcSign... | Check the class list in the standard before mapping |
| Earth and ground | IfcEarthworksCut, IfcEarthworksFill, IfcGeotechnicalStratum, IfcBorehole | Volumes and ground models |

**Schema header.** ISO 16739-1:2024 is the schema `IFC4X3_ADD2`. Files headed `IFC4X3`,
`IFC4X3_RC*` or `IFC4X3_TC1` come from pre-standard exporters; ask for ADD2 before you
accept them (the script reports `schema-version`).

**Test the exporter before agreeing it in the BEP.** Export a short alignment with one of
each segment type, a facility with parts and one element per class you need; run the
script and the buildingSMART validation service (validate.buildingsmart.org) on it; open
it in two independent viewers. Support changes with every release of Civil 3D, OpenRoads,
12d and Allplan, so record the tool version with the result. Agree the exchange
requirements as IDS (`ids-authoring`) plus the schema `IFC4X3_ADD2`; no IFC 4.3 model view
or certification is in force as a contract reference (unverified: none found, 2026-12-17).

## 2. Alignment rules

Full table of the ALB/ALS rules and what the script covers:
[references/alignment-rules.md](references/alignment-rules.md) (read it when a validation
report names a rule).

* **Project structure.** Every IfcAlignment is aggregated (IfcRelAggregates) to IfcProject,
  directly or through one parent alignment (ALB004). Placing it in a road or bridge is done
  with IfcRelReferencedInSpatialStructure *in addition*, never instead. ObjectPlacement is
  an IfcLocalPlacement (ALB030).
* **Layouts.** Allowed: horizontal; horizontal + vertical; horizontal + vertical + cant
  (ALB031). To reuse one horizontal for several profiles, the parent alignment holds only
  the horizontal and each child alignment only a vertical (+ cant), one level deep (ALB032).
* **Horizontal segments.** LINE, CIRCULARARC, CLOTHOID and other transitions, each with
  start point, start direction (in PLANEANGLEUNIT), start and end radius (0 = straight,
  positive = counter-clockwise, a left turn) and length. Consecutive segments are tangent.
* **Vertical segments.** CONSTANTGRADIENT, PARABOLICARC, CIRCULARARC, CLOTHOID with start
  distance, horizontal length, start height and start/end gradient as ratios (0.02, not
  2 %). PARABOLICARC carries RadiusOfCurvature = HorizontalLength / (EndGradient -
  StartGradient), negative on a crest; other non-arc types leave it empty (ALB012).
  The radius comparison is made in metres with a 1 mm tolerance, so mm exports are not
  rejected for 0.001 mm rounding.
* **End segment.** Every layout ends with a segment of length 0 (ALB015), and every
  representation curve with a zero-length DISCONTINUOUS segment (ALS015).
* **Business logic and geometry agree.** An Axis representation exists (an empty or
  FootPrint-only shape fails), its type fits the layouts, its `RepresentationType` is
  Curve2D/Curve3D, and vertical/cant layouts also have a FootPrint (ALB021),
  has as many segments (ALB022) of the matching curve types (ALB023), and is continuous
  (ALS016, ALS017). Viewers draw the geometry, not the business logic.
* **Stations.** IfcReferent with PredefinedType STATION nested to the alignment, with
  `Pset_Stationing.Station`; at a station equation also `IncomingStation`, and
  `HasIncreasingStation` for the direction. Each alignment with a horizontal layout
  nests at least one referent (ALB010, industry practice). Agree the start station with
  the designers.

## 3. Check a file

```bash
uv run scripts/ifc_alignment_info.py road.ifc
uv run scripts/ifc_alignment_info.py road.ifc --tolerance 0.001 --format json
uv run scripts/ifc_alignment_info.py road.ifc --format issues > alignment_issues.json
```

Lists facilities and parts, and per alignment its role (standalone, parent, child),
referents, segment types, lengths (m), minimum radius, grades and unchecked joints. Each
finding carries the rule id it mirrors: `not-in-project` (ALB004), `alignment-depth`
(ALB032), `placement` (ALB030), `no-horizontal` / `layouts` (ALB031, ALB032),
`no-zero-length-end` (ALB015), `vertical-radius` (ALB012), `representation-type`
(ALB021), `segment-count` (ALB022), `segment-type` (ALB023), `representation-end`
(ALS015), plus `tangency`, `gap`, `vertical-continuity` and `length-mismatch` on the
business logic, `schema` and `no-alignment` (exit code 1). Information: `schema-version`,
`no-vertical`, `no-referents`, `referent-station`, `no-representation`. Tolerances:
`--tolerance` in metres and `--angle-tolerance` in radians, whatever the file units.

Run it before uploading to the validation service: many projects may not upload models
to a third-party service, and it catches the common exporter errors offline. Then:

* georeferencing with `georef_check.py` (`gis-bim`);
* properties and classes with `ifc` and IDS checks (`ids-validation`);
* the alignment against the design source with `alignment_compare.py`
  (`alignment-corridor`), which compares LandXML and IFC point by point.

## 4. Exchange checklist

* [ ] Schema `IFC4X3_ADD2`; exchange requirements agreed as IDS
* [ ] Facilities and facility parts (with PredefinedType) instead of buildings and storeys
* [ ] Alignments aggregated to IfcProject; layouts per ALB031/ALB032
* [ ] Every layout and representation curve ends with a zero-length segment
* [ ] Alignments with business logic and geometry that agree, not only 3D polylines
* [ ] Station referents with Pset_Stationing
* [ ] Georeferenced (`gis-bim`)
* [ ] Elements classified and with the property sets the client requires
* [ ] Script clean, validation service report attached, viewed in two independent viewers

## Units

* Lengths, radii, heights and stations are in the project LENGTHUNIT (often mm from
  building tools); directions in PLANEANGLEUNIT; gradients are ratios. The script
  converts lengths to metres; check one known station and elevation after export.

## Limits

* The script reads the business logic of the first horizontal, vertical and cant layout.
  It does not evaluate the representation curves, so geometric continuity of the
  geometry (ALS016, ALS017) and positions after transition types other than CLOTHOID
  (CUBIC, BLOSSCURVE, SINECURVE, ...) are not checked; those joints are counted in
  `unchecked_joints`. CLOTHOID ends are integrated numerically (Simpson, well under 1 mm
  over 100 m).
* ALB023 compares horizontal and vertical curve types with the mapping IfcOpenShell 0.8
  uses (e.g. PARABOLICARC to IfcPolynomialCurve, HELMERTCURVE to two
  IfcSecondOrderPolynomialSpiral); cant curve types are only counted.
* Cant values, IfcLinearPlacement of elements and station values themselves are not
  checked; only the presence of `Pset_Stationing.Station` on STATION referents is.
* The validation service evolves: a clean script run is not a pass there. Use both.
* Known exporter bug seen in testing: IfcOpenShell 0.8.5 `create_by_pi_method` writes the
  final zero-length horizontal segment's StartDirection as the tangent's slope instead of
  its angle, which the script reports as `tangency` on any bend (observed 2026-12-17).

## Pitfalls

* The kind of part (CARRIAGEWAY, TRACK, PIER, DECK...) is `PredefinedType`; `UsageType`
  only says how the part divides the facility (LONGITUDINAL, LATERAL, VERTICAL, REGION).
* An alignment only contained in or referenced by a road passes in many viewers but fails
  ALB004: aggregate it to the project.
* A file that opens in a viewer is not a valid one: viewers draw the representation and
  ignore the business logic.

## Resources

Specifications, rules, libraries and sample files: [references/resources.md](references/resources.md).
