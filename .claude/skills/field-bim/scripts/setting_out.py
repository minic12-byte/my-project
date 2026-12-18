# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9", "numpy"]
# ///
"""Export setting-out points from an IFC model as CSV ``id,E,N,Z,desc`` in metres.

Points:

* every intersection of two axes of an IfcGrid (id ``A/1`` from the axis tags), at the
  height of the grid placement;
* with ``--class``, the placement origin of each element of that class (columns, sleeves,
  anchors, hangers); id is the element Tag, else its Name, else its GlobalId.

Coordinates are converted to map coordinates with the model's IfcMapConversion (IFC4 and
later, or ePSet_MapConversion in IFC2X3) and the map unit, so they match the surveyor's
grid. Without a map conversion the script writes local engineering coordinates and warns;
``--local`` forces local coordinates. Check two or three points against the control
network before setting out: the script prints the first point in local and map
coordinates on stderr for that check.

Unit check: IfcMapConversion.Scale must convert the project length unit to the map unit
(a mm model on a metre grid needs 0.001). When Scale x map unit / project unit is not 1
within 1 %, every point lands far from its place (a mm model with Scale 1.0 puts a point
8 m from the origin 8 km out), so the script stops with an error; ``--trust-scale``
exports anyway. The georeferencing rules are owned by the ``gis-bim`` skill
(``georef_check.py``).

Checks before the file goes to the surveyor (reported on stderr, exit 1, points still
written): duplicate-id (most controllers reject or overwrite a repeated point id; use
``--prefix-storey`` or unique Tags) and coincident-point (two points within 1 mm, often
a duplicated element). ``--require-georef`` also exits 1 when the model has no map
conversion.

``--columns`` sets the column order and subset, for example ``id,N,E,Z,desc`` for
controllers that read northing first (a swapped E/N mirrors every point about the
diagonal). ``--prefix-storey`` prefixes element ids with their storey name
(``Level 3-C12``).

Limits: placement origins and grid intersections only (no edges, faces, sleeve centres or
bolt patterns); grid axes must be IfcPolyline, IfcIndexedPolyCurve or IfcLine (arcs
fail); grid axes that stop short of each other give no point; CSV only (no JobXML or
Leica DBX).

Examples::

    uv run scripts/setting_out.py model.ifc --out points.csv
    uv run scripts/setting_out.py model.ifc --no-grids --class IfcColumn --prefix-storey --out columns.csv
    uv run scripts/setting_out.py model.ifc --columns id,N,E,Z,desc --require-georef --out points.csv

Exit codes: 0 points written and clean, 1 no points, duplicate or coincident points, or no
georeference with --require-georef, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

FIELDS = ["id", "E", "N", "Z", "desc"]


def unit_to_si(unit) -> float:
    import ifcopenshell.util.unit as uu

    scale = 1.0
    while unit is not None and unit.is_a("IfcConversionBasedUnit"):
        scale *= unit.ConversionFactor.ValueComponent.wrappedValue
        unit = unit.ConversionFactor.UnitComponent
    if unit is not None and unit.is_a("IfcSIUnit"):
        scale *= uu.get_prefix_multiplier(unit.Prefix)
    return scale


def axis_line(axis, matrix):
    """Start and end of a grid axis in project coordinates (2D)."""
    import numpy as np

    curve = axis.AxisCurve
    if curve.is_a("IfcPolyline"):
        pts = [p.Coordinates for p in curve.Points]
    elif curve.is_a("IfcIndexedPolyCurve"):
        pts = list(curve.Points.CoordList)
    elif curve.is_a("IfcLine"):
        p = curve.Pnt.Coordinates
        d = curve.Dir.Orientation.DirectionRatios
        m = curve.Dir.Magnitude
        pts = [p, (p[0] + d[0] * m, p[1] + d[1] * m)]
    else:
        raise ValueError(f"grid axis {axis.AxisTag}: {curve.is_a()} is not supported")
    a, b = (matrix @ np.array([q[0], q[1], 0.0, 1.0]) for q in (pts[0], pts[-1]))
    return a[:3], b[:3]


def intersect(p, q, tol: float = 1e-6):
    """Intersection of segments p and q (2D, small tolerance at the ends), or None."""
    import numpy as np

    (x1, y1), (x2, y2) = p[0][:2], p[1][:2]
    (x3, y3), (x4, y4) = q[0][:2], q[1][:2]
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
    if -tol <= t <= 1 + tol and -tol <= u <= 1 + tol:
        return np.array([x1 + t * (x2 - x1), y1 + t * (y2 - y1), p[0][2]])
    return None


def collect(
    model, classes: list[str], grids: bool, prefix_storey: bool = False
) -> list[tuple[str, tuple[float, float, float], str]]:
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up

    points = []
    if grids:
        for grid in model.by_type("IfcGrid"):
            matrix = up.get_local_placement(grid.ObjectPlacement)
            groups = [
                list(grid.UAxes or []),
                list(grid.VAxes or []),
                list(getattr(grid, "WAxes", None) or []),
            ]
            lines = [[(axis.AxisTag, axis_line(axis, matrix)) for axis in g] for g in groups]
            pairs = [(0, 1), (0, 2), (1, 2)]
            for i, j in pairs:
                for tag_a, line_a in lines[i]:
                    for tag_b, line_b in lines[j]:
                        hit = intersect(line_a, line_b)
                        if hit is not None:
                            points.append((f"{tag_a}/{tag_b}", tuple(hit), f"grid {grid.Name or ''}".strip()))
    for cls in classes:
        for element in model.by_type(cls):
            if element.ObjectPlacement is None:
                continue
            origin = up.get_local_placement(element.ObjectPlacement)[:3, 3]
            ident = getattr(element, "Tag", None) or element.Name or element.GlobalId
            if prefix_storey:
                container = ue.get_container(element)
                parent = ue.get_aggregate(element)
                while container is None and parent is not None:
                    container, parent = ue.get_container(parent), ue.get_aggregate(parent)
                if container is not None and container.Name:
                    ident = f"{container.Name}-{ident}"
            points.append((ident, tuple(origin), f"{element.is_a()} {element.Name or ''}".strip()))
    return points


def _get_pset(owner, *names: str) -> dict | None:
    """Property set by name, accepting the ePSet_/ePset_ spelling variants."""
    import ifcopenshell.util.element as ue

    psets = ue.get_psets(owner)
    for name in names:
        if psets.get(name):
            return psets[name]
    return None


def _ifc2x3_owners(model) -> list:
    return list(model.by_type("IfcProject")) + list(model.by_type("IfcSite"))


def _ifc2x3_map_conversion(model):
    """Helmert parameters from ePSet_MapConversion on IfcProject or IfcSite (IFC2X3)."""
    import ifcopenshell.util.geolocation as geo

    for owner in _ifc2x3_owners(model):
        mc = _get_pset(owner, "ePSet_MapConversion", "ePset_MapConversion")
        if not mc:
            continue
        xaa = mc.get("XAxisAbscissa", 0.0) or 0.0
        xao = mc.get("XAxisOrdinate", 0.0) or 0.0
        if not xaa and not xao:
            xaa, xao = 1.0, 0.0
        return geo.HelmertTransformation(
            float(mc.get("Eastings") or 0.0),
            float(mc.get("Northings") or 0.0),
            float(mc.get("OrthogonalHeight") or 0.0),
            float(xaa),
            float(xao),
            float(mc.get("Scale") or 1.0),
            1.0,
            1.0,
            1.0,
        )
    return None


def _unit_name_scale(text: str | None) -> float | None:
    """Metres per unit for an ePSet_ProjectedCRS.MapUnit label such as MILLIMETRE."""
    import ifcopenshell.util.unit as uu

    if not text:
        return None
    label = str(text).upper().replace("METER", "METRE").replace("_", " ").strip()
    if label.endswith("METRE"):
        prefix = label[: -len("METRE")].strip()
        return 1.0 if not prefix else uu.prefixes.get(prefix)
    return uu.si_conversions.get(label.lower()) if label.lower() in ("inch", "foot", "mile") else None


def _ifc2x3_map_unit(model) -> float | None:
    for owner in _ifc2x3_owners(model):
        crs = _get_pset(owner, "ePSet_ProjectedCRS", "ePset_ProjectedCRS")
        if crs and crs.get("MapUnit"):
            return _unit_name_scale(str(crs["MapUnit"]))
    return None


def map_conversion_scale(model) -> float:
    """IfcMapConversion.Scale (IFC4+) or ePSet_MapConversion.Scale (IFC2X3); 1.0 when not set."""

    if model.schema != "IFC2X3":
        conversions = model.by_type("IfcMapConversion")
        if conversions and conversions[0].Scale is not None:
            return float(conversions[0].Scale)
        return 1.0
    for owner in _ifc2x3_owners(model):
        mc = _get_pset(owner, "ePSet_MapConversion", "ePset_MapConversion")
        if mc and mc.get("Scale"):
            return float(mc["Scale"])
    return 1.0


def export(
    path: Path,
    classes: list[str],
    grids: bool,
    local: bool,
    trust_scale: bool = False,
    prefix_storey: bool = False,
) -> tuple[list[dict], bool]:
    import ifcopenshell
    import ifcopenshell.util.geolocation as geo
    import ifcopenshell.util.unit as uu

    model = ifcopenshell.open(str(path))
    length = uu.calculate_unit_scale(model)
    params = None if local else geo.get_helmert_transformation_parameters(model)
    if params is None and not local and model.schema == "IFC2X3":
        # IfcOpenShell only reads ePSet_MapConversion from IfcProject; the IFC2X3
        # georeferencing agreement also allows it on IfcSite.
        params = _ifc2x3_map_conversion(model)
    map_scale = length
    if params is not None:
        if model.schema == "IFC2X3":
            map_scale = _ifc2x3_map_unit(model) or length
        else:
            crs = model.by_type("IfcProjectedCRS")
            unit = getattr(crs[0], "MapUnit", None) if crs else None
            if unit is not None:
                map_scale = unit_to_si(unit)
        scale = map_conversion_scale(model)
        effective = scale * map_scale / length
        if abs(effective - 1.0) > 0.01:
            message = (
                f"map conversion Scale {scale:g} does not convert the project unit ({length:g} m) to the "
                f"map unit ({map_scale:g} m): points would land at {effective:g} x their distance from the "
                f"map origin; expected Scale {length / map_scale:g} (see the gis-bim skill)"
            )
            if not trust_scale:
                raise ValueError(message + "; fix the model or pass --trust-scale")
            print(f"warning: {message}", file=sys.stderr)
    rows = []
    for ident, (x, y, z), desc in collect(model, classes, grids, prefix_storey):
        if params is not None:
            if model.schema == "IFC2X3":
                # Mirror auto_xyz2enh, using the parameters resolved above.
                import numpy as np

                wcs = geo.get_wcs(model)
                if wcs is not None:
                    x, y, z = (np.linalg.inv(wcs) @ np.array((x, y, z, 1.0)))[:3]
                e, n, h = geo.xyz2enh(x, y, z, *params)  # map units
            else:
                e, n, h = geo.auto_xyz2enh(model, x, y, z)  # map units
            e, n, h = e * map_scale, n * map_scale, h * map_scale
        else:
            e, n, h = x * length, y * length, z * length
        if not rows:
            print(
                f"check: first point {ident} local ({x * length:.4f}, {y * length:.4f}, {z * length:.4f}) m"
                f" -> E {e:.4f} N {n:.4f} Z {h:.4f}",
                file=sys.stderr,
            )
        rows.append({"id": ident, "E": round(e, 4), "N": round(n, 4), "Z": round(h, 4), "desc": desc})
    return rows, params is not None


def point_checks(rows: list[dict], tolerance: float = 0.001) -> list[str]:
    """duplicate-id and coincident-point messages."""
    problems = []
    seen: dict[str, int] = {}
    for row in rows:
        seen[row["id"]] = seen.get(row["id"], 0) + 1
    for ident, n in seen.items():
        if n > 1:
            problems.append(f"duplicate-id: {ident} ({n} points)")
    cells: dict[tuple, list[dict]] = {}
    for row in rows:
        cell = tuple(round(row[c] / tolerance) for c in ("E", "N", "Z"))
        cells.setdefault(cell, []).append(row)
    for group in cells.values():
        if len(group) > 1:
            problems.append(
                f"coincident-point: {', '.join(r['id'] for r in group)} "
                f"at E {group[0]['E']} N {group[0]['N']}"
            )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path)
    parser.add_argument(
        "--class", dest="classes", action="append", default=[], help="IFC class to export (repeatable)"
    )
    parser.add_argument("--no-grids", action="store_true", help="do not export grid intersections")
    parser.add_argument("--local", action="store_true", help="write local engineering coordinates")
    parser.add_argument(
        "--trust-scale", action="store_true", help="export even when the map Scale does not match the units"
    )
    parser.add_argument(
        "--prefix-storey", action="store_true", help="prefix element ids with the storey name"
    )
    parser.add_argument(
        "--columns", default="id,E,N,Z,desc", help="output columns and order (default id,E,N,Z,desc)"
    )
    parser.add_argument(
        "--require-georef", action="store_true", help="exit 1 when the model has no map conversion"
    )
    parser.add_argument("--out", type=Path, help="CSV file (default stdout)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    columns = [c.strip() for c in args.columns.split(",") if c.strip()]
    if (
        len(set(columns)) != len(columns)
        or not {"id", "E", "N"} <= set(columns)
        or set(columns) - set(FIELDS)
    ):
        print(
            f"error: --columns takes each of {', '.join(FIELDS)} at most once, with id, E and N",
            file=sys.stderr,
        )
        return 2
    if not args.ifc.is_file():
        print(f"error: {args.ifc} not found", file=sys.stderr)
        return 2
    try:
        rows, georeferenced = export(
            args.ifc, args.classes, not args.no_grids, args.local, args.trust_scale, args.prefix_storey
        )
    except Exception as exc:  # unreadable IFC, unknown class, unsupported axis curve
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not georeferenced and not args.local:
        print("warning: no map conversion in the model; coordinates are local (m)", file=sys.stderr)
    if not rows:
        print("warning: no grid intersections or elements found", file=sys.stderr)
        return 1
    problems = point_checks(rows)
    for problem in problems:
        print(f"warning: {problem}", file=sys.stderr)
    if args.out:
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
        except OSError as exc:
            print(f"error: cannot write {args.out}: {exc}", file=sys.stderr)
            return 2
        print(f"{len(rows)} point(s) written to {args.out}", file=sys.stderr)
    else:
        writer = csv.DictWriter(sys.stdout, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    if args.require_georef and not georeferenced:
        return 1
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
