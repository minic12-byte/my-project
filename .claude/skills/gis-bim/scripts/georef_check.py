# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9"]
# ///
"""Read and compare the georeferencing of one or more IFC files.

Reports, per file: the coordinate operation of the model context (IfcMapConversion with
eastings, northings, orthogonal height, rotation of the x axis and scale; IFC 4.3
IfcMapConversionScaled also FactorX/Y/Z; IFC 4.3 IfcRigidOperation, a pure translation) and
its target CRS (IfcProjectedCRS or IfcGeographicCRS: name, geodetic and vertical datum, map
projection and zone, map unit, attached IfcWellKnownText); for IFC2X3 the
ePSet_MapConversion and ePSet_ProjectedCRS property sets; the IfcSite reference latitude,
longitude, elevation and placement origin; and the TrueNorth of the model context.

Findings (exit code 1), with the buildingSMART validation rule they mirror
(github.com/buildingSMART/ifc-gherkin-rules, features/rules/GRF):

  no-georef          no coordinate operation: the model cannot be placed on a map
  no-crs-code        the CRS Name is neither 'EPSG:n' nor 'WKT' (GRF006 in IFC 4.3). A name
                     given with --allow-crs-name is reported as a warning instead, because
                     the validation service still fails it
  no-crs-wkt         Name 'WKT' (or an IFC 4.3 CRS without EPSG code) without an attached
                     IfcWellKnownText (GRF006)
  crs-name-form      an EPSG code written in another form (URN, OGC URI, 'EPSG::n', two
                     codes in one Name, WKT text in Name), or IfcWellKnownText attached
                     while Name is not 'WKT' (GRF004 / GRF006): write 'EPSG:n' or 'WKT'
  unit-scale         IfcMapConversion.Scale does not convert the project length unit to
                     the map unit (GRF005): a mm model on a metre CRS needs 0.001. The
                     effective scale Scale x map unit / project unit must be 1 within
                     --unit-scale-tolerance (default 0.01)
  context-operations several model contexts that do not share one coordinate operation
                     (GRF001, IFC 4.3 implementer agreement)
  north-mismatch     the context TrueNorth and the map rotation disagree by more than
                     --north-tolerance degrees (default 5; grid and true north differ by
                     the meridian convergence, so small differences are normal)
  crs-mismatch / offset-mismatch / rotation-mismatch / scale-mismatch
                     files whose coordinate operations differ by more than the tolerances
                     (offsets in metres with each file's map unit; scales compared as
                     effective scales Scale x FactorX/Y/Z x map unit / project unit)
  site-mismatch      IfcSite placement origins (in metres) differ between files

Warnings (listed under "warnings", exit code unchanged): a schema other than IFC4X3_ADD2
for an IFC 4.3 file, a CRS name accepted only by --allow-crs-name, a geographic target CRS
(unit and scale checks skipped), and an IfcRigidOperation whose project unit differs from
the map unit (a rigid operation cannot scale).

Not checked here: whether an EPSG code exists and what its datums are (GRF004, GRF007:
run crs_probe.py), and the transformation of coordinates.

Examples::

    uv run scripts/georef_check.py arch.ifc str.ifc civil.ifc
    uv run scripts/georef_check.py site.ifc --offset-tolerance 0.005 --format json
    uv run scripts/georef_check.py a.ifc b.ifc --format issues > georef_issues.json

Exit codes: 0 consistent, 1 findings, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SOURCE = "civil/gis-bim"
EPSG = re.compile(r"^EPSG:\d+$")
EPSG_ANY = re.compile(r"EPSG(?::[\d.]*)?:+\d+|EPSG/[\d.]+/\d+", re.IGNORECASE)
WKT_IN_NAME = re.compile(r"\s*(PROJCS|PROJCRS|GEOGCS|GEOGCRS|COMPD_CS|COMPOUNDCRS|VERTCRS)\[", re.IGNORECASE)
RULE_IDS = {
    "no-crs-code": "GRF006",
    "no-crs-wkt": "GRF006",
    "crs-name-form": "GRF004/GRF006",
    "unit-scale": "GRF005",
    "context-operations": "GRF001",
}
SEVERITY = {"no-georef": "critical", "unit-scale": "critical", "offset-mismatch": "major"}


def dms(value) -> float | None:
    if not value:
        return None
    parts = list(value) + [0] * (4 - len(value))
    sign = -1 if any(p < 0 for p in parts) else 1
    d, m, s, micro = (abs(p) for p in parts[:4])
    return round(sign * (d + m / 60 + (s + micro / 1e6) / 3600), 8)


def named_unit_scale(unit) -> float | None:
    """Metres per unit of an IfcNamedUnit (SI with prefix, or conversion based)."""
    import ifcopenshell.util.unit as uu

    scale = 1.0
    while unit is not None and unit.is_a("IfcConversionBasedUnit"):
        factor = unit.ConversionFactor
        scale *= factor.ValueComponent.wrappedValue
        unit = factor.UnitComponent
    if unit is None or not unit.is_a("IfcSIUnit") or unit.Name != "METRE":
        return None
    return scale * uu.get_prefix_multiplier(unit.Prefix)


def unit_name_scale(text: str) -> float | None:
    """Metres per unit for an IFC2X3 ePSet_ProjectedCRS.MapUnit label such as MILLIMETRE."""
    import ifcopenshell.util.unit as uu

    label = text.upper().replace("METER", "METRE").replace("_", " ").strip()
    if label.endswith("METRE"):
        prefix = label[: -len("METRE")].strip()
        if not prefix:
            return 1.0
        return uu.prefixes.get(prefix)
    return uu.si_conversions.get(label.lower()) if label.lower() in ("inch", "foot", "mile") else None


def site_origin(site, scale: float) -> list[float] | None:
    """IfcSite placement origin in metres (in the model's engineering coordinates)."""
    import ifcopenshell.util.placement as up

    if site.ObjectPlacement is None:
        return None
    m = up.get_local_placement(site.ObjectPlacement)
    return [round(float(m[i][3]) * scale, 6) for i in range(3)]


def crs_name_problem(crs: dict | None, schema: str, allowed: set[str]) -> tuple[str, str] | None:
    """(rule, advice) when the CRS Name breaks the IFC rules, else None.

    IFC 4.x: Name holds exactly one code 'EPSG:n'; without an EPSG code it is 'WKT' and an
    IfcWellKnownText defines the CRS (IFC 4.3, GRF006). Two codes in one Name are not allowed.
    """
    if not crs:
        return None
    name = str(crs.get("name") or "").strip()
    wkt = bool(crs.get("wkt"))
    is_4x3 = schema.upper().startswith("IFC4X3")
    if EPSG.match(name):
        if wkt and is_4x3:
            return "crs-name-form", "IfcWellKnownText is attached, so Name must be 'WKT' (GRF006)"
        return None
    if name == "WKT":
        if is_4x3 and not wkt:
            return "no-crs-wkt", "Name 'WKT' needs an IfcWellKnownText that defines the CRS (GRF006)"
        if not is_4x3:
            return "crs-name-form", "'WKT' needs IfcWellKnownText, which exists only in IFC 4.3"
        return None
    codes = EPSG_ANY.findall(name)
    if len(codes) > 1 or (codes and re.search(r"[,+;]", name)):
        return "crs-name-form", "one code only: use the compound EPSG code, or 'WKT' with IfcWellKnownText"
    if codes:
        code = re.findall(r"\d+", codes[0])[-1]
        return (
            "crs-name-form",
            f"write the code as 'EPSG:{code}' (the validation service reads only that form)",
        )
    if WKT_IN_NAME.match(name):
        return "crs-name-form", "WKT text belongs in IfcWellKnownText; set Name to 'WKT'"
    if wkt:
        return "crs-name-form", "IfcWellKnownText is attached, so Name must be 'WKT' (GRF006)"
    if name in allowed:
        return "allowed", "accepted by --allow-crs-name; the validation service still fails it (GRF006)"
    if is_4x3:
        return "no-crs-code", "use 'EPSG:n', or Name 'WKT' with an IfcWellKnownText (GRF006)"
    return (
        "no-crs-code",
        "use 'EPSG:n'; a CRS without EPSG code needs IFC 4.3 (Name 'WKT' + IfcWellKnownText)",
    )


def context_rotation_deg(context) -> float | None:
    """Map rotation (degrees, counter-clockwise) implied by the context TrueNorth.

    TrueNorth is the direction of north in the model's x/y; a model whose x axis is turned by
    r counter-clockwise from the map easting has north at (sin r, cos r), so r = atan2(x, y).
    """
    north = getattr(context, "TrueNorth", None) if context is not None else None
    if north is None or not north.DirectionRatios:
        return None
    x, y = (list(north.DirectionRatios) + [0.0])[:2]
    return round(math.degrees(math.atan2(x, y)), 8)


def model_contexts(model) -> list:
    return [
        c
        for c in model.by_type("IfcGeometricRepresentationContext")
        if not c.is_a("IfcGeometricRepresentationSubContext")
    ]


def read_crs(crs, project_scale: float) -> dict:
    import ifcopenshell.util.unit as uu

    unit = getattr(crs, "MapUnit", None)
    geographic = crs.is_a("IfcGeographicCRS")
    texts = getattr(crs, "WellKnownText", None) or []
    return {
        "class": crs.is_a(),
        "name": crs.Name,
        "geodetic_datum": getattr(crs, "GeodeticDatum", None),
        "vertical_datum": getattr(crs, "VerticalDatum", None),
        "map_projection": getattr(crs, "MapProjection", None),
        "map_zone": getattr(crs, "MapZone", None),
        "wkt": bool(texts),
        "map_unit": (uu.get_full_unit_name(unit) if unit.is_a("IfcSIUnit") else unit.Name) if unit else None,
        "map_unit_in_metres": None if geographic else (named_unit_scale(unit) if unit else project_scale),
    }


def _get_pset(owner, *names: str) -> dict | None:
    """Property set by name, accepting the ePSet_/ePset_ spelling variants."""
    import ifcopenshell.util.element as ue

    psets = ue.get_psets(owner)
    for name in names:
        if psets.get(name):
            return psets[name]
    return None


def read(path: Path) -> dict:
    import ifcopenshell
    import ifcopenshell.util.unit as uu

    model = ifcopenshell.open(str(path))
    project_scale = uu.calculate_unit_scale(model)
    info = {
        "file": str(path),
        "schema": model.schema_identifier,
        "map_conversion": None,
        "crs": None,
        "site": None,
        "project_unit_in_metres": project_scale,
        "true_north_deg": None,
        "contexts": [],
    }
    if model.schema_identifier != "IFC2X3":
        contexts = model_contexts(model)
        info["contexts"] = [
            {
                "id": c.id(),
                "type": c.ContextType,
                "operations": sorted(op.id() for op in getattr(c, "HasCoordinateOperation", None) or []),
            }
            for c in contexts
        ]
        ops = [op for c in contexts for op in getattr(c, "HasCoordinateOperation", None) or []]
        if not ops:  # an operation whose source is not a model context (e.g. a projected CRS)
            ops = model.by_type("IfcCoordinateOperation")
        source = ops[0].SourceCRS if ops else None
        context = source if source is not None and source.is_a("IfcGeometricRepresentationContext") else None
        info["true_north_deg"] = context_rotation_deg(context or (contexts[0] if contexts else None))
        if ops:
            op = ops[0]
            if op.is_a("IfcMapConversion"):
                scale = op.Scale if op.Scale is not None else 1.0
                factors = [1.0, 1.0, 1.0]
                if op.is_a("IfcMapConversionScaled"):
                    factors = [op.FactorX, op.FactorY, op.FactorZ]
                mc = {
                    "kind": op.is_a(),
                    "eastings": op.Eastings,
                    "northings": op.Northings,
                    "height": op.OrthogonalHeight,
                    "rotation_deg": round(
                        math.degrees(math.atan2(op.XAxisOrdinate or 0.0, op.XAxisAbscissa or 1.0)), 8
                    ),
                    "scale": scale,
                    "scale_xyz": [scale * f for f in factors],
                }
            else:  # IfcRigidOperation (IFC 4.3): a translation only
                first, second = op.FirstCoordinate, op.SecondCoordinate
                mc = {
                    "kind": op.is_a(),
                    "eastings": first.wrappedValue if first is not None else None,
                    "northings": second.wrappedValue if second is not None else None,
                    "height": getattr(op, "Height", None),
                    "coordinate_type": first.is_a() if first is not None else None,
                    "rotation_deg": 0.0,
                    "scale": 1.0,
                    "scale_xyz": [1.0, 1.0, 1.0],
                }
            info["map_conversion"] = mc
            if op.TargetCRS is not None and op.TargetCRS.is_a("IfcCoordinateReferenceSystem"):
                info["crs"] = read_crs(op.TargetCRS, project_scale)
    else:
        for owner in model.by_type("IfcProject") + model.by_type("IfcSite"):
            mc = _get_pset(owner, "ePSet_MapConversion", "ePset_MapConversion")
            crs = _get_pset(owner, "ePSet_ProjectedCRS", "ePset_ProjectedCRS")
            if mc and info["map_conversion"] is None:
                info["map_conversion"] = {
                    "kind": "ePSet_MapConversion",
                    "eastings": mc.get("Eastings"),
                    "northings": mc.get("Northings"),
                    "height": mc.get("OrthogonalHeight"),
                    "rotation_deg": round(
                        math.degrees(math.atan2(mc.get("XAxisOrdinate", 0.0), mc.get("XAxisAbscissa", 1.0))),
                        8,
                    ),
                    "scale": mc.get("Scale", 1.0),
                    "scale_xyz": [mc.get("Scale", 1.0)] * 3,
                }
            if crs and info["crs"] is None:
                info["crs"] = {
                    "class": "ePSet_ProjectedCRS",
                    "name": crs.get("Name"),
                    "geodetic_datum": crs.get("GeodeticDatum"),
                    "vertical_datum": crs.get("VerticalDatum"),
                    "map_projection": crs.get("MapProjection"),
                    "map_zone": crs.get("MapZone"),
                    "wkt": False,
                    "map_unit": crs.get("MapUnit"),
                    "map_unit_in_metres": unit_name_scale(str(crs["MapUnit"]))
                    if crs.get("MapUnit")
                    else project_scale,
                }
    sites = model.by_type("IfcSite")
    if sites:
        s = sites[0]
        info["site"] = {
            "latitude": dms(s.RefLatitude),
            "longitude": dms(s.RefLongitude),
            "elevation": s.RefElevation,
            "origin_m": site_origin(s, project_scale),
        }
    mc, unit = info["map_conversion"], map_unit_scale(info)
    if mc is not None and unit and mc["kind"] != "IfcRigidOperation":
        # Scale x map unit / project unit: 1.0 when Scale converts project units to map units.
        ratio = unit / project_scale
        mc["effective_scale"] = round(float(mc["scale"] or 1.0) * ratio, 9)
        mc["effective_scale_xyz"] = [round(float(s) * ratio, 9) for s in mc["scale_xyz"]]
        mc["expected_scale"] = round(project_scale / unit, 9)
    return info


def map_unit_scale(info: dict) -> float | None:
    crs = info["crs"] or {}
    if "map_unit_in_metres" in crs:
        return crs["map_unit_in_metres"]
    return info.get("project_unit_in_metres")


def finding(rule: str, file: str, detail: str, files: list[str] | None = None) -> dict:
    out = {"rule": rule, "file": file, "detail": f"{file}: {detail}" if file else detail}
    if rule in RULE_IDS:
        out["rule_id"] = RULE_IDS[rule]
    out["files"] = files or [file]
    return out


def compare(
    infos: list[dict],
    offset_tol: float,
    angle_tol: float,
    scale_tol: float = 1e-6,
    allowed=(),
    unit_scale_tol: float = 0.01,
    north_tol: float = 5.0,
    warnings: list | None = None,
) -> list[dict]:
    findings: list[dict] = []
    warnings = warnings if warnings is not None else []
    for i in infos:
        f = i["file"]
        if i["schema"].upper().startswith("IFC4X3") and i["schema"].upper() != "IFC4X3_ADD2":
            warnings.append(
                finding("schema-version", f, f"{i['schema']} predates ISO 16739-1:2024; ask for IFC4X3_ADD2")
            )
        ops = {tuple(c["operations"]) for c in i.get("contexts", [])}
        is_4x3 = i["schema"].upper().startswith("IFC4X3")
        if is_4x3 and len(i.get("contexts", [])) > 1 and (len(ops) > 1 or any(len(o) > 1 for o in ops)):
            findings.append(
                finding(
                    "context-operations",
                    f,
                    f"{len(i['contexts'])} model contexts with different coordinate operations "
                    f"{sorted(ops)}; all must share one (or all have none)",
                )
            )
        mc = i["map_conversion"]
        if not mc:
            findings.append(finding("no-georef", f, "no IfcMapConversion or IfcRigidOperation"))
            continue
        problem = crs_name_problem(i["crs"], i["schema"], set(allowed))
        if problem and problem[0] == "allowed":
            warnings.append(finding("crs-name-allowed", f, f"{i['crs']['name']!r}: {problem[1]}"))
        elif problem:
            findings.append(
                finding(problem[0], f, f"CRS name {(i['crs'] or {}).get('name')!r}: {problem[1]}")
            )
        if (i["crs"] or {}).get("class") == "IfcGeographicCRS":
            warnings.append(
                finding("geographic-crs", f, "target is IfcGeographicCRS: unit and scale checks skipped")
            )
        if mc["kind"] == "IfcRigidOperation":
            unit = map_unit_scale(i)
            if unit and abs(unit / i["project_unit_in_metres"] - 1) > unit_scale_tol:
                warnings.append(
                    finding(
                        "rigid-units",
                        f,
                        f"IfcRigidOperation cannot scale, but the project unit is "
                        f"{i['project_unit_in_metres']} m and the map unit {unit} m",
                    )
                )
        effective = mc.get("effective_scale")
        if effective is not None and abs(effective - 1.0) > unit_scale_tol:
            findings.append(
                finding(
                    "unit-scale",
                    f,
                    f"Scale {mc['scale']} with project unit {i['project_unit_in_metres']} m and map unit "
                    f"{map_unit_scale(i)} m puts the model at {effective:g} x its size; "
                    f"expected Scale {mc['expected_scale']:g}",
                )
            )
        north = i.get("true_north_deg")
        if north is not None and abs((north - mc["rotation_deg"] + 180) % 360 - 180) > north_tol:
            findings.append(
                finding(
                    "north-mismatch",
                    f,
                    f"TrueNorth implies {north} deg, map conversion rotation {mc['rotation_deg']} deg",
                )
            )
    ref = next((i for i in infos if i["map_conversion"]), None)
    if ref is None:
        return findings
    for i in infos:
        if i is ref or not i["map_conversion"]:
            continue
        a, b = ref["map_conversion"], i["map_conversion"]
        pair = [ref["file"], i["file"]]
        if (ref["crs"] or {}).get("name") != (i["crs"] or {}).get("name"):
            findings.append(
                finding(
                    "crs-mismatch",
                    i["file"],
                    f"{(i['crs'] or {}).get('name')} vs {(ref['crs'] or {}).get('name')}",
                    pair,
                )
            )
        geographic = all((info.get("crs") or {}).get("class") == "IfcGeographicCRS" for info in (ref, i))
        if geographic:
            # Coordinates are degrees; convert to metres with the reference latitude so
            # --offset-tolerance (metres) is not applied to degrees.
            lat = (ref.get("site") or {}).get("latitude")
            lat_m = 111_320.0
            lon_m = lat_m * math.cos(math.radians(lat)) if lat is not None else lat_m
            deltas = [
                abs((a["eastings"] or 0.0) - (b["eastings"] or 0.0)) * lon_m,
                abs((a["northings"] or 0.0) - (b["northings"] or 0.0)) * lat_m,
                abs((a["height"] or 0.0) - (b["height"] or 0.0)),
            ]
            unit = " m (approx from degrees)"
        else:
            sa, sb = map_unit_scale(ref), map_unit_scale(i)
            if sa is None or sb is None:  # unknown or angular unit: compare as written
                sa = sb = 1.0
                unit = " (CRS units; unit not known)"
            else:
                unit = " m"
            deltas = [
                abs((a[k] or 0.0) * sa - (b[k] or 0.0) * sb) for k in ("eastings", "northings", "height")
            ]
        if max(deltas) > offset_tol:
            findings.append(
                finding("offset-mismatch", i["file"], f"differs by up to {max(deltas):.4f}{unit}", pair)
            )
        if abs((a["rotation_deg"] - b["rotation_deg"] + 180) % 360 - 180) > angle_tol:
            findings.append(
                finding(
                    "rotation-mismatch", i["file"], f"{b['rotation_deg']} vs {a['rotation_deg']} deg", pair
                )
            )
        sa_xyz = a.get("effective_scale_xyz") or a.get("scale_xyz") or [1.0] * 3
        sb_xyz = b.get("effective_scale_xyz") or b.get("scale_xyz") or [1.0] * 3
        if max(abs(x - y) for x, y in zip(sa_xyz, sb_xyz, strict=True)) > scale_tol:
            findings.append(finding("scale-mismatch", i["file"], f"{sb_xyz} vs {sa_xyz}", pair))
    sites = [i for i in infos if (i["site"] or {}).get("origin_m") is not None]
    for i in sites[1:]:
        a, b = sites[0]["site"]["origin_m"], i["site"]["origin_m"]
        delta = max(abs(x - y) for x, y in zip(a, b, strict=True))
        if delta > offset_tol:
            findings.append(
                finding(
                    "site-mismatch",
                    i["file"],
                    f"IfcSite origin {b} m vs {a} m ({sites[0]['file']})",
                    [sites[0]["file"], i["file"]],
                )
            )
    return findings


def to_issues(infos: list[dict], findings: list[dict]) -> dict:
    issues = []
    for n, f in enumerate(findings, start=1):
        names = [Path(p).name for p in f["files"]]
        key = hashlib.sha1("|".join(["georef", f["rule"], *names]).encode("utf-8")).hexdigest()[:12]
        rule = f["rule"] + (f" ({f['rule_id']})" if f.get("rule_id") else "")
        issues.append(
            {
                "id": f"GR-{n:04d}",
                "title": f"{rule}: {', '.join(names)}",
                "description": f["detail"],
                "category": "model-health",
                "severity": SEVERITY.get(f["rule"], "major" if f.get("rule_id") else "minor"),
                "status": "open",
                "location": None,
                "elements": [],
                "labels": ["georeferencing", f["rule"]],
                "assigned_to": None,
                "data": {"rule": f["rule"], "rule_id": f.get("rule_id"), "key": key},
            }
        )
    return {
        "schema": "bim-skills/issues@1",
        "source": SOURCE,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "models": [i["file"] for i in infos],
        "issues": issues,
    }


def fmt(value, unit: str = "") -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.6g}{unit}" if abs(value) < 1e4 else f"{value:,.3f}{unit}"
    return f"{value}{unit}"


def print_table(infos: list[dict], findings: list[dict], warnings: list[dict]) -> None:
    for i in infos:
        print(f"{i['file']} ({i['schema']}, project unit {fmt(i['project_unit_in_metres'], ' m')})")
        mc, crs, site = i["map_conversion"], i["crs"] or {}, i["site"] or {}
        if mc:
            print(f"  operation      {mc['kind']}")
            print(
                f"  origin         E {fmt(mc['eastings'])}  N {fmt(mc['northings'])}  H {fmt(mc['height'])}"
                "  (map units)"
            )
            print(f"  rotation       {fmt(mc['rotation_deg'], ' deg')} (x axis from easting, CCW)")
            scale = f"Scale {fmt(mc['scale'])}, X/Y/Z {', '.join(fmt(s) for s in mc['scale_xyz'])}"
            if "effective_scale" in mc:
                scale += (
                    f", effective {fmt(mc['effective_scale'])} (expected Scale {fmt(mc['expected_scale'])})"
                )
            print(f"  scale          {scale}")
        else:
            print("  operation      none")
        if crs:
            print(
                f"  CRS            {crs.get('name')} ({crs.get('class')}"
                f"{', WKT attached' if crs.get('wkt') else ''})"
            )
            print(
                f"  datums         geodetic {fmt(crs.get('geodetic_datum'))}, "
                f"vertical {fmt(crs.get('vertical_datum'))}"
            )
            print(
                f"  projection     {fmt(crs.get('map_projection'))}, zone {fmt(crs.get('map_zone'))}, "
                f"map unit {fmt(crs.get('map_unit'))} ({fmt(crs.get('map_unit_in_metres'), ' m')})"
            )
        if site:
            print(
                f"  IfcSite        lat {fmt(site.get('latitude'), ' deg')}, "
                f"long {fmt(site.get('longitude'), ' deg')}, "
                f"elev {fmt(site.get('elevation'))}, origin {site.get('origin_m')} m"
            )
        if i["true_north_deg"] is not None:
            print(f"  TrueNorth      implies a rotation of {fmt(i['true_north_deg'], ' deg')}")
    for w in warnings:
        print(f"warning [{w['rule']}] {w['detail']}")
    for f in findings:
        rid = f" ({f['rule_id']})" if f.get("rule_id") else ""
        print(f"[{f['rule']}{rid}] {f['detail']}")
    print(f"{len(findings)} finding(s), {len(warnings)} warning(s)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path, nargs="+")
    parser.add_argument("--offset-tolerance", type=float, default=0.001, help="in metres (default 0.001)")
    parser.add_argument("--angle-tolerance", type=float, default=0.0001, help="degrees (default 0.0001)")
    parser.add_argument("--scale-tolerance", type=float, default=1e-6, help="map scale (default 1e-6)")
    parser.add_argument(
        "--unit-scale-tolerance",
        type=float,
        default=0.01,
        help="allowed deviation of Scale x map unit / project unit from 1 (default 0.01)",
    )
    parser.add_argument(
        "--north-tolerance", type=float, default=5.0, help="TrueNorth vs rotation, degrees (default 5)"
    )
    parser.add_argument(
        "--allow-crs-name",
        action="append",
        default=[],
        metavar="NAME",
        help="CRS name reported as a warning, not a finding (repeatable); the validation service "
        "still requires 'EPSG:n' or 'WKT' + IfcWellKnownText",
    )
    parser.add_argument("--format", choices=["table", "json", "issues"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    missing = [p for p in args.ifc if not p.is_file()]
    if missing:
        print(f"error: not found: {', '.join(map(str, missing))}", file=sys.stderr)
        return 2
    try:
        infos = [read(p) for p in args.ifc]
    except Exception as exc:  # unreadable IFC
        print(f"error: {exc}", file=sys.stderr)
        return 2
    warnings: list[dict] = []
    findings = compare(
        infos,
        args.offset_tolerance,
        args.angle_tolerance,
        args.scale_tolerance,
        args.allow_crs_name,
        args.unit_scale_tolerance,
        args.north_tolerance,
        warnings,
    )
    if args.format != "table":
        for w in warnings:
            print(f"warning: [{w['rule']}] {w['detail']}", file=sys.stderr)
    if args.format == "json":
        print(json.dumps({"files": infos, "findings": findings, "warnings": warnings}, indent=2))
    elif args.format == "issues":
        print(json.dumps(to_issues(infos, findings), indent=2))
    else:
        print_table(infos, findings, warnings)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
