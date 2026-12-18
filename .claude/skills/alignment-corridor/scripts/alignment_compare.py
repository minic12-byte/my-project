# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9"]
# ///
"""Compare an alignment in LandXML (the design) with the same alignment in an IFC 4.3 file.

Both alignments are evaluated from their business logic at the same distance along, every
--step metres and at every element end: LandXML Line, Curve and clothoid Spiral with the
ProfAlign profile (PVI, ParaCurve, UnsymParaCurve; CircCurve as a parabola), and IFC
IfcAlignmentHorizontal LINE, CIRCULARARC and CLOTHOID with IfcAlignmentVertical
CONSTANTGRADIENT, PARABOLICARC and CIRCULARARC. IFC coordinates are taken to the map with
the model's IfcMapConversion (Eastings, Northings, OrthogonalHeight, rotation, Scale and the
IFC 4.3 factors) unless --no-map-conversion; then both are converted to metres.

Findings (exit code 1):

  position    horizontal distance between the two points above --tolerance (m)
  direction   difference of the tangent bearing above --angle-tolerance (degrees)
  elevation   difference of the profile elevation above --z-tolerance (m)
  length      total horizontal lengths differ by more than --tolerance
  unsupported a segment type that is not evaluated (other spirals, vertical CLOTHOID): its
              samples are skipped and listed

The comparison is by distance along from each alignment's start, not by station label:
check the start stations (reported) separately. The representation curves of the IFC file
(IfcCompositeCurve, IfcGradientCurve) are not evaluated; ifc_alignment_info.py checks that
they match the business logic (ALB022/ALB023).

Examples::

    uv run scripts/alignment_compare.py road.xml road.ifc
    uv run scripts/alignment_compare.py road.xml road.ifc --alignment ML --step 5 --tolerance 0.005
    uv run scripts/alignment_compare.py road.xml road.ifc --output samples.csv --format issues

Exit codes: 0 the alignments agree, 1 findings, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

SOURCE = "civil/alignment-corridor"
LINEAR_UNITS = {
    "meter": 1.0,
    "millimeter": 0.001,
    "centimeter": 0.01,
    "kilometer": 1000.0,
    "foot": 0.3048,
    "usSurveyFoot": 1200 / 3937,
}


# --------------------------------------------------------------------------- shared geometry
def clothoid(x: float, y: float, d: float, k0: float, k1: float, length: float, s: float):
    """Point and direction (math angle, rad) at s along a segment whose curvature runs k0 -> k1."""

    def theta(u: float) -> float:
        return d + k0 * u + (k1 - k0) * u * u / (2 * length)

    if s <= 0:
        return x, y, d
    n = max(16, 2 * math.ceil(s / 0.5))
    h = s / n
    sx = sy = 0.0
    for i in range(n + 1):
        w = 1 if i in (0, n) else (4 if i % 2 else 2)
        t = theta(i * h)
        sx += w * math.cos(t)
        sy += w * math.sin(t)
    return x + sx * h / 3, y + sy * h / 3, theta(s)


def on_segment(seg: dict, s: float) -> tuple[float, float, float]:
    """Point and direction on a segment {type, x, y, dir, k0, k1, length} at distance s."""
    x, y, d, k0 = seg["x"], seg["y"], seg["dir"], seg["k0"]
    if seg["type"] == "line" or (seg["type"] == "arc" and not k0):
        return x + s * math.cos(d), y + s * math.sin(d), d
    if seg["type"] == "arc":
        d2 = d + s * k0
        return x + (math.sin(d2) - math.sin(d)) / k0, y - (math.cos(d2) - math.cos(d)) / k0, d2
    return clothoid(x, y, d, k0, seg["k1"], seg["length"], s)


def evaluate(segs: list[dict], s: float):
    for seg in segs:
        if seg["start"] - 1e-9 <= s <= seg["start"] + seg["length"] + 1e-9:
            if seg["type"] == "unsupported":
                return None
            return on_segment(seg, s - seg["start"])
    return None


# --------------------------------------------------------------------------- LandXML
def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def child(node, name: str):
    return next((c for c in node if local(c.tag) == name), None)


def lx_point(node, name: str):
    el = child(node, name)
    if el is None or len((el.text or "").split()) < 2:
        return None
    n, e = (float(v) for v in el.text.split()[:2])
    return e, n


def lx_curvature(value: str | None) -> float:
    if not value or value.strip().upper() in ("INF", "INFINITY"):
        return 0.0
    r = float(value)
    if math.isinf(r) or r == 0:  # some exporters write 0 for a tangent end
        return 0.0
    if r < 0:
        raise ValueError(f"spiral radius must not be negative, got {r}")
    return 1.0 / r


def read_landxml(path: Path, name: str | None) -> dict:
    root = ET.parse(path).getroot()
    if local(root.tag) != "LandXML":
        raise ValueError(f"{path}: root element is not LandXML")
    units = child(root, "Units")
    linear = next((u.get("linearUnit") for u in units), None) if units is not None else None
    mpu = LINEAR_UNITS.get(linear or "meter")
    if mpu is None:
        raise ValueError(f"{path}: linear unit {linear!r} not supported")
    if not linear:
        print(f"warning: {path}: no linearUnit declared; assuming metres", file=sys.stderr)
    found = [
        a for a in root.iter() if local(a.tag) == "Alignment" and (name is None or a.get("name") == name)
    ]
    if not found:
        raise ValueError(f"{path}: alignment {name or '(any)'} not found")
    al = found[0]
    segs, along, prev_dir = [], 0.0, None
    geom = child(al, "CoordGeom")
    for el in list(geom) if geom is not None else []:
        kind = local(el.tag)
        if kind not in ("Line", "Curve", "Spiral"):
            continue
        start, end = lx_point(el, "Start"), lx_point(el, "End")
        if start is None or end is None:
            raise ValueError(f"{path}: {kind} without Start or End")
        x, y = start[0] * mpu, start[1] * mpu
        if kind == "Line":
            length = math.dist(start, end) * mpu
            seg = {"type": "line", "dir": math.atan2(end[1] - start[1], end[0] - start[0]), "k0": 0.0}
        elif kind == "Curve":
            center = lx_point(el, "Center")
            pi = lx_point(el, "PI")
            ccw = (el.get("rot") or "ccw").lower() == "ccw"
            sign = 1 if ccw else -1
            if center is None and pi is not None:
                # LandXML 1.2 lets a curve be defined by Start + PI + End without Center.
                d1 = math.atan2(pi[1] - start[1], pi[0] - start[0])
                d2 = math.atan2(end[1] - pi[1], end[0] - pi[0])
                turn = abs((d2 - d1 + math.pi) % (2 * math.pi) - math.pi)
                if turn < 1e-12:
                    raise ValueError(f"{path}: Curve with PI but zero deflection at {start}")
                tangent = math.dist(start, pi)
                radius = float(el.get("radius") or tangent / math.tan(turn / 2))
                if radius <= 0:
                    raise ValueError(f"{path}: Curve with PI needs a positive radius")
                left = (-math.sin(d1), math.cos(d1))
                center = (start[0] + sign * radius * left[0], start[1] + sign * radius * left[1])
            if center is None:
                raise ValueError(f"{path}: Curve without Center or PI")
            radius = math.dist(center, start)
            a1 = math.atan2(start[1] - center[1], start[0] - center[0])
            a2 = math.atan2(end[1] - center[1], end[0] - center[0])
            sweep = (a2 - a1) % (2 * math.pi) if ccw else (a1 - a2) % (2 * math.pi)
            length = float(el.get("length") or radius * sweep) * mpu
            seg = {"type": "arc", "dir": a1 + sign * math.pi / 2, "k0": sign / (radius * mpu)}
        else:
            pi = lx_point(el, "PI")
            d0 = math.atan2(pi[1] - start[1], pi[0] - start[0]) if pi is not None else prev_dir
            sign = 1 if (el.get("rot") or "ccw").lower() == "ccw" else -1
            length = float(el.get("length") or 0) * mpu
            spi = (el.get("spiType") or "clothoid").lower()
            seg = {
                "type": "spiral" if spi == "clothoid" and d0 is not None else "unsupported",
                "dir": d0 or 0.0,
                "k0": sign * lx_curvature(el.get("radiusStart")) / mpu,
                "k1": sign * lx_curvature(el.get("radiusEnd")) / mpu,
                "what": f"LandXML Spiral {spi}",
            }
        seg.update(x=x, y=y, start=along, length=length)
        segs.append(seg)
        if seg["type"] != "unsupported":
            prev_dir = on_segment(seg, length)[2]
        along += length
    pvis = []
    prof = next((p for p in al.iter() if local(p.tag) == "ProfAlign"), None)
    for el in prof if prof is not None else []:
        kind = local(el.tag)
        if kind not in ("PVI", "ParaCurve", "UnsymParaCurve", "CircCurve") or not (el.text or "").split():
            continue
        sta, z = (float(v) * mpu for v in el.text.split()[:2])
        if kind == "UnsymParaCurve":
            l_in, l_out = float(el.get("lengthIn") or 0) * mpu, float(el.get("lengthOut") or 0) * mpu
        else:
            l_in = l_out = float(el.get("length") or 0) * mpu / 2 if kind != "PVI" else 0.0
        pvis.append({"station": sta, "z": z, "l_in": l_in, "l_out": l_out})
    return {
        "name": al.get("name"),
        "start_station_m": float(al.get("staStart", 0) or 0) * mpu,
        "segments": segs,
        "length": along,
        "pvis": pvis,
    }


def lx_z(pvis: list[dict], station: float) -> float | None:
    if len(pvis) < 2 or not pvis[0]["station"] - 1e-9 <= station <= pvis[-1]["station"] + 1e-9:
        return None
    grades = [(b["z"] - a["z"]) / (b["station"] - a["station"]) for a, b in zip(pvis, pvis[1:], strict=False)]
    for i in range(1, len(pvis) - 1):
        v, g1, g2 = pvis[i], grades[i - 1], grades[i]
        l1, l2 = v["l_in"], v["l_out"]
        if l1 <= 0 or l2 <= 0 or not v["station"] - l1 <= station <= v["station"] + l2:
            continue
        e = (g2 - g1) * l1 * l2 / (2 * (l1 + l2))
        if station <= v["station"]:
            x = station - (v["station"] - l1)
            return v["z"] - g1 * l1 + g1 * x + e * (x / l1) ** 2
        x = v["station"] + l2 - station
        return v["z"] + g2 * l2 - g2 * x + e * (x / l2) ** 2
    for i, g in enumerate(grades):
        if pvis[i]["station"] <= station <= pvis[i + 1]["station"]:
            return pvis[i]["z"] + g * (station - pvis[i]["station"])
    return None


# --------------------------------------------------------------------------- IFC
def nested(obj, ifc_class: str) -> list:
    return [
        o for rel in getattr(obj, "IsNestedBy", None) or [] for o in rel.RelatedObjects if o.is_a(ifc_class)
    ]


def read_ifc(path: Path, name: str | None, use_map: bool) -> dict:
    import ifcopenshell
    import ifcopenshell.util.unit as uu

    model = ifcopenshell.open(str(path))
    if not model.schema_identifier.upper().startswith("IFC4X3"):
        raise ValueError(f"{path}: {model.schema_identifier} has no alignments (needs IFC4X3)")
    ls = uu.calculate_unit_scale(model, "LENGTHUNIT")
    angle = uu.calculate_unit_scale(model, "PLANEANGLEUNIT")
    found = [
        a
        for a in model.by_type("IfcAlignment")
        if nested(a, "IfcAlignmentHorizontal") and (name is None or name in (a.Name, a.GlobalId))
    ]
    if not found:
        raise ValueError(f"{path}: no alignment {name or ''} with a horizontal layout".replace("  ", " "))
    al = found[0]
    segs, along = [], 0.0
    for s in nested(nested(al, "IfcAlignmentHorizontal")[0], "IfcAlignmentSegment"):
        p = s.DesignParameters
        if p is None:
            continue
        r1 = (p.StartRadiusOfCurvature or 0.0) * ls
        r2 = (p.EndRadiusOfCurvature or 0.0) * ls
        kind = {"LINE": "line", "CIRCULARARC": "arc", "CLOTHOID": "spiral"}.get(
            p.PredefinedType, "unsupported"
        )
        pt = p.StartPoint.Coordinates
        length = p.SegmentLength * ls
        segs.append(
            {
                "type": kind,
                "x": pt[0] * ls,
                "y": pt[1] * ls,
                "dir": p.StartDirection * angle,
                "k0": 1 / r1 if r1 else 0.0,
                "k1": 1 / r2 if r2 else 0.0,
                "length": length,
                "start": along,
                "what": f"IFC {p.PredefinedType}",
            }
        )
        along += length
    verticals = nested(al, "IfcAlignmentVertical")
    if not verticals:
        child_als = [
            o for rel in al.IsDecomposedBy or [] for o in rel.RelatedObjects if o.is_a("IfcAlignment")
        ]
        verticals = [v for c in child_als for v in nested(c, "IfcAlignmentVertical")]
    vsegs = []
    for s in nested(verticals[0], "IfcAlignmentSegment") if verticals else []:
        p = s.DesignParameters
        if p is not None:
            vsegs.append(
                {
                    "type": p.PredefinedType,
                    "start": p.StartDistAlong * ls,
                    "length": p.HorizontalLength * ls,
                    "h": p.StartHeight * ls,
                    "g1": p.StartGradient,
                    "g2": p.EndGradient,
                }
            )
    transform = {
        "e": 0.0,
        "n": 0.0,
        "h": 0.0,
        "rot": 0.0,
        "fx": 1.0,
        "fy": 1.0,
        "fz": 1.0,
        "map_m": ls,
        "used": False,
    }
    ops = model.by_type("IfcMapConversion") if use_map else []
    if ops:
        op = ops[0]
        scale = op.Scale if op.Scale is not None else 1.0
        factors = (
            (op.FactorX, op.FactorY, op.FactorZ) if op.is_a("IfcMapConversionScaled") else (1.0, 1.0, 1.0)
        )
        unit = getattr(op.TargetCRS, "MapUnit", None)
        if unit is None:  # no MapUnit: the project length unit
            map_m = ls
        elif unit.is_a("IfcSIUnit"):
            map_m = uu.get_prefix_multiplier(unit.Prefix)
        else:  # conversion based (e.g. US survey foot), assumed to be defined on the metre
            map_m = unit.ConversionFactor.ValueComponent.wrappedValue
        transform = {
            "e": op.Eastings * map_m,
            "n": op.Northings * map_m,
            "h": (op.OrthogonalHeight or 0.0) * map_m,
            "rot": math.atan2(op.XAxisOrdinate or 0.0, op.XAxisAbscissa or 1.0),
            "fx": scale * factors[0] * map_m / ls,
            "fy": scale * factors[1] * map_m / ls,
            "fz": scale * factors[2] * map_m / ls,
            "used": True,
        }
    return {
        "name": al.Name or al.GlobalId,
        "segments": segs,
        "length": along,
        "vertical": vsegs,
        "map": transform,
    }


def ifc_z(vsegs: list[dict], s: float) -> float | None | str:
    for v in vsegs:
        u = s - v["start"]
        if -1e-9 <= u <= v["length"] + 1e-9 and (v["length"] > 0 or abs(u) < 1e-9):
            g1, g2, length = v["g1"], v["g2"], v["length"]
            if v["type"] == "CONSTANTGRADIENT":
                return v["h"] + g1 * u
            if v["type"] == "PARABOLICARC":
                return v["h"] + g1 * u + (g2 - g1) * u * u / (2 * length)
            if v["type"] == "CIRCULARARC":
                a1, a2 = math.atan(g1), math.atan(g2)
                if math.isclose(math.sin(a2), math.sin(a1)):
                    return v["h"] + g1 * u
                radius = length / (math.sin(a2) - math.sin(a1))
                st = math.sin(a1) + u / radius
                return v["h"] + radius * (math.cos(a1) - math.sqrt(max(0.0, 1 - st * st)))
            return "unsupported"
    return None


def to_map(t: dict, x: float, y: float, d: float):
    """Engineering (m) -> map (m): scale per axis, rotate counter-clockwise, translate."""
    xs, ys = x * t["fx"], y * t["fy"]
    c, s = math.cos(t["rot"]), math.sin(t["rot"])
    return t["e"] + c * xs - s * ys, t["n"] + s * xs + c * ys, d + t["rot"]


# --------------------------------------------------------------------------- compare
def compare(lx: dict, ifc: dict, step: float, tol: dict) -> dict:
    total = min(lx["length"], ifc["length"])
    stations = {0.0, total}
    stations |= {round(i * step, 9) for i in range(int(total // step) + 1)}
    stations |= {s["start"] for s in lx["segments"] + ifc["segments"] if s["start"] <= total}
    samples, findings, skipped = [], [], set()
    worst = {"position": (0.0, None), "direction": (0.0, None), "elevation": (0.0, None)}
    for s in sorted(stations):
        a, b = evaluate(lx["segments"], s), evaluate(ifc["segments"], s)
        if a is None or b is None:
            for segs in (lx["segments"], ifc["segments"]):
                for seg in segs:
                    if seg["type"] == "unsupported" and seg["start"] <= s <= seg["start"] + seg["length"]:
                        skipped.add(seg["what"])
            continue
        be, bn, bd = to_map(ifc["map"], *b)
        dxy = math.hypot(a[0] - be, a[1] - bn)
        ddir = math.degrees(abs((a[2] - bd + math.pi) % (2 * math.pi) - math.pi))
        za = lx_z(lx["pvis"], lx["start_station_m"] + s) if lx["pvis"] else None
        zb = ifc_z(ifc["vertical"], s) if ifc["vertical"] else None
        if zb == "unsupported":
            skipped.add("IFC vertical CLOTHOID or other")
            zb = None
        if zb is not None:
            zb = ifc["map"]["h"] + zb * ifc["map"]["fz"]
        dz = abs(za - zb) if za is not None and zb is not None else None
        samples.append(
            {
                "distance_m": round(s, 4),
                "landxml_e": round(a[0], 4),
                "landxml_n": round(a[1], 4),
                "ifc_e": round(be, 4),
                "ifc_n": round(bn, 4),
                "d_xy_m": round(dxy, 4),
                "d_dir_deg": round(ddir, 5),
                "landxml_z": None if za is None else round(za, 4),
                "ifc_z": None if zb is None else round(zb, 4),
                "d_z_m": None if dz is None else round(dz, 4),
            }
        )
        for key, value in (("position", dxy), ("direction", ddir), ("elevation", dz)):
            if value is not None and value > worst[key][0]:
                worst[key] = (value, s)
    limits = {"position": (tol["xy"], "m"), "direction": (tol["angle"], "deg"), "elevation": (tol["z"], "m")}
    for key, (value, at) in worst.items():
        if at is not None and value > limits[key][0]:
            column = {"position": "d_xy_m", "direction": "d_dir_deg", "elevation": "d_z_m"}[key]
            n = sum(1 for r in samples if (r[column] or 0) > limits[key][0])
            findings.append(
                {
                    "rule": key,
                    "detail": f"{n} sample(s) over {limits[key][0]} {limits[key][1]}; largest {value:.4f} "
                    f"{limits[key][1]} at {at:.3f} m along",
                }
            )
    if bool(lx["pvis"]) != bool(ifc["vertical"]):
        missing = "IFC" if lx["pvis"] else "LandXML"
        findings.append(
            {
                "rule": "no-profile",
                "detail": f"elevation not compared: {missing} has no vertical profile "
                "(or the profile has no PVIs)",
            }
        )
    if abs(lx["length"] - ifc["length"]) > tol["xy"]:
        findings.append(
            {
                "rule": "length",
                "detail": f"LandXML {lx['length']:.4f} m, IFC {ifc['length']:.4f} m "
                f"(difference {lx['length'] - ifc['length']:+.4f} m)",
            }
        )
    for what in sorted(skipped):
        findings.append({"rule": "unsupported", "detail": f"{what} segments not evaluated; samples skipped"})
    return {
        "landxml": {
            "name": lx["name"],
            "length_m": round(lx["length"], 4),
            "start_station_m": lx["start_station_m"],
        },
        "ifc": {
            "name": ifc["name"],
            "length_m": round(ifc["length"], 4),
            "map_conversion": ifc["map"]["used"],
        },
        "samples_compared": len(samples),
        "max": {k: (round(v, 5), at) for k, (v, at) in worst.items()},
        "findings": findings,
        "samples": samples,
    }


def to_issues(r: dict, files: list[str]) -> dict:
    issues = []
    for n, f in enumerate(r["findings"], start=1):
        key = hashlib.sha1(
            "|".join(
                [
                    "alignment-compare",
                    f["rule"],
                    r["landxml"]["name"] or "",
                    r["ifc"]["name"] or "",
                    f["detail"],
                ]
            ).encode()
        ).hexdigest()[:12]
        issues.append(
            {
                "id": f"AC-{n:04d}",
                "title": f"{f['rule']}: {r['landxml']['name']} (LandXML) vs {r['ifc']['name']} (IFC)",
                "description": f["detail"],
                "category": "geometry",
                "severity": "minor" if f["rule"] == "unsupported" else "major",
                "status": "open",
                "location": None,
                "elements": [],
                "labels": ["alignment", f["rule"]],
                "assigned_to": None,
                "data": {"rule": f["rule"], "key": key},
            }
        )
    return {
        "schema": "bim-skills/issues@1",
        "source": SOURCE,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "models": files,
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("landxml", type=Path)
    parser.add_argument("ifc", type=Path)
    parser.add_argument("--alignment", help="LandXML alignment name (default: the first)")
    parser.add_argument("--ifc-alignment", help="IFC alignment Name or GlobalId (default: the first)")
    parser.add_argument("--step", type=float, default=10.0, help="sample spacing in metres (default 10)")
    parser.add_argument("--tolerance", type=float, default=0.01, help="position and length, metres (0.01)")
    parser.add_argument("--angle-tolerance", type=float, default=0.01, help="bearing, degrees (0.01)")
    parser.add_argument("--z-tolerance", type=float, default=0.01, help="elevation, metres (0.01)")
    parser.add_argument(
        "--no-map-conversion", action="store_true", help="compare IFC engineering coordinates"
    )
    parser.add_argument("--output", type=Path, help="CSV of every sample")
    parser.add_argument("--format", choices=["table", "json", "issues"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.step <= 0:
        print("error: --step must be positive", file=sys.stderr)
        return 2
    for p in (args.landxml, args.ifc):
        if not p.is_file():
            print(f"error: {p} not found", file=sys.stderr)
            return 2
    try:
        lx = read_landxml(args.landxml, args.alignment)
    except (ValueError, ET.ParseError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        ifc = read_ifc(args.ifc, args.ifc_alignment, not args.no_map_conversion)
    except Exception as exc:  # unreadable IFC or no usable alignment
        print(f"error: {exc}", file=sys.stderr)
        return 2
    tol = {"xy": args.tolerance, "angle": args.angle_tolerance, "z": args.z_tolerance}
    r = compare(lx, ifc, args.step, tol)
    if not r["samples_compared"]:
        print("warning: no sample could be compared", file=sys.stderr)
    if not ifc["map"]["used"] and not args.no_map_conversion:
        print(
            "warning: the IFC has no IfcMapConversion: engineering coordinates are compared", file=sys.stderr
        )
    if args.output:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=list(r["samples"][0]) if r["samples"] else ["distance_m"])
                w.writeheader()
                w.writerows(r["samples"])
        except OSError as exc:
            print(f"error: cannot write {args.output}: {exc}", file=sys.stderr)
            return 2
    if args.format == "json":
        print(json.dumps(r, indent=2))
    elif args.format == "issues":
        print(json.dumps(to_issues(r, [str(args.landxml), str(args.ifc)]), indent=2))
    else:
        lxi, ifi = r["landxml"], r["ifc"]
        print(f"LandXML {lxi['name']}: {lxi['length_m']} m, start station {lxi['start_station_m']} m")
        used = "applied" if ifi["map_conversion"] else "none"
        print(f"IFC     {ifi['name']}: {ifi['length_m']} m, map conversion {used}")
        print(f"{r['samples_compared']} samples every {args.step} m and at element ends")
        for k, (v, at) in r["max"].items():
            where = f" at {at:.3f} m" if at is not None else ""
            print(f"  max {k:<9} {v}{' deg' if k == 'direction' else ' m'}{where}")
        for f in r["findings"]:
            print(f"[{f['rule']}] {f['detail']}")
        print(f"{len(r['findings'])} finding(s)")
    return 1 if r["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
