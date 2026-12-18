---
name: field-bim
description: "Brings BIM to the construction site - choosing field tools (Forma Build, formerly Autodesk Build, Dalux, Trimble Connect, BIMcollab, Revizto, viewer apps), preparing light field models and sheets, offline use on tablets, setting out from the model with total stations (a script that exports grid intersections and element points from IFC in map coordinates, with duplicate-id and coincident-point checks and the controller's column order), point naming, grid scale factor and the accuracy chain, site issues and inspections linked to model elements, checklists, and getting field data back to the design team as BCF. Use when the user sets up BIM for site teams, prepares models for tablets, plans model-based setting out, or organises site issues and inspections. Not for clash coordination in design (see the coordination plugin), progress measurement (see progress-tracking) or project coordinate setup (see shared-coordinates)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Field BIM

## 1. Decide what the site needs

Ask the site team first, not the BIM team: which questions they answer daily (where is
this sleeve, what is the latest drawing, what is the wall type here) and which device
they use. Typical uses:

| Use | What the field needs |
|---|---|
| View drawings and model | Latest issued sheets and a light federated model, offline |
| Issues and snags | Issue linked to a location or element, with photos, assignee and due date |
| Inspections and checklists | Forms per work type (pre-pour, MEP install, fire stopping) with signatures |
| Setting out | Points exported from the model to the total station |
| Measure and check | Dimensions and elevations in the model, compared on site |

## 2. Choose the tool

Pick one platform for the project, matching the CDE where possible (for example Forma
Build with Forma Data Management, formerly Autodesk Build and Autodesk Docs, renamed in
March 2026; Trimble Connect with Tekla; Dalux, BIMcollab or Revizto as tool-neutral
options). Product names last verified: 2026-12-17. Check: offline mode, IFC and native model support, BCF in and out, forms,
user licences for subcontractors, and data export at the end of the project.

## 3. Prepare models and sheets for the field

* Only **issued** models and sheets (the CDE's published or authorised status) go to the
  field; work in progress never does.
* Make the field model light: remove furniture, detail families and links that the site
  does not need; split by zone or level for large projects.
* Keep the properties the site asks for (type, fire rating, system, mark) and drop the rest.
* Name views for the site (`L03 Zone B - MEP`), not for the designer.

## 4. Setting out from the model

1. Agree the control points and coordinate system with the surveyor
   (`shared-coordinates`).
2. Export points from the model (grid intersections, sleeves, anchor points, hangers)
   with IDs and descriptions, in the surveyor's format:
   * **From IFC (any tool):**

     ```bash
     uv run scripts/setting_out.py model.ifc --require-georef --out grid-points.csv
     uv run scripts/setting_out.py model.ifc --no-grids --class IfcColumn --prefix-storey \
         --columns id,N,E,Z,desc --out columns.csv
     ```

     It writes `id,E,N,Z,desc` in metres: every IfcGrid axis intersection (`A/1`) and,
     with `--class`, each element's placement origin (id = Tag, else Name). Coordinates
     go through the model's IfcMapConversion and map unit, so they are in the survey
     grid; without one the script warns and writes local coordinates. It stops when the
     map conversion Scale does not match the units (a mm model needs Scale 0.001 on a
     metre grid; rules in `gis-bim`), and prints the first point in local and map
     coordinates for a check. It warns and exits 1 on `duplicate-id` (controllers reject
     or overwrite repeated ids: use `--prefix-storey` or unique Tags) and
     `coincident-point` (often a duplicated element). `--columns` sets the column order the
     controller expects. Most total-station software imports such a CSV after you map the
     columns.
   * **From Revit, with the vendor add-ins:** Trimble Field Points (creates layout points
     in Revit and AutoCAD and exports them to Trimble FieldLink) or Leica Building Link
     (free Revit plug-in that creates and exports layout points for Leica iCON). Both
     products exist (last verified: 2026-12-17); menu names and file formats change by
     version, so check the vendor documentation.
3. Agree with the surveyor before exporting:
   * **Column order and axis names:** many controllers and regions use `P,N,E,Z`
     (northing first). A swapped E/N mirrors every point about the diagonal.
   * **Point ids** unique within a job file, prefixed by level and zone (`L03-C12`).
   * **Grid or ground:** a projected grid has a scale factor (grid against ground
     distance, often a few hundred ppm with the elevation factor). Set out in the grid the
     control network uses and never mix grid and ground distances; the rules live in
     `gis-bim`.
   * **Accuracy chain:** control network, then the total station (typically 1 to 2
     arc-seconds and 1 to 2 mm + ppm for construction instruments), then target and
     setup errors. The model's millimetre precision is not the site's.
4. Before setting out, check two or three exported points against known control or
   built grid points.
5. Set out, record the as-set points, and send back the deviations above tolerance.

## 5. Issues and inspections

* Every issue: location or element, photo, description, discipline, assignee, due date,
  status. Use one status workflow across the project.
* Issues that need design answers go back as **BCF** or as an RFI (coordination plugin),
  not as screenshots in email.
* Inspection forms are linked to zones and tasks, so the record can be found by location
  at handover.

Adoption: short training per role and a weekly look at open issues in the site meeting;
success is decisions made from the model on site, not the number of tablets.

## Limits

* `setting_out.py` exports placement origins and grid intersections only: no edges,
  faces, sleeve centres or bolt patterns, which need dedicated setting-out points in the
  model.
* Grid axes must be IfcPolyline, IfcIndexedPolyCurve or IfcLine; arcs fail, and axes that
  stop short of each other give no intersection (extend them in the model or add points
  by hand).
* It writes CSV only (no JobXML, Leica DBX or other controller formats) and does not apply
  a grid scale factor beyond the model's IfcMapConversion.

## Pitfalls

* The placement origin is the family's insertion point, not always the setting-out point
  (a column inserted at a corner or at its top, a sleeve at its face): check one element of
  each family against its drawing, and export dedicated setting-out points where they
  differ.
* A wrong map conversion shifts every point by the same amount, so points agree with each
  other and still miss the site: check against known control points, not between exports.
* Without an IfcMapConversion `setting_out.py` only warns and writes local coordinates:
  read stderr before sending the CSV to the surveyor.
* Tablets keep offline copies until they sync: a superseded sheet stays on site; check the
  sync and revision in the site meeting.

## Resources

Libraries, SDKs, samples and tools: [references/resources.md](references/resources.md).
