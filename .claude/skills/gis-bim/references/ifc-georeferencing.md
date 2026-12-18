# Georeferencing in IFC: rules and checks

Summarised from the IFC 4.3 documentation (buildingSMART/IFC4.x-development, entities
IfcCoordinateReferenceSystem, IfcMapConversion, IfcMapConversionScaled, IfcRigidOperation)
and the buildingSMART validation rules (github.com/buildingSMART/ifc-gherkin-rules,
`features/rules/GRF`). Last verified: 2026-12-17.

## Entities

| Entity | Schema | Use |
|---|---|---|
| IfcMapConversion | IFC4, IFC 4.3 | Scale, rotate, translate the model context to a projected CRS |
| IfcMapConversionScaled | IFC 4.3 (ADD1 on) | Map conversion plus FactorX/Y/Z on top of Scale, when factors are agreed (grid to ground) |
| IfcRigidOperation | IFC 4.3 (ADD1 on) | Translation only (FirstCoordinate, SecondCoordinate, Height): truncated map coordinates, or angles for a geographic CRS |
| IfcProjectedCRS | IFC4, IFC 4.3 | Name, GeodeticDatum, VerticalDatum, MapProjection, MapZone, MapUnit |
| IfcGeographicCRS | IFC 4.3 | Latitude/longitude target (with IfcRigidOperation) |
| IfcWellKnownText | IFC 4.3 | WKT definition of a CRS without an EPSG code |
| ePSet_MapConversion, ePSet_ProjectedCRS | IFC2X3 | The same data as property sets on IfcProject or IfcSite |

## Order of operations (IfcMapConversion and IfcMapConversionScaled)

1. Multiply x, y, z by `Scale` (project unit to map unit; 1.0 when omitted).
2. IfcMapConversionScaled only: multiply x by FactorX, y by FactorY, z by FactorZ.
3. Rotate counter-clockwise about z by atan2(XAxisOrdinate, XAxisAbscissa).
4. Translate by Eastings, Northings, OrthogonalHeight (in map units).

So `Scale` never carries a grid factor; a grid-to-ground factor goes in FactorX/FactorY.

## Validation rules (GRF)

Rules tagged implementer agreement are errors on the validation service; industry
practice rules are warnings.

| Rule | Kind | What it requires | Script |
|---|---|---|---|
| GRF001 | implementer agreement | All IfcGeometricRepresentationContext (not sub-contexts) of an IFC 4.3 file share one coordinate operation, or none has one | `georef_check.py` (`context-operations`) |
| GRF002 | disabled | Name refers to a valid EPSG code | - |
| GRF003 | industry practice, not active | IFC4 with IfcBuilding has an IfcProjectedCRS; IFC 4.3 with IfcFacility has a CRS | `georef_check.py` (`no-georef`) |
| GRF004 | implementer agreement | A Name starting `EPSG:` is a valid CRS code; GeodeticDatum and VerticalDatum given as `EPSG:` codes identify a datum (or CRS) of the right kind | `crs_probe.py` (code, `--vertical`) |
| GRF005 | industry practice | Scale = project length unit / map unit | `georef_check.py` (`unit-scale`) |
| GRF006 | implementer agreement | IFC 4.3: a Name not starting `EPSG:` must be `WKT` with an IfcWellKnownText; Name `WKT` needs the text; an attached text needs Name `WKT` | `georef_check.py` (`no-crs-code`, `no-crs-wkt`, `crs-name-form`) |
| GRF007 | implementer agreement | IfcProjectedCRS.VerticalDatum identifies a vertical datum or vertical CRS | `crs_probe.py --vertical` |
| GRF008 | implementer agreement | IfcRigidOperation coordinates are length or plane angle measures | read by `georef_check.py`, not judged |

The rule set changes: check the GRF folder of the rules repository before quoting it in a
BEP.

## Worked check (a mm model on a metre grid)

* Project LENGTHUNIT = MILLI METRE, MapUnit = METRE: Scale must be 0.001.
* Effective scale = Scale x map unit / project unit = 0.001 x 1 / 0.001 = 1.0.
* A file that writes Scale 1.0 puts a point 10 m from the model origin 10 km from the map
  origin: `unit-scale` with "expected Scale 0.001".
