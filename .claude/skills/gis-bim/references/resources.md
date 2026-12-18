# Resources

Libraries, rules and tools for georeferencing BIM. Check that a project is maintained and
matches your software version and licence before depending on it. Last verified: 2026-12-17.

## Rules and specifications

| Source | Use |
|---|---|
| [buildingSMART/ifc-gherkin-rules](https://github.com/buildingSMART/ifc-gherkin-rules) (`features/rules/GRF`) | The georeferencing rules the validation service runs |
| [validate.buildingsmart.org](https://validate.buildingsmart.org) | buildingSMART validation service (uploads the file) |
| [buildingSMART/IFC4.x-development](https://github.com/buildingSMART/IFC4.x-development) | IFC 4.3 entity documentation (IfcMapConversion, IfcCoordinateReferenceSystem, ...) |
| [EPSG dataset](https://epsg.org) | The CRS and datum codes |

## Libraries

| Repository | Use |
|---|---|
| [pyproj4/pyproj](https://github.com/pyproj4/pyproj) | Python interface to PROJ: CRS lookup, transformations, scale factors (used by `crs_probe.py`) |
| [OSGeo/PROJ](https://github.com/OSGeo/PROJ) | The transformation engine; `projsync` downloads the grids |
| [IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell) (`ifcopenshell.util.geolocation`, `ifcopenshell.api.georeference`) | Read and write map conversions in Python |
| [CesiumGS/cesium](https://github.com/CesiumGS/cesium) | 3D globe and 3D Tiles viewer |
| [CesiumGS/3d-tiles-tools](https://github.com/CesiumGS/3d-tiles-tools) | Build, validate and upgrade 3D Tiles |
| [NetTopologySuite/NetTopologySuite](https://github.com/NetTopologySuite/NetTopologySuite) | .NET geometry and topology |

## Standards for the GIS side

| Standard | Use |
|---|---|
| OGC 3D Tiles 1.1 | Streaming 3D content to web viewers |
| OGC CityGML 3.0 | City and building models with semantics |
| OGC I3S | Esri scene layers |
