# /// script
# requires-python = ">=3.10"
# dependencies = ["pyproj>=3.6"]
# ///
"""Probe a CRS for georeferencing: is the code valid, and what are the grid factors at the site?

Give the CRS as 'EPSG:n', a WKT string, or a file holding WKT (what IfcWellKnownText holds).
Reports, as JSON or a table:

* the CRS: whether pyproj (with its copy of the EPSG dataset) knows it, its name, type
  (projected, geographic, compound, vertical), axis units, datum, and the parts of a
  compound CRS. A model's map conversion needs a projected CRS (or a compound one whose
  horizontal part is projected); IfcGeographicCRS is the class for a geographic one;
* with --origin E N [H]: latitude and longitude of the project origin, meridian convergence
  (angle from grid north to true north, degrees), point scale factor k, elevation factor
  R / (R + h) and the combined scale factor k x elevation factor, and the grid-to-ground
  difference in mm per km. h is the ellipsoidal height: H + --geoid-separation (when the
  separation is not given, H is used and a warning says so; a geoid of +-50 m changes the
  elevation factor by about 8 mm/km);
* with --site-lat/--site-lon (IfcSite RefLatitude/RefLongitude in decimal degrees): the
  distance between that point and the origin computed from the CRS;
* with --vertical EPSG:n: whether the code is a vertical CRS or datum (GRF004/GRF007 test
  the IfcProjectedCRS.VerticalDatum the same way);
* the transformation pyproj used and whether it is a ballpark one (metre-level).

Findings (exit code 1): crs-unknown (the code is not in the EPSG dataset: GRF004 fails),
crs-not-projected (geographic or vertical CRS used as a map CRS), vertical-not-vertical,
axis-unit (axes not in metres while --map-unit-m says otherwise), site-offset (IfcSite
location further than --site-tolerance metres from the origin).

Examples::

    uv run scripts/crs_probe.py EPSG:27700 --origin 530000 180000 45 --geoid-separation 47
    uv run scripts/crs_probe.py EPSG:25832 --origin 500000 5600000 --site-lat 50.55 --site-lon 9.0
    uv run scripts/crs_probe.py local_tm.wkt --origin 200000 300000 --format json

Exit codes: 0 no findings, 1 findings, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path


def gaussian_radius(lat_deg: float, a: float = 6378137.0, inv_f: float = 298.257222101) -> float:
    """Gaussian mean radius of curvature sqrt(M N) at a latitude (GRS80 by default)."""
    f = 1 / inv_f
    e2 = f * (2 - f)
    s2 = math.sin(math.radians(lat_deg)) ** 2
    m = a * (1 - e2) / (1 - e2 * s2) ** 1.5
    n = a / math.sqrt(1 - e2 * s2)
    return math.sqrt(m * n)


def elevation_factor(h: float, radius: float) -> float:
    """Factor that reduces a ground distance at ellipsoidal height h to the ellipsoid."""
    return radius / (radius + h)


def combined_factor(point_scale: float, elev: float) -> float:
    """Grid distance = ground distance x combined factor."""
    return point_scale * elev


def load_crs(text: str):
    from pyproj import CRS

    path = Path(text)
    if not text.upper().startswith("EPSG:") and path.is_file():
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "utf-16", "cp1252"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError(f"{path}: cannot decode")
    return CRS.from_user_input(text.strip())


def vertical_kind(code: str) -> dict:
    """Whether an 'EPSG:n' code is a vertical CRS or a vertical datum (CRS and datum codes overlap)."""
    from pyproj import CRS
    from pyproj.crs import Datum
    from pyproj.exceptions import CRSError

    number = code.split(":")[-1]
    out = {"name": None, "type": None, "is_vertical": False}
    for factory in (CRS.from_epsg, Datum.from_epsg):
        try:
            obj = factory(int(number))
        except (CRSError, ValueError):
            continue
        kind = obj.type_name
        vertical = obj.is_vertical if factory is CRS.from_epsg else "vertical" in kind.lower()
        if vertical:
            return {"name": obj.name, "type": kind, "is_vertical": True}
        if out["name"] is None:
            out = {"name": obj.name, "type": kind, "is_vertical": False}
    return out


def transformation_to_wgs84(crs) -> dict:
    """Best transformation pyproj has to WGS 84, and the better ones it lacks grids for."""
    import warnings

    from pyproj.transformer import TransformerGroup

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        group = TransformerGroup(crs, "EPSG:4326", always_xy=True)
    best = group.transformers[0] if group.transformers else None
    description = best.description if best else None
    return {
        "description": description,
        "accuracy_m": best.accuracy if best and best.accuracy and best.accuracy > 0 else None,
        "best_available": bool(group.best_available),
        "missing": [op.name for op in group.unavailable_operations],
        "ballpark": "ballpark" in (description or "").lower(),
    }


def describe(crs) -> dict:
    horizontal = next((s for s in crs.sub_crs_list if not s.is_vertical), crs) if crs.is_compound else crs
    return {
        "name": crs.name,
        "type": crs.type_name,
        "epsg": crs.to_epsg(),
        "projected": bool(horizontal.is_projected),
        "compound": bool(crs.is_compound),
        "parts": [s.name for s in crs.sub_crs_list],
        "datum": horizontal.datum.name if horizontal.datum else None,
        "ellipsoid": horizontal.ellipsoid.name if horizontal.ellipsoid else None,
        "axis_units": [a.unit_name for a in horizontal.axis_info],
        "axis_unit_m": horizontal.axis_info[0].unit_conversion_factor if horizontal.axis_info else None,
    }


def probe(args) -> dict:
    from pyproj import Proj, Transformer
    from pyproj.exceptions import CRSError

    result: dict = {"input": args.crs, "findings": [], "warnings": []}
    try:
        crs = load_crs(args.crs)
    except CRSError as exc:
        result["crs"] = None
        result["findings"].append({"rule": "crs-unknown", "detail": f"{args.crs}: {exc}"})
        return result
    info = describe(crs)
    result["crs"] = info
    if not info["projected"]:
        result["findings"].append(
            {
                "rule": "crs-not-projected",
                "detail": f"{info['name']} is {info['type']}: IfcMapConversion needs a projected CRS "
                "(use IfcGeographicCRS with IfcRigidOperation for a geographic one)",
            }
        )
    if args.map_unit_m and info["axis_unit_m"] and abs(info["axis_unit_m"] - args.map_unit_m) > 1e-9:
        result["findings"].append(
            {
                "rule": "axis-unit",
                "detail": f"CRS axes are in {info['axis_units'][0]} ({info['axis_unit_m']} m), "
                f"the IFC MapUnit is {args.map_unit_m} m",
            }
        )
    if args.vertical:
        result["vertical"] = vertical_kind(args.vertical)
        if not result["vertical"]["is_vertical"]:
            v = result["vertical"]
            result["findings"].append(
                {
                    "rule": "vertical-not-vertical",
                    "detail": f"{args.vertical} is {v.get('type') or 'unknown'} ({v.get('name')}), "
                    "not a vertical CRS or vertical datum",
                }
            )
    if args.origin and info["projected"]:
        e, n = args.origin[0], args.origin[1]
        height = args.origin[2] if len(args.origin) > 2 else 0.0
        horizontal = next((s for s in crs.sub_crs_list if not s.is_vertical), crs) if crs.is_compound else crs
        geographic = horizontal.geodetic_crs
        to_geo = Transformer.from_crs(horizontal, geographic, always_xy=True)
        lon, lat = to_geo.transform(e, n)
        factors = Proj(horizontal).get_factors(lon, lat)
        ell = horizontal.ellipsoid
        radius = gaussian_radius(lat, ell.semi_major_metre, ell.inverse_flattening)
        if args.geoid_separation is None:
            result["warnings"].append(
                "no --geoid-separation: H is used as ellipsoidal height (a 50 m geoid changes the "
                "elevation factor by about 8 mm/km)"
            )
        h = height + (args.geoid_separation or 0.0)
        elev = elevation_factor(h, radius)
        combined = combined_factor(factors.meridional_scale, elev)
        result["origin"] = {
            "easting": e,
            "northing": n,
            "height": height,
            "ellipsoidal_height": h,
            "latitude": round(lat, 9),
            "longitude": round(lon, 9),
            "meridian_convergence_deg": round(factors.meridian_convergence, 6),
            "point_scale_factor": round(factors.meridional_scale, 9),
            "elevation_factor": round(elev, 9),
            "combined_scale_factor": round(combined, 9),
            "grid_minus_ground_mm_per_km": round((combined - 1.0) * 1e6, 1),
        }
        result["transformation"] = transformation_to_wgs84(horizontal)
        t = result["transformation"]
        if t["ballpark"] or not t["best_available"]:
            result["warnings"].append(
                "pyproj lacks the grids for the best transformation"
                + (" and uses a ballpark one (metre-level)" if t["ballpark"] else "")
                + ": set PROJ_NETWORK=ON or install the grids (projsync) before trusting sub-metre results"
            )
        if args.site_lat is not None and args.site_lon is not None:
            to_grid = Transformer.from_crs(geographic, horizontal, always_xy=True)
            se, sn = to_grid.transform(args.site_lon, args.site_lat)
            dist = math.hypot(se - e, sn - n)
            result["site"] = {"easting": round(se, 3), "northing": round(sn, 3), "distance_m": round(dist, 3)}
            if dist > args.site_tolerance:
                result["findings"].append(
                    {
                        "rule": "site-offset",
                        "detail": f"IfcSite lat/long is {dist:.1f} m from the origin (tolerance "
                        f"{args.site_tolerance} m): one of the two is wrong",
                    }
                )
    elif args.origin:
        result["warnings"].append("origin ignored: the CRS is not projected")
    return result


def print_table(r: dict) -> None:
    c = r.get("crs")
    if c:
        print(f"CRS        {c['name']} ({c['type']}, EPSG {c['epsg'] or '-'})")
        if c["compound"]:
            print(f"parts      {' + '.join(c['parts'])}")
        print(f"datum      {c['datum']} on {c['ellipsoid']}; axes {', '.join(c['axis_units'])}")
    if "vertical" in r:
        v = r["vertical"]
        print(f"vertical   {v.get('name')} ({v.get('type')})")
    o = r.get("origin")
    if o:
        print(
            f"origin     E {o['easting']:,.3f}  N {o['northing']:,.3f}  H {o['height']:.3f} "
            f"(h {o['ellipsoidal_height']:.3f})"
        )
        print(f"lat/long   {o['latitude']:.8f}, {o['longitude']:.8f}")
        print(f"convergence {o['meridian_convergence_deg']:.6f} deg (PROJ sign convention)")
        print(f"scale      point {o['point_scale_factor']:.9f} x elevation {o['elevation_factor']:.9f}")
        print(
            f"           = combined {o['combined_scale_factor']:.9f} "
            f"({o['grid_minus_ground_mm_per_km']:+.1f} mm/km)"
        )
    if "site" in r:
        print(f"IfcSite    {r['site']['distance_m']:.3f} m from the origin")
    if "transformation" in r:
        t = r["transformation"]
        acc = f", accuracy {t['accuracy_m']} m" if t["accuracy_m"] else ""
        print(f"transform  {t['description']}{acc}")
    for w in r["warnings"]:
        print(f"warning: {w}")
    for f in r["findings"]:
        print(f"[{f['rule']}] {f['detail']}")
    print(f"{len(r['findings'])} finding(s)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("crs", help="EPSG:n, a WKT string, or a file with WKT")
    parser.add_argument(
        "--origin", type=float, nargs="+", metavar="E N [H]", help="project origin in the CRS"
    )
    parser.add_argument("--geoid-separation", type=float, help="geoid height N in metres (h = H + N)")
    parser.add_argument("--site-lat", type=float, help="IfcSite RefLatitude, decimal degrees")
    parser.add_argument("--site-lon", type=float, help="IfcSite RefLongitude, decimal degrees")
    parser.add_argument("--site-tolerance", type=float, default=100.0, help="metres (default 100)")
    parser.add_argument("--vertical", help="vertical CRS or datum code, e.g. EPSG:5701")
    parser.add_argument("--map-unit-m", type=float, help="metres per IfcProjectedCRS.MapUnit, to compare")
    parser.add_argument("--format", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.origin is not None and len(args.origin) not in (2, 3):
        print("error: --origin takes E N or E N H", file=sys.stderr)
        return 2
    try:
        r = probe(args)
    except ImportError:
        print("error: pyproj is not installed (run with uv run, which installs it)", file=sys.stderr)
        return 2
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(r, indent=2))
    else:
        print_table(r)
    return 1 if r["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
