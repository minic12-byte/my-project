# /// script
# requires-python = ">=3.10"
# ///
"""Check LandXML alignments: horizontal continuity, tangency, radii, grades and K-values.

For each alignment it lists the elements (Line, Curve, Spiral) with start station, length
and radius, the vertical profile (PVI, ParaCurve, UnsymParaCurve, CircCurve) with grades
and K-values, and flags:

  gap            an element does not start where the previous one ends
  missing-point  an element without Start or End
  tangency       the direction changes at a joint (not tangent), unless --allow-kinks
  spiral-closure a clothoid Spiral integrated from its start does not reach its End point
                 (wrong rot, radiusStart/radiusEnd, length or start direction)
  min-radius     a curve radius below --min-radius
  no-length      an element without a length attribute; for a curve the length R x delta
                 is computed from Start, End and Center (or PI), otherwise it counts as 0
                 and every later station is wrong
  length-sum     the alignment length differs from the sum of its elements
  sta-equation   a station equation without staInternal (cannot be applied)
  max-grade      a profile grade steeper than --max-grade (percent)
  min-k-crest    a crest vertical curve with K = L / |g2 - g1| below --min-k-crest
  min-k-sag      a sag vertical curve with K below --min-k-sag
  curve-overlap  two vertical curves overlap (lengthOut of one plus lengthIn of the next,
                 half lengths for symmetrical curves, exceed the PVI spacing)
  short-spiral   a Spiral shorter than --min-spiral-length
  max-superelevation
                 a Superelevation FullSuperelev (percent) above --max-superelevation
  short-runoff   superelevation run-off (BeginRunoffSta to the first FullSuperSta) shorter
                 than --min-runoff

Crossfall of the typical sections (CrossSects) is not checked.

Lengths, stations and K are reported in the file's linear unit (Units/linearUnit), as
stations are read and quoted that way; "metres_per_unit" and the "*_m" fields give SI
values. K is the curve length per 1 % change of grade (m/% for metric files, ft/% for
imperial); criteria (--min-radius, --min-k-*, ...) are given in the file's unit.
Station equations (StaEquation with staInternal) are applied to the reported stations,
horizontal and vertical (profile stations are taken as internal stations).
Directions come from the element points: Line Start->End; Curve Start->PI and PI->End when
PI is given, otherwise from the centre. A clothoid Spiral (spiType missing or "clothoid") is
integrated from its start direction (Start->PI, else the end of the previous element), so
its end direction and closure are checked. Joints after other spiral types (bloss, cubic
parabola, sine, ...) cannot be checked; they are counted as "unchecked_joints".
LandXML points are "northing easting"; the checks work in that order (a mirrored plane,
which flips the sense of rot="cw"/"ccw" for curves given by their centre). Standard
library only.

Examples::

    uv run scripts/landxml_alignment.py road.xml
    uv run scripts/landxml_alignment.py road.xml --min-radius 250 --tolerance 0.005 --format json
    uv run scripts/landxml_alignment.py road.xml --max-grade 6 --min-k-crest 30 --min-k-sag 20
    uv run scripts/landxml_alignment.py road.xml --min-spiral-length 60 --max-superelevation 7 --min-runoff 40
    uv run scripts/landxml_alignment.py road.xml --min-radius 250 --format issues > alignment_issues.json

Exit codes: 0 no findings, 1 findings, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def child(node: ET.Element, name: str) -> ET.Element | None:
    return next((c for c in node if local(c.tag) == name), None)


def point(node: ET.Element, name: str) -> tuple[float, float] | None:
    el = child(node, name)
    if el is None or not (el.text or "").split():
        return None
    a, b = (float(v) for v in el.text.split()[:2])
    return a, b


def heading(p: tuple[float, float], q: tuple[float, float]) -> float:
    return math.atan2(q[1] - p[1], q[0] - p[0])


def turn(a: float, b: float) -> float:
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


SOURCE = "civil/alignment-corridor"
# LandXML 1.2 linearUnit values -> metres per unit
LINEAR_UNITS = {
    "meter": 1.0,
    "millimeter": 0.001,
    "centimeter": 0.01,
    "kilometer": 1000.0,
    "foot": 0.3048,
    "usSurveyFoot": 1200 / 3937,
    "inch": 0.0254,
    "mile": 1609.344,
}


def units(root: ET.Element) -> dict:
    """Linear and area units declared in the LandXML Units element."""
    node = child(root, "Units")
    for system in list(node) if node is not None else []:
        linear = system.get("linearUnit")
        return {
            "system": local(system.tag),
            "linear": linear,
            "area": system.get("areaUnit"),
            "volume": system.get("volumeUnit"),
            "angular": system.get("angularUnit"),
            "metres_per_unit": LINEAR_UNITS.get(linear or ""),
        }
    return {
        "system": None,
        "linear": None,
        "area": None,
        "volume": None,
        "angular": None,
        "metres_per_unit": None,
    }


def curvature(value: str | None) -> float:
    """1 / radius; a missing, INF or 0 radius is a tangent (0).

    Some exporters write radius="0" for the tangent end of a spiral; treat it like INF
    instead of dividing by zero. A negative radius is an input error.
    """
    if not value or value.strip().upper() in ("INF", "INFINITY"):
        return 0.0
    radius = float(value)
    if math.isinf(radius) or radius == 0:
        return 0.0
    if radius < 0:
        raise ValueError(f"spiral radius must not be negative, got {radius}")
    return 1.0 / radius


def spiral_end(start, dir0: float, k0: float, k1: float, length: float, sign: int):
    """End point and direction of a clothoid in the (northing, easting) plane (Simpson's rule).

    Directions here are azimuths (clockwise from north), so a left (ccw) spiral has sign -1.
    """

    def theta(u: float) -> float:
        return dir0 + sign * (k0 * u + (k1 - k0) * u * u / (2 * length))

    n = max(16, 2 * math.ceil(length / 1.0))
    h = length / n
    sx = sy = 0.0
    for i in range(n + 1):
        w = 1 if i in (0, n) else (4 if i % 2 else 2)
        t = theta(i * h)
        sx += w * math.cos(t)
        sy += w * math.sin(t)
    return (start[0] + sx * h / 3, start[1] + sy * h / 3), theta(length)


def curve_length(el: ET.Element, start, end) -> float | None:
    """Arc length R x delta from Center (or PI) when the length attribute is missing."""
    center, pi = point(el, "Center"), point(el, "PI")
    radius = float(el.get("radius")) if el.get("radius") else None
    if center is not None and start is not None and end is not None:
        radius = radius or math.dist(center, start)
        a1, a2 = heading(center, start), heading(center, end)
        ccw = (el.get("rot") or "ccw").lower() == "ccw"
        # Mirrored (northing, easting) plane: a counter-clockwise curve turns clockwise here.
        delta = (a1 - a2) % (2 * math.pi) if ccw else (a2 - a1) % (2 * math.pi)
        return radius * delta
    if radius and pi is not None and start is not None and end is not None:
        return radius * turn(heading(start, pi), heading(pi, end))
    return None


def station_map(al: ET.Element, findings: list, name: str):
    """Return a function internal station -> displayed station (station equations)."""
    eqs = []
    for eq in (c for c in al if local(c.tag) == "StaEquation"):
        if eq.get("staInternal") is None or eq.get("staAhead") is None:
            findings.append(
                {
                    "rule": "sta-equation",
                    "detail": f"{name}: StaEquation without staInternal/staAhead is not applied",
                }
            )
            continue
        eqs.append((float(eq.get("staInternal")), float(eq.get("staAhead"))))
    eqs.sort()

    def display(internal: float) -> float:
        out = internal
        for at, ahead in eqs:
            if internal >= at:
                out = ahead + internal - at
        return out

    return display


VERTICAL = ("PVI", "ParaCurve", "UnsymParaCurve", "CircCurve")


def check_superelevation(al: ET.Element, name: str, crit: dict, display, findings: list) -> list[dict]:
    """Superelevation blocks: full rate (percent) and run-off length, checked against criteria."""
    out = []
    for se in (e for e in al.iter() if local(e.tag) == "Superelevation"):

        def first_value(tag: str, node: ET.Element = se) -> float | None:
            el = next((c for c in node if local(c.tag) == tag and (c.text or "").strip()), None)
            return float(el.text.split()[0]) if el is not None else None

        rate = first_value("FullSuperelev")
        begin, full = first_value("BeginRunoffSta"), first_value("FullSuperSta")
        runoff = full - begin if begin is not None and full is not None else None
        at = display(float(se.get("staStart") or (begin if begin is not None else 0.0)))
        out.append({"station": round(at, 4), "full_superelevation_percent": rate, "runoff_length": runoff})
        if (
            rate is not None
            and crit.get("max_superelevation") is not None
            and abs(rate) > crit["max_superelevation"]
        ):
            findings.append(
                {
                    "rule": "max-superelevation",
                    "detail": f"{name} at sta {at:.3f}: {rate} % > {crit['max_superelevation']} %",
                }
            )
        if runoff is not None and crit.get("min_runoff") is not None and runoff < crit["min_runoff"]:
            findings.append(
                {
                    "rule": "short-runoff",
                    "detail": f"{name} at sta {at:.3f}: run-off {runoff:.3f} < {crit['min_runoff']}",
                }
            )
    return out


def check_profile(al: ET.Element, name: str, crit: dict, findings: list, display=lambda s: s) -> list[dict]:
    profiles = []
    for prof in (e for e in al.iter() if local(e.tag) == "ProfAlign"):
        pvis = []
        for el in prof:
            kind = local(el.tag)
            if kind not in VERTICAL or not (el.text or "").split():
                continue
            sta, z = (float(v) for v in el.text.split()[:2])
            if kind == "UnsymParaCurve":
                l_in, l_out = float(el.get("lengthIn") or 0), float(el.get("lengthOut") or 0)
            else:
                l_in = l_out = float(el.get("length") or 0) / 2
            pvis.append(
                {
                    "type": kind,
                    "station": sta,
                    "elevation": z,
                    "length": l_in + l_out,
                    "l_in": l_in,
                    "l_out": l_out,
                }
            )
        pname = f"{name}/{prof.get('name') or 'profile'}"
        grades = []
        for a, b in zip(pvis, pvis[1:], strict=False):
            run = b["station"] - a["station"]
            grades.append(100 * (b["elevation"] - a["elevation"]) / run if run else 0.0)
        for i, g in enumerate(grades):
            if crit["max_grade"] is not None and abs(g) > crit["max_grade"]:
                findings.append(
                    {
                        "rule": "max-grade",
                        "detail": f"{pname}: {g:.3f} % between sta {display(pvis[i]['station']):.3f} "
                        f"and {display(pvis[i + 1]['station']):.3f}",
                    }
                )
        curves = []
        for i in range(1, len(pvis) - 1):
            v = pvis[i]
            if v["type"] == "PVI" or v["length"] <= 0:
                continue
            g1, g2 = grades[i - 1], grades[i]
            change = g2 - g1
            k = v["length"] / abs(change) if change else None
            kind = "crest" if change < 0 else "sag"
            curves.append(
                {"station": round(display(v["station"]), 4), "length": v["length"], "kind": kind, "K": k}
            )
            limit = crit["min_k_crest"] if kind == "crest" else crit["min_k_sag"]
            if k is not None and limit is not None and k < limit:
                findings.append(
                    {
                        "rule": f"min-k-{kind}",
                        "detail": f"{pname}: {kind} curve at sta {display(v['station']):.3f}, "
                        f"L {v['length']:.3f}, A {change:.3f} %, K {k:.2f} < {limit}",
                    }
                )
        for a, b in zip(pvis, pvis[1:], strict=False):
            if a["l_out"] + b["l_in"] > b["station"] - a["station"] + 1e-9:
                findings.append(
                    {
                        "rule": "curve-overlap",
                        "detail": f"{pname}: curves at sta {display(a['station']):.3f} and "
                        f"{display(b['station']):.3f} overlap",
                    }
                )
        profiles.append(
            {
                "name": pname,
                "grades_percent": [round(g, 4) for g in grades],
                "max_grade_percent": round(max((abs(g) for g in grades), default=0.0), 4),
                "curves": [{**c, "K": round(c["K"], 3) if c["K"] else None} for c in curves],
            }
        )
    return profiles


def directions(el: ET.Element, kind: str, start, end) -> tuple[float | None, float | None]:
    if kind == "Line":
        return heading(start, end), heading(start, end)
    if kind == "Spiral":
        pi = point(el, "PI")
        return (heading(start, pi), heading(pi, end)) if pi is not None else (None, None)
    pi = point(el, "PI")
    if pi is not None:
        return heading(start, pi), heading(pi, end)
    center = point(el, "Center")
    if kind == "Curve" and center is not None:
        ccw = (el.get("rot") or "ccw").lower() == "ccw"
        # Points are (northing, easting), a mirrored plane, so a counter-clockwise turn
        # has its tangent at -90 deg from the radius here, not +90.
        offset = -math.pi / 2 if ccw else math.pi / 2
        return heading(center, start) + offset, heading(center, end) + offset
    return None, None


def check(
    path: Path, min_radius: float | None, tol: float, angle_tol: float, allow_kinks: bool, crit=None
) -> dict:
    crit = crit or {}
    crit = {
        "max_grade": None,
        "min_k_crest": None,
        "min_k_sag": None,
        "min_spiral_length": None,
        "max_superelevation": None,
        "min_runoff": None,
        **crit,
    }
    root = ET.parse(path).getroot()
    if local(root.tag) != "LandXML":
        raise ValueError("root element is not LandXML")
    alignments, findings = [], []
    for al in (e for e in root.iter() if local(e.tag) == "Alignment"):
        name = al.get("name") or "(unnamed)"
        geom = child(al, "CoordGeom")
        display = station_map(al, findings, name)
        station = float(al.get("staStart", 0) or 0)
        rows, prev_end, prev_dir, total, unchecked, warn = [], None, None, 0.0, 0, []
        for i, el in enumerate(list(geom) if geom is not None else [], start=1):
            kind = local(el.tag)
            if kind not in ("Line", "Curve", "Spiral"):
                continue
            start, end = point(el, "Start"), point(el, "End")
            if el.get("length"):
                length = float(el.get("length"))
            elif kind == "Line" and start and end:
                length = math.dist(start, end)
            else:
                computed = curve_length(el, start, end) if kind == "Curve" else None
                length = computed or 0.0
                how = (
                    f"computed R x delta = {computed:.4f}"
                    if computed
                    else "counted as 0, later stations are wrong"
                )
                findings.append(
                    {
                        "rule": "no-length",
                        "detail": f"{name} #{i} {kind} at sta {display(station):.3f}: {how}",
                    }
                )
            radius = el.get("radius") if kind == "Curve" else None
            rows.append(
                {
                    "n": i,
                    "type": kind,
                    "station": round(display(station), 4),
                    "length": round(length, 4),
                    "radius": float(radius) if radius else None,
                    "rot": el.get("rot"),
                }
            )
            if kind == "Spiral":
                rows[-1]["radius_start"] = el.get("radiusStart")
                rows[-1]["radius_end"] = el.get("radiusEnd")
                rows[-1]["spi_type"] = el.get("spiType") or "clothoid"
            if start is None or end is None:
                findings.append(
                    {"rule": "missing-point", "detail": f"{name} #{i} {kind}: missing Start or End"}
                )
                prev_end = prev_dir = None
                station += length
                total += length
                continue
            d_start, d_end = directions(el, kind, start, end)
            sta = display(station)
            if kind == "Spiral":
                spi = (el.get("spiType") or "clothoid").lower()
                d0 = d_start if d_start is not None else prev_dir
                if spi != "clothoid":
                    d_start = d_end = None  # not integrated: the joints stay unchecked
                    warn.append(f"{name} #{i}: spiral type {spi} is not integrated (clothoid only)")
                elif d0 is not None and length > 0:
                    sign = -1 if (el.get("rot") or "ccw").lower() == "ccw" else 1
                    k0, k1 = curvature(el.get("radiusStart")), curvature(el.get("radiusEnd"))
                    reach, d_calc = spiral_end(start, d0, k0, k1, length, sign)
                    miss = math.dist(reach, end)
                    if miss > max(tol, 1e-4 * length):
                        findings.append(
                            {
                                "rule": "spiral-closure",
                                "detail": f"{name} #{i} at sta {sta:.3f}: integrated end is {miss:.4f} from "
                                "End (check rot, radiusStart, radiusEnd, length, PI)",
                            }
                        )
                    d_start = d_start if d_start is not None else d0
                    d_end = d_calc
            if prev_end is not None and math.dist(prev_end, start) > tol:
                findings.append(
                    {
                        "rule": "gap",
                        "detail": f"{name} #{i} at sta {sta:.3f}: "
                        f"{math.dist(prev_end, start):.4f} from previous end",
                    }
                )
            if rows[:-1] and (prev_dir is None or d_start is None):
                unchecked += 1
            if prev_dir is not None and d_start is not None and not allow_kinks:
                t = turn(prev_dir, d_start)
                if t > angle_tol:
                    findings.append(
                        {
                            "rule": "tangency",
                            "detail": f"{name} #{i} at sta {sta:.3f}: {math.degrees(t):.4f} deg",
                        }
                    )
            if kind == "Curve" and radius and min_radius and float(radius) < min_radius:
                findings.append({"rule": "min-radius", "detail": f"{name} #{i} at sta {sta:.3f}: R {radius}"})
            min_spiral = crit.get("min_spiral_length")
            if kind == "Spiral" and min_spiral is not None and length < min_spiral:
                findings.append(
                    {
                        "rule": "short-spiral",
                        "detail": f"{name} #{i} at sta {sta:.3f}: L {length:.3f} < {min_spiral}",
                    }
                )
            prev_end, prev_dir = end, d_end
            station += length
            total += length
        declared = al.get("length")
        if declared and abs(float(declared) - total) > tol * 10:
            findings.append(
                {"rule": "length-sum", "detail": f"{name}: declared {declared}, elements {total:.4f}"}
            )
        alignments.append(
            {
                "name": name,
                "length": round(total, 4),
                "unchecked_joints": unchecked,
                "warnings": warn,
                "elements": rows,
                "profiles": check_profile(al, name, crit, findings, display),
                "superelevation": check_superelevation(al, name, crit, display, findings),
            }
        )
    u = units(root)
    mpu = u["metres_per_unit"]
    for a in alignments:
        a["length_m"] = round(a["length"] * mpu, 4) if mpu else None
        for pr in a["profiles"]:
            for c in pr["curves"]:
                c["K_m_per_percent"] = round(c["K"] * mpu, 3) if mpu and c["K"] else None
    return {"file": str(path), "units": u, "alignments": alignments, "findings": findings}


def to_issues(r: dict) -> dict:
    issues = []
    model = Path(r["file"]).name
    for n, f in enumerate(r["findings"], start=1):
        # Key on the full detail: profile findings share a name but differ by station/curve.
        key = hashlib.sha1("|".join(["landxml", f["rule"], model, f["detail"]]).encode("utf-8")).hexdigest()[
            :12
        ]
        issues.append(
            {
                "id": f"LX-{n:04d}",
                "title": f"{f['rule']}: {f['detail']}",
                "description": f["detail"],
                "category": "geometry",
                "severity": "major"
                if f["rule"] in ("gap", "tangency", "spiral-closure", "no-length")
                else "minor",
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
        "models": [r["file"]],
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("landxml", type=Path)
    parser.add_argument("--min-radius", type=float, help="smallest allowed curve radius (design criterion)")
    parser.add_argument("--max-grade", type=float, help="steepest allowed profile grade, percent")
    parser.add_argument(
        "--min-k-crest", type=float, help="smallest crest curve K (length per %% grade change)"
    )
    parser.add_argument("--min-k-sag", type=float, help="smallest sag curve K (length per %% grade change)")
    parser.add_argument("--min-spiral-length", type=float, help="shortest allowed spiral (transition) length")
    parser.add_argument(
        "--max-superelevation", type=float, help="largest allowed full superelevation, percent"
    )
    parser.add_argument("--min-runoff", type=float, help="shortest allowed superelevation run-off length")
    parser.add_argument("--tolerance", type=float, default=0.001, help="gap tolerance in file units")
    parser.add_argument("--angle-tolerance", type=float, default=0.01, help="kink tolerance in degrees")
    parser.add_argument("--allow-kinks", action="store_true", help="do not flag direction changes at joints")
    parser.add_argument("--format", choices=["table", "json", "issues"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not args.landxml.is_file():
        print(f"error: {args.landxml} not found", file=sys.stderr)
        return 2
    crit = {
        "max_grade": args.max_grade,
        "min_k_crest": args.min_k_crest,
        "min_k_sag": args.min_k_sag,
        "min_spiral_length": args.min_spiral_length,
        "max_superelevation": args.max_superelevation,
        "min_runoff": args.min_runoff,
    }
    try:
        r = check(
            args.landxml,
            args.min_radius,
            args.tolerance,
            math.radians(args.angle_tolerance),
            args.allow_kinks,
            crit,
        )
    except (ET.ParseError, ValueError, OSError) as exc:
        print(f"error: cannot read {args.landxml}: {exc}", file=sys.stderr)
        return 2
    if not r["alignments"]:
        print(f"warning: no Alignment elements in {args.landxml}", file=sys.stderr)
    for a in r["alignments"]:
        for w in a["warnings"]:
            print(f"warning: {w}", file=sys.stderr)
        if a["unchecked_joints"]:
            print(
                f"warning: {a['name']}: {a['unchecked_joints']} joint(s) after spirals that are not "
                "clothoids or have no start direction not checked for tangency",
                file=sys.stderr,
            )
    if not r["units"]["metres_per_unit"]:
        print("warning: linear unit not declared or not known; *_m fields are empty", file=sys.stderr)
    if args.format == "json":
        print(json.dumps(r, indent=2))
    elif args.format == "issues":
        print(json.dumps(to_issues(r), indent=2))
    else:
        u = r["units"]
        unit = {"meter": "m", "foot": "ft", "usSurveyFoot": "US ft"}.get(
            u["linear"] or "", u["linear"] or "units"
        )
        print(f"units: {u['system'] or 'not declared'} {u['linear'] or ''}".rstrip())
        for a in r["alignments"]:
            print(f"{a['name']}: {a['length']} {unit} ({len(a['elements'])} elements)")
            for e in a["elements"]:
                rad = f" R {e['radius']} {e['rot'] or ''}" if e["radius"] else ""
                if e["type"] == "Spiral":
                    r1, r2 = e.get("radius_start") or "INF", e.get("radius_end") or "INF"
                    rad = f" R {r1} -> {r2} {e['rot'] or ''}"
                    rad += f" ({e.get('spi_type')})"
                print(f"  #{e['n']:<3} {e['type']:<6} sta {e['station']:>10} L {e['length']}{rad}")
            for pr in a["profiles"]:
                print(f"  profile {pr['name']}: max grade {pr['max_grade_percent']} %")
                for c in pr["curves"]:
                    print(f"    {c['kind']:<5} sta {c['station']:>10} L {c['length']} K {c['K']} {unit}/%")
            for se in a["superelevation"]:
                print(
                    f"  superelevation sta {se['station']}: full {se['full_superelevation_percent']} %, "
                    f"run-off {se['runoff_length']}"
                )
        for f in r["findings"]:
            print(f"[{f['rule']}] {f['detail']}")
        print(f"{len(r['findings'])} finding(s)")
    return 1 if r["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
