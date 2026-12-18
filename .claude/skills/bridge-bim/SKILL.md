---
name: bridge-bim
description: "Models bridges with BIM along an alignment - breakdown into IFC 4.3 bridge parts and element classes, placing piers and bearing lines by station, offset and skew, deck levels with crossfall, camber with its reference state, bridge tools (Revit and Dynamo, Civil 3D, OpenBridge, Allplan Bridge, Tekla) and links to analysis, fabrication and asset data. A script converts station, offset and skew on a LandXML alignment to coordinates, bearing line ends, profile and deck levels, with station equations. Use when the user models or coordinates a bridge, places bridge elements along an alignment, or prepares a bridge model for IFC, analysis or asset management. Not for alignment design (alignment-corridor), IFC 4.3 validation (ifc-infrastructure), analysis exchange (structural-analysis-exchange), rebar and precast detailing (tekla-structures), lifting plans (site-logistics), handover data (cobie-handover) or abutment earthworks (earthworks)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Bridge BIM

## 1. Breakdown

| Level | Examples |
|---|---|
| Facility | IfcBridge, PredefinedType GIRDER, ARCHED, CABLE_STAYED, SUSPENSION, TRUSS, CULVERT... |
| Facility parts | IfcBridgePart, PredefinedType SUPERSTRUCTURE, SUBSTRUCTURE, DECK, DECK_SEGMENT, PIER, PIER_SEGMENT, ABUTMENT, FOUNDATION, PYLON; `UsageType` LONGITUDINAL (spans along the bridge) or VERTICAL (layers) |
| Elements | Piles, pile caps, columns, pier caps, bearings, girders, segments, deck slab, barriers, joints, approach slabs |

IFC 4.3 classes for the elements (enumerations from IFC4X3_ADD2, checked against
IfcOpenShell 0.8.5 on 2026-12-17):

| Element | Class and PredefinedType |
|---|---|
| Piles | IfcPile (BORED, DRIVEN...) |
| Caissons | IfcCaissonFoundation for a designed caisson element; IfcFooting CAISSON_FOUNDATION only when the exporter has no IfcCaissonFoundation. Pick one per project |
| Pile cap, spread footing | IfcFooting PILE_CAP, PAD_FOOTING |
| Pier column | IfcColumn PIERSTEM, PIERSTEM_SEGMENT |
| Pier cap, girder, diaphragm, edge beam | IfcBeam PIERCAP, GIRDER_SEGMENT, DIAPHRAGM, EDGEBEAM |
| Bearing | IfcBearing (POT, ELASTOMERIC, SPHERICAL...) |
| Deck slab, wearing course, approach slab | IfcSlab (FLOOR or USERDEFINED for the deck), WEARING, APPROACH_SLAB |
| Concrete parapet | IfcWall PARAPET |
| Steel barrier, railing | IfcRailing GUARDRAIL |
| Expansion joint | IfcDiscreteAccessory EXPANSION_JOINT_DEVICE |
| Prestressing | IfcTendon (STRAND, BAR, WIRE), IfcTendonAnchor |
| Stay and suspension cables | IfcMember STAY_CABLE, SUSPENSION_CABLE, SUSPENDER |

Agree the breakdown and the class per element with the structural team and the client's
asset system before modelling; it drives naming, quantities, 4D and asset data. Two teams
mapping caissons or parapets differently break every schedule that spans them.

## 2. Alignment-driven modelling

* The bridge follows the road or rail alignment (`alignment-corridor`): place piers,
  bearings and girder ends by **station, offset and skew**, never by free coordinates.
* Place by **bearing line**, not pier centreline: give the station and skew of each
  bearing line, and take girder lengths from the distances between bearing lines along
  the girder axis (the chord), not along the alignment (the arc).
* Deck levels follow the profile, superelevation and crossfall: at an offset the level is
  the profile grade elevation plus offset x crossfall, with the sign convention agreed.
* Drive parametric families or components (Dynamo, Allplan Bridge, OpenBridge) from a table
  of stations, skews, lengths and levels; a design change updates the table, not elements.
* **Camber has a reference state.** Record whether values are the fabrication shape, after
  prestress, or final (after creep and shrinkage, at a stated time), and who owns them
  (designer or fabricator). Values without the state put the deck at the wrong level.

Compute setting-out data for a table of stations and offsets:

```bash
uv run scripts/place_by_station.py road.xml piers.csv --output piers_xy.csv
uv run scripts/place_by_station.py road.xml bearings.csv --width 12.5 --crossfall -2.5 \
    --station-equations --output bearing_lines.csv
```

Input CSV `id,station,offset` plus optional `skew_deg` (from the normal to the alignment,
positive clockwise seen from above), `width` (bearing line length) and `crossfall_pct`.
Output: easting, northing and bearing on Line, Curve and clothoid Spiral elements; the two
ends of each bearing line (`left_*`, `right_*`); `design_z` from the profile and `deck_z`
= `design_z` + |offset| x crossfall. With `--station-equations` the CSV holds displayed
stations (as on drawings) and the script converts them; a station in a gap or overlap of
the stationing becomes an error row. A spiral whose computed end misses its End point
makes its stations error rows: fix the LandXML first.

**Verify the placement:** export a pier and bearing schedule from the model (id, station,
offset, skew, top level) and compare it row by row with the design table and the script
output; differences above the agreed tolerance (e.g. 5 mm) are modelling errors. Check
span lengths between bearing lines.

## 3. Tools (check the release notes of the version in use)

| Tool | Typical use |
|---|---|
| Revit + Dynamo | Parametric piers, girders and decks along a Civil 3D alignment |
| Civil 3D | Alignment, profile, corridor approaches; bridge objects (Civil 3D 2027 shows the bridge hierarchy in Prospector, last verified 2026-12-17) |
| Bentley OpenBridge Modeler / OpenBridge Designer | Alignment-based bridge modelling; Designer adds analysis (LEAP, RM Bridge) and, in the 2026 release, rebar modelling (last verified 2026-12-17) |
| Allplan Bridge | Parametric bridge modelling, construction stages, reinforcement |
| Tekla Structures | Steel and precast detailing, reinforcement, fabrication (`tekla-structures`) |

## 4. Analysis, reinforcement and fabrication

* Exchange with analysis following `structural-analysis-exchange`; the analytical line
  model usually comes from the alignment and girder layout.
* Reinforcement in the model only where the LOIN requires it (heavy files).
* Precast segments: unique ids, casting data, match-cast relations, erection sequence
  (`4d-scheduling`).
* Design checks follow the bridge design code the project uses; cite it with its edition.
  This skill does not summarise design codes.

## 5. IFC and handover

* Export IFC 4.3 with IfcBridge and parts, georeferenced; check with
  `ifc_alignment_info.py` (`ifc-infrastructure`) and `georef_check.py` (`gis-bim`).
* Asset data for inspection and maintenance: ids matching the bridge management system,
  materials, bearing and joint types, inspection access, design life (`fm-asset-data`).

## Units

* Analysis models often use kN and m, drawings mm: record units in the exchange
  agreement. Stations, offsets, widths and elevations use the LandXML linear unit;
  crossfall is in percent, skew in degrees.

## Limits

* `place_by_station.py` accepts a LandXML Curve defined by Start + Center + End or by
  Start + PI + End; a spiral with a 0 radius is treated as a tangent end. Output paths
  that cannot be written return exit 2.

* Coordinates are on the LandXML grid, not ground: over long bridges the combined scale
  factor matters (`gis-bim`).
* Only Line, Curve and clothoid Spiral elements; profiles from PVI, ParaCurve and
  UnsymParaCurve (CircCurve as a parabola of the same length).
* `deck_z` applies one crossfall per row; it does not read superelevation tables, so
  give the crossfall of the section at that station (and the side) yourself.
* Bearing line ends are straight lines of the given width; on curved decks the girder
  ends follow the girder layout, not this line.
* No camber, no haunch, no girder depth: top-of-element levels need the agreed depths.

## Pitfalls

* Offset sign: the script takes positive to the right of the alignment direction; a table
  from a tool with left-positive offsets mirrors every pier.
* Skew: agree whether it is measured from the normal to the alignment (the script) or
  from the alignment itself; the two give complementary angles.
* Displayed stations from drawings fed without `--station-equations` place every pier
  after an equation in the wrong place.
