---
name: gis-bim
description: "Georeferences BIM models and moves data between BIM and GIS - IfcMapConversion, IfcMapConversionScaled and IfcRigidOperation, CRS names as EPSG:n or WKT, height datums and geoids, grid vs ground scale factors, and loading IFC into ArcGIS, QGIS, Cesium or 3D Tiles. Scripts check and compare the georeferencing of IFC files against the buildingSMART GRF validation rules and probe a CRS with pyproj (valid code, convergence, combined scale factor, IfcSite location). Use when the user georeferences a model, finds a model in the wrong place, rotated or scaled on a map, picks a CRS or vertical datum, or exchanges data between GIS and BIM tools. Not for the coordinate strategy inside BIM tools (shared-coordinates), IFC 4.3 alignments (ifc-infrastructure), setting out on site (field-bim), registering scans (point-cloud-processing) or DWG/DGN unit conversion (cad-interop)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; ifcopenshell and pyproj install on first run."
---

# GIS and BIM

The project's coordinate strategy (one page in the BEP) belongs to `shared-coordinates`.
This skill owns the georeferencing rules in IFC, the checks, and the GIS side.

## 1. Decide the CRS first

* **One code in `Name`.** IFC 4.x `IfcCoordinateReferenceSystem.Name` holds exactly one code
  in the form `EPSG:n`. Heights in a national datum: use the compound code (projected +
  vertical, e.g. `EPSG:7405` = British National Grid + ODN height) or the projected code
  plus `VerticalDatum`. Never two codes in one string (`EPSG:2056,EPSG:5728`), never
  `urn:ogc:def:crs:EPSG::n` or an OGC URI: the validation service accepts only `EPSG:`
  (rules GRF004, GRF006).
* **No EPSG code** (a local transverse Mercator zone, a site grid): IFC 4.3 only. Set
  `Name` to `WKT` and attach an `IfcWellKnownText` with the full WKT (GRF006). Fill
  `MapProjection`, `MapZone` and `MapUnit` too, and keep the survey report's projection
  parameters (central meridian, k0, false easting/northing) in the BEP. IFC4 has no
  IfcWellKnownText: such a file cannot be fully georeferenced in IFC4.
* **Heights.** GNSS gives ellipsoidal heights; design uses orthometric or normal heights
  through a geoid model. Record the vertical datum (`VerticalDatum`, an EPSG code of a
  vertical datum or vertical CRS, GRF007) and the geoid model. A geoid mismatch shows up
  as a constant height offset of metres to tens of metres.
* **Dynamic frames.** WGS 84 and ITRF coordinates move with the tectonic plate
  (centimetres per year). For survey work use the national static frame, or record the
  epoch of the coordinates.

Check a code and the factors at the site before writing them into the model:

```bash
uv run scripts/crs_probe.py EPSG:27700 --origin 530000 180000 45 --geoid-separation 47
uv run scripts/crs_probe.py EPSG:25832 --origin 500000 5600000 --site-lat 50.55 --site-lon 9.0
uv run scripts/crs_probe.py local_tm.wkt --origin 200000 300000 --vertical EPSG:5701 --format json
```

It says whether the EPSG dataset in pyproj knows the code (what GRF004 checks), whether it
is projected, its axis units and datum; at the origin the latitude/longitude, the meridian
convergence, the point scale factor, the elevation factor and the combined factor in mm/km;
how far the IfcSite latitude/longitude lies from the origin; whether `--vertical` is a
vertical CRS or datum; and the transformation pyproj used. Exit 1 on an unknown code, a
non-projected map CRS, a wrong vertical code or an IfcSite more than `--site-tolerance`
(100 m) away.

## 2. Georeferencing in IFC

Rules and the transformation order: [references/ifc-georeferencing.md](references/ifc-georeferencing.md)
(read it before writing or debugging a map conversion). In short:

* IFC4 and IFC 4.3: `IfcMapConversion` from the model context to `IfcProjectedCRS`.
  `Scale` converts the project length unit to the map unit and nothing else: a mm model on
  a metre CRS needs 0.001 (GRF005). IFC 4.3 adds `IfcMapConversionScaled` (FactorX/Y/Z,
  for an agreed grid-to-ground factor) and `IfcRigidOperation` (a translation only, e.g. for
  truncated coordinates or a geographic CRS).
* All model contexts share the same coordinate operation (GRF001).
* IFC2X3: `ePSet_MapConversion` and `ePSet_ProjectedCRS` on IfcProject or IfcSite
  (`ePset_` is accepted as an alias; the project and site are both read).
* IfcSite RefLatitude/RefLongitude are approximate: never place a model by them; use
  `crs_probe.py --site-lat/--site-lon` to see whether they agree with the map conversion.

Check and compare files:

```bash
uv run scripts/georef_check.py arch.ifc str.ifc civil.ifc
uv run scripts/georef_check.py site.ifc --offset-tolerance 0.005 --format json
uv run scripts/georef_check.py a.ifc b.ifc --format issues > georef_issues.json
```

Per file it prints the operation (origin, rotation, scale and the effective scale), the
CRS (class, datums, projection, zone, map unit, attached WKT), the IfcSite location and
the rotation implied by TrueNorth. Findings, each with the GRF rule it mirrors: `no-georef`,
`no-crs-code` and `no-crs-wkt` (GRF006), `crs-name-form` (GRF004/GRF006), `unit-scale`
(GRF005), `context-operations` (GRF001), `north-mismatch`, and between files
`crs-mismatch`, `offset-mismatch`, `rotation-mismatch`, `scale-mismatch` and
`site-mismatch`. For two `IfcGeographicCRS` files the degree offsets are converted to
metres (using the site latitude) before comparing with `--offset-tolerance`.
`--allow-crs-name NAME` turns a custom name into a warning for internal
work; the validation service still fails it. `--format issues` writes `bim-skills/issues@1`
with a stable `data.key` for `clash-triage` and `bcf-workflow`.

This skill owns the georeferencing rules; `field-bim` (setting out) and `bridge-bim`
(stations to coordinates) point here.

## 3. Grid vs ground

* Projected distances differ from ground distances by the **combined scale factor** =
  point scale factor x elevation factor (about R / (R + h), h ellipsoidal). Near the edge
  of a zone, or high above the ellipsoid, the difference reaches hundreds of mm per km.
* Decide per project, in the BEP: model on grid (default, matches GIS and survey control)
  or on ground (matches tape distances and fabrication). For ground, put the agreed
  factor in `IfcMapConversionScaled` FactorX/FactorY; never fold it into `Scale`.
* A building tens of metres long needs no factor; a 3 km road or rail model does.

## 4. BIM into GIS, GIS into BIM

* Export IFC with georeferencing, then load it into the GIS or convert it to CityGML,
  3D Tiles or I3S for web viewers. ArcGIS Pro reads IfcMapConversion and IfcProjectedCRS;
  its BIM help also describes a `.prj` file named like the IFC for files without a usable
  CRS, whose linear unit must match the model's (last verified: 2026-12-17). QGIS and GDAL
  have no native IFC reader (last verified: 2026-12-17): go through FME, IfcOpenShell
  scripts, an IFC-to-PostGIS plugin, or 3D Tiles.
* Reduce detail for GIS: envelopes, spaces and key assets, and keep the IFC GlobalId as
  an attribute so features link back.
* GIS into BIM (terrain, parcels, utilities): transform once into the project CRS with a
  documented transformation (pyproj, GIS or FME) and never move data by eye.

## Units

* `MapUnit` can differ from the project length unit; the scripts convert both to metres.
  Without `MapUnit` the map unit is the project length unit: give it explicitly.
* `crs_probe.py` factors are dimensionless; mm/km is the grid-minus-ground difference.

## Limits

* `georef_check.py` reads the first coordinate operation found on the model contexts. It
  does not validate EPSG codes or datum names (GRF004, GRF007: use `crs_probe.py`), and it
  does not transform coordinates or check the vertical datum against survey heights.
* With an `IfcGeographicCRS` target the unit and scale checks are skipped; an
  `IfcRigidOperation` cannot scale, so a project unit that differs from the map unit is
  only warned about.
* `north-mismatch` allows `--north-tolerance` (5°) because TrueNorth includes the meridian
  convergence; it catches sign errors and double rotations, not a 0.5° error.
* pyproj without its transformation grids falls back to less accurate transformations
  (metres, "ballpark" at worst). `crs_probe.py` warns; set `PROJ_NETWORK=ON` or install
  the grids before trusting sub-metre results. Convergence follows PROJ's sign
  convention; check it against the survey report.
* The elevation factor uses the Gaussian mean radius at the site latitude; it is good to
  about 1 mm/km for normal project heights.
* No script reads LandXML, DWG or GIS layers: compare them in the source tool.

## Pitfalls

| Symptom | Likely cause |
|---|---|
| Model kilometres away or in the ocean | Swapped eastings/northings, wrong EPSG, or the map conversion missing |
| About 1000 times too far from the false origin | mm model with Scale 1.0 on a metre CRS (`unit-scale`) |
| Rotated model | Rotation applied twice (TrueNorth and map conversion) or with the wrong sign |
| Heights off by tens of metres | Ellipsoidal vs orthometric heights, wrong geoid, or the elevation in both the base point and the map conversion |
| Small constant offset (metres) | Datum transformation not applied, or a ballpark transformation |
| Lengths differ from the survey by mm per km | Grid vs ground: combined scale factor |
| Plan views placed, other views not | Contexts with different operations (`context-operations`) |

## Resources

Libraries, rules and tools: [references/resources.md](references/resources.md).
