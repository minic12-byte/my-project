# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9"]
# ///
"""Summarise and check IFC 4.3 infrastructure models: facilities and alignments.

Lists facilities (IfcRoad, IfcRailway, IfcBridge, IfcMarineFacility, IfcFacility) and their
parts, and for every IfcAlignment its horizontal, vertical and cant layouts: segment types,
lengths, minimum radius and grade range (as a ratio, rise / run). Lengths are reported in
metres; angles are read in the file's PLANEANGLEUNIT, so files in mm or degrees work.

Findings (exit code 1), with the buildingSMART validation rule each mirrors
(github.com/buildingSMART/ifc-gherkin-rules, features/rules/ALB and ALS):

  schema               the file is not IFC4X3 (alignments and facilities need IFC 4.3)
  not-in-project       an alignment not aggregated (IfcRelAggregates) to IfcProject, directly
                       or through one parent alignment (ALB004). Spatial containment or
                       referencing does not count
  alignment-depth      a child alignment that has child alignments itself (ALB032)
  placement            ObjectPlacement is not an IfcLocalPlacement (ALB030)
  no-horizontal        an alignment that needs a horizontal layout has none (ALB031/ALB032)
  layouts              any other layout combination than horizontal; horizontal + vertical;
                       horizontal + vertical + cant (ALB031), or for a parent alignment only
                       horizontal and for its children vertical (+ cant) (ALB032)
  no-zero-length-end   a layout does not end with a segment of length 0 (ALB015)
  vertical-radius      vertical RadiusOfCurvature missing or not HorizontalLength /
                       (EndGradient - StartGradient) on PARABOLICARC, or set on a segment that
                       is not an arc (ALB012; absolute tolerance 1e-3 m)
  tangency             a horizontal segment does not start in the direction the previous one
                       ends (after LINE, CIRCULARARC and CLOTHOID)
  gap                  a horizontal segment does not start where the previous one ends
                       (after LINE, CIRCULARARC and CLOTHOID; the clothoid is integrated)
  vertical-continuity  a vertical segment does not start where the previous one ends
  length-mismatch      horizontal and vertical layouts differ in length
  representation-type  the Axis curve type does not fit the layouts (ALB021)
  segment-count        representation and layout have different numbers of segments (ALB022)
  segment-type         a representation segment has another curve type than its layout
                       segment (ALB023; horizontal and vertical only)
  representation-end   a representation curve does not end with a zero-length DISCONTINUOUS
                       segment (ALS015)
  no-alignment         an IFC4X3 file without any IfcAlignment (also warned on stderr)

Information (exit code unchanged): schema-version (IFC4X3 other than IFC4X3_ADD2), no-vertical
(allowed by ALB031, but there is no 3D alignment), no-referents (ALB010, industry practice),
referent-station (a STATION referent without Pset_Stationing.Station), no-representation
(business logic without geometry: viewers draw nothing and the ALS rules do not apply).

Not checked: the geometric continuity of the representation curves (ALS016, ALS017), cant
values, and joints after transition types other than CLOTHOID (CUBIC, BLOSSCURVE, ...),
which are counted as "unchecked_joints".

Examples::

    uv run scripts/ifc_alignment_info.py road.ifc
    uv run scripts/ifc_alignment_info.py road.ifc --tolerance 0.001 --format json
    uv run scripts/ifc_alignment_info.py road.ifc --format issues > alignment_issues.json

Exit codes: 0 no findings, 1 findings, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SOURCE = "civil/ifc-infrastructure"
FACILITIES = ("IfcRoad", "IfcRailway", "IfcBridge", "IfcMarineFacility")
LINEAR_CURVATURE = {"LINE", "CIRCULARARC", "CLOTHOID"}
RULE_IDS = {
    "not-in-project": "ALB004",
    "alignment-depth": "ALB032",
    "placement": "ALB030",
    "no-zero-length-end": "ALB015",
    "vertical-radius": "ALB012",
    "representation-type": "ALB021",
    "segment-count": "ALB022",
    "segment-type": "ALB023",
    "representation-end": "ALS015",
}
# Curve types IfcOpenShell maps each business-logic segment to (ifcopenshell.api.alignment,
# 0.8.x). HELMERTCURVE becomes two IfcSecondOrderPolynomialSpiral segments.
HORIZONTAL_CURVES = {
    "LINE": ["IfcLine"],
    "CIRCULARARC": ["IfcCircle"],
    "CLOTHOID": ["IfcClothoid"],
    "CUBIC": ["IfcPolynomialCurve"],
    "HELMERTCURVE": ["IfcSecondOrderPolynomialSpiral", "IfcSecondOrderPolynomialSpiral"],
    "BLOSSCURVE": ["IfcThirdOrderPolynomialSpiral"],
    "COSINECURVE": ["IfcCosineSpiral"],
    "SINECURVE": ["IfcSineSpiral"],
    "VIENNESEBEND": ["IfcSeventhOrderPolynomialSpiral"],
}
VERTICAL_CURVES = {
    "CONSTANTGRADIENT": ["IfcLine"],
    "PARABOLICARC": ["IfcPolynomialCurve"],
    "CIRCULARARC": ["IfcCircle"],
    "CLOTHOID": ["IfcClothoid"],
}


def nested(obj, ifc_class: str) -> list:
    out = []
    for rel in getattr(obj, "IsNestedBy", None) or []:
        out.extend(o for o in rel.RelatedObjects if o.is_a(ifc_class))
    return out


def parent_of(alignment):
    return next(
        (rel.RelatingObject for rel in getattr(alignment, "Decomposes", None) or []),
        None,
    )


def children_of(alignment) -> list:
    return [
        o
        for rel in getattr(alignment, "IsDecomposedBy", None) or []
        for o in rel.RelatedObjects
        if o.is_a("IfcAlignment")
    ]


def curvature(radius: float | None) -> float:
    """Signed curvature in 1/m; a positive radius turns left (counter-clockwise)."""
    return 1.0 / radius if radius else 0.0


def angle_diff(a: float, b: float) -> float:
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


def add(findings: list, rule: str, detail: str, guids=()) -> None:
    item = {"rule": rule, "detail": detail, "guids": list(guids)}
    if rule in RULE_IDS:
        item["rule_id"] = RULE_IDS[rule]
    findings.append(item)


def zero_length_end(name: str, layout: str, lengths: list[float], tol: float, findings: list, guid) -> None:
    if lengths and abs(lengths[-1]) > tol:
        add(
            findings,
            "no-zero-length-end",
            f"{name}: {layout} layout ends with a segment of length {lengths[-1]:.4f} m; "
            "add a final segment of length 0",
            [guid, layout],
        )


def clothoid_end(x: float, y: float, d: float, k1: float, k2: float, length: float) -> tuple[float, float]:
    """End point of a segment whose curvature changes linearly from k1 to k2 (Simpson's rule)."""
    n = max(16, 2 * math.ceil(length / 1.0))
    h = length / n
    sx = sy = 0.0
    for i in range(n + 1):
        u = i * h
        t = d + k1 * u + (k2 - k1) * u * u / (2 * length)
        w = 1 if i in (0, n) else (4 if i % 2 else 2)
        sx += w * math.cos(t)
        sy += w * math.sin(t)
    return x + sx * h / 3, y + sy * h / 3


def check_horizontal(name: str, segs: list, scale: dict, tol: dict, findings: list, guid) -> dict:
    ls, angle = scale["length"], scale["angle"]
    rows = []
    for s in segs:
        p = s.DesignParameters
        if p is None:
            continue
        pt = p.StartPoint.Coordinates if p.StartPoint else None
        rows.append(
            {
                "type": p.PredefinedType,
                "point": (pt[0] * ls, pt[1] * ls) if pt else None,
                "dir": p.StartDirection * angle,
                "r1": p.StartRadiusOfCurvature * ls if p.StartRadiusOfCurvature else 0.0,
                "r2": p.EndRadiusOfCurvature * ls if p.EndRadiusOfCurvature else 0.0,
                "length": p.SegmentLength * ls,
            }
        )
    end_dir = end_pt = None
    unchecked = 0
    for i, p in enumerate(rows):
        if i and (end_dir is None or end_pt is None):
            unchecked += 1
        if end_dir is not None and angle_diff(p["dir"], end_dir) > tol["angle"]:
            add(
                findings,
                "tangency",
                f"{name}: horizontal segment {i + 1} turns by "
                f"{math.degrees(angle_diff(p['dir'], end_dir)):.4f} deg",
                [guid, "h", i],
            )
        if end_pt is not None and p["point"] is not None:
            dist = math.dist(end_pt, p["point"])
            if dist > tol["length"]:
                add(
                    findings,
                    "gap",
                    f"{name}: horizontal segment {i + 1} starts {dist:.4f} m from the previous end",
                    [guid, "h", i],
                )
        k1, k2 = curvature(p["r1"]), curvature(p["r2"])
        length, d = p["length"], p["dir"]
        end_dir = d + length * (k1 + k2) / 2 if p["type"] in LINEAR_CURVATURE else None
        end_pt = None
        if p["point"] is not None and p["type"] in LINEAR_CURVATURE:
            x, y = p["point"]
            if p["type"] == "LINE" or (p["type"] == "CIRCULARARC" and not k1):
                end_pt = (x + length * math.cos(d), y + length * math.sin(d))
            elif p["type"] == "CIRCULARARC":
                d2 = d + length * k1
                end_pt = (x + (math.sin(d2) - math.sin(d)) / k1, y - (math.cos(d2) - math.cos(d)) / k1)
            elif length > 0:
                end_pt = clothoid_end(x, y, d, k1, k2, length)
            else:
                end_pt = (x, y)
    zero_length_end(name, "horizontal", [p["length"] for p in rows], tol["length"], findings, guid)
    radii = [abs(r) for p in rows for r in (p["r1"], p["r2"]) if r]
    return {
        "segments": dict(Counter(p["type"] for p in rows)),
        "types": [p["type"] for p in rows],
        "length": round(sum(p["length"] for p in rows), 6),
        "min_radius": round(min(radii), 6) if radii else None,
        "unchecked_joints": unchecked,
    }


def vertical_rise(kind: str, length: float, g1: float, g2: float) -> float | None:
    """Height gained over a vertical segment, or None when it needs the full geometry."""
    if kind in ("CONSTANTGRADIENT", "PARABOLICARC"):
        return length * (g1 + g2) / 2
    if kind == "CIRCULARARC":
        # On a circle the tangent angle t runs from atan(g1) to atan(g2); dx = R cos t dt and
        # dz = R sin t dt, so rise / length = tan of the mean tangent angle (crest or sag).
        return length * math.tan((math.atan(g1) + math.atan(g2)) / 2)
    return None  # CLOTHOID and others: the end height is not checked


def check_vertical(name: str, segs: list, scale: dict, tol: dict, findings: list, guid) -> dict:
    ls = scale["length"]
    params = [s.DesignParameters for s in segs if s.DesignParameters]
    end = None
    lengths = []
    for i, p in enumerate(params):
        start, length, height = p.StartDistAlong * ls, p.HorizontalLength * ls, p.StartHeight * ls
        lengths.append(length)
        if end is not None:
            dist, h = end
            if abs(start - dist) > tol["length"] or (h is not None and abs(height - h) > tol["length"]):
                ends_at = f"{dist:.3f}, {h:.3f}" if h is not None else f"{dist:.3f}, ?"
                add(
                    findings,
                    "vertical-continuity",
                    f"{name}: vertical segment {i + 1} starts at ({start:.3f}, {height:.3f}) m, "
                    f"previous ends at ({ends_at}) m",
                    [guid, "v", i],
                )
        rise = vertical_rise(p.PredefinedType, length, p.StartGradient, p.EndGradient)
        end = (start + length, None if rise is None else height + rise)
        radius = p.RadiusOfCurvature
        if p.PredefinedType not in ("CIRCULARARC", "PARABOLICARC") and radius is not None:
            add(
                findings,
                "vertical-radius",
                f"{name}: vertical segment {i + 1} ({p.PredefinedType}) has RadiusOfCurvature {radius}; "
                "leave it empty",
                [guid, "v", i],
            )
        elif p.PredefinedType == "PARABOLICARC" and p.HorizontalLength and p.EndGradient != p.StartGradient:
            # Compare in metres: an absolute tolerance in raw file units would be 0.001 mm
            # on a millimetre export and 1 mm on a metre export.
            expected_m = p.HorizontalLength * ls / (p.EndGradient - p.StartGradient)
            radius_m = None if radius is None else radius * ls
            if radius_m is None or abs(radius_m - expected_m) > 1e-3:
                add(
                    findings,
                    "vertical-radius",
                    f"{name}: vertical segment {i + 1} PARABOLICARC RadiusOfCurvature {radius_m} m, expected "
                    f"HorizontalLength / (EndGradient - StartGradient) = {expected_m:.4f} m "
                    "(negative on a crest)",
                    [guid, "v", i],
                )
    zero_length_end(name, "vertical", lengths, tol["length"], findings, guid)
    grades = [g for p in params for g in (p.StartGradient, p.EndGradient)]
    return {
        "segments": dict(Counter(p.PredefinedType for p in params)),
        "types": [p.PredefinedType for p in params],
        "length": round(sum(lengths), 6),
        "grade_range_ratio": [min(grades), max(grades)] if grades else None,
    }


def measure(value) -> float:
    return float(getattr(value, "wrappedValue", value) or 0.0)


def check_representation(al, name: str, layouts: dict, tol: float, findings: list, info: list) -> None:
    """ALB021-023 and ALS015 on the alignment's shape representations."""
    shape = al.Representation
    if shape is None:
        if any(layouts.values()):
            info.append({"rule": "no-representation", "detail": f"{name}: business logic only, no geometry"})
        return
    guid = al.GlobalId
    reps = list(shape.Representations or [])
    if any(layouts.values()) and not any(r.RepresentationIdentifier == "Axis" for r in reps):
        # ALB021: the 3D Axis representation is what viewers draw; a empty or FootPrint-only
        # shape must not pass as a checked alignment.
        add(
            findings,
            "representation-type",
            f"{name}: no Axis representation ({len(reps)} representation(s)); ALB021 needs an Axis curve",
            [guid, "Axis"],
        )
    curves = {"horizontal": None, "vertical": None, "cant": None}
    for rep in reps:
        for item in rep.Items or []:
            kind = item.is_a()
            segments = list(getattr(item, "Segments", None) or [])
            if segments:
                last = segments[-1]
                if last.is_a("IfcCurveSegment") and (
                    abs(measure(last.SegmentLength)) > 1e-9 or last.Transition != "DISCONTINUOUS"
                ):
                    add(
                        findings,
                        "representation-end",
                        f"{name}: {rep.RepresentationIdentifier} {kind} ends with a segment of length "
                        f"{measure(last.SegmentLength):g} and transition {last.Transition}; "
                        "it must end with a zero-length DISCONTINUOUS segment",
                        [guid, rep.RepresentationIdentifier, kind],
                    )
            if kind == "IfcSegmentedReferenceCurve":
                curves["cant"] = item
                base = item.BaseCurve
                curves["vertical"] = base if base is not None and base.is_a("IfcGradientCurve") else None
                if curves["vertical"] is not None:
                    curves["horizontal"] = curves["vertical"].BaseCurve
            elif kind == "IfcGradientCurve":
                curves["vertical"] = item
                curves["horizontal"] = item.BaseCurve
            elif kind == "IfcCompositeCurve" and (
                rep.RepresentationIdentifier == "Axis" or curves["horizontal"] is None
            ):
                curves["horizontal"] = item
            if rep.RepresentationIdentifier != "Axis":
                continue
            need = {
                "IfcSegmentedReferenceCurve": ("cant", True, "an IfcAlignmentCant"),
                "IfcGradientCurve": ("vertical", True, "an IfcAlignmentVertical"),
            }
            if kind in need and not layouts[need[kind][0]]:
                add(
                    findings,
                    "representation-type",
                    f"{name}: Axis {kind} without {need[kind][2]} in the business logic",
                    [guid, kind],
                )
            if kind == "IfcGradientCurve" and layouts["cant"]:
                add(
                    findings,
                    "representation-type",
                    f"{name}: the alignment has cant, so its Axis must be an IfcSegmentedReferenceCurve",
                    [guid, kind],
                )
            if kind == "IfcCompositeCurve" and (layouts["vertical"] or layouts["cant"]):
                add(
                    findings,
                    "representation-type",
                    f"{name}: Axis IfcCompositeCurve while the business logic has a vertical or cant layout",
                    [guid, kind],
                )
    if any(layouts.values()):
        expected_type = "Curve2D" if not (layouts["vertical"] or layouts["cant"]) else "Curve3D"
        axis_reps = [r for r in reps if r.RepresentationIdentifier == "Axis"]
        for rep in axis_reps:
            if not (rep.Items or []):
                add(
                    findings,
                    "representation-type",
                    f"{name}: Axis representation has no items",
                    [guid, "Axis"],
                )
            if rep.RepresentationType and rep.RepresentationType != expected_type:
                add(
                    findings,
                    "representation-type",
                    f"{name}: Axis RepresentationType is {rep.RepresentationType}, expected {expected_type}",
                    [guid, "Axis"],
                )
        if (layouts["vertical"] or layouts["cant"]) and not any(
            r.RepresentationIdentifier == "FootPrint" for r in reps
        ):
            add(
                findings,
                "representation-type",
                f"{name}: vertical/cant layout needs a FootPrint representation as well as Axis",
                [guid, "FootPrint"],
            )
    for layout, mapping in (("horizontal", HORIZONTAL_CURVES), ("vertical", VERTICAL_CURVES), ("cant", None)):
        types, curve = layouts[layout], curves[layout]
        if not types or curve is None:
            continue
        if mapping is None:
            expected = [None] * sum(2 if t == "HELMERTCURVE" else 1 for t in types)
        else:
            expected = [c for t in types for c in mapping.get(t, [None])]
        got = [s.ParentCurve.is_a() if s.is_a("IfcCurveSegment") else s.is_a() for s in curve.Segments]
        if len(got) != len(expected):
            add(
                findings,
                "segment-count",
                f"{name}: {layout} layout has {len(types)} segment(s) (= {len(expected)} curve segments), "
                f"its {curve.is_a()} has {len(got)}",
                [guid, layout],
            )
            continue
        for n, (want, have) in enumerate(zip(expected, got, strict=True), start=1):
            if want is not None and want != have:
                add(
                    findings,
                    "segment-type",
                    f"{name}: {layout} curve segment {n} is {have}, its layout segment needs {want}",
                    [guid, layout, n],
                )


def referent_infos(al, name: str, info: list) -> int:
    import ifcopenshell.util.element as ue

    referents = nested(al, "IfcReferent")
    for ref in referents:
        if ref.PredefinedType == "STATION":
            station = ue.get_pset(ref, "Pset_Stationing", "Station")
            if station is None:
                info.append(
                    {
                        "rule": "referent-station",
                        "detail": f"{name}: STATION referent {ref.Name or ref.GlobalId} has no "
                        "Pset_Stationing.Station",
                    }
                )
    return len(referents)


def inspect(path: Path, tol: dict) -> dict:
    import ifcopenshell
    import ifcopenshell.util.unit as uu

    model = ifcopenshell.open(str(path))
    findings: list[dict] = []
    info_list: list[dict] = []
    schema = model.schema_identifier.upper()
    result = {"file": str(path), "schema": model.schema_identifier, "facilities": [], "alignments": []}
    if not schema.startswith("IFC4X3"):
        add(findings, "schema", f"{model.schema_identifier}: export as IFC4X3_ADD2 for alignments")
        return {**result, "findings": findings, "info": info_list}
    if schema != "IFC4X3_ADD2":
        info_list.append(
            {
                "rule": "schema-version",
                "detail": f"{model.schema_identifier} is a pre-standard IFC 4.3 schema; ISO 16739-1:2024 is "
                "IFC4X3_ADD2: ask for an ADD2 export",
            }
        )
    scale = {
        "length": uu.calculate_unit_scale(model, "LENGTHUNIT"),
        "angle": uu.calculate_unit_scale(model, "PLANEANGLEUNIT"),
    }
    for cls in (*FACILITIES, "IfcFacility"):
        for f in model.by_type(cls, include_subtypes=False):
            parts = [p for rel in f.IsDecomposedBy or [] for p in rel.RelatedObjects]
            result["facilities"].append({"class": f.is_a(), "name": f.Name, "parts": len(parts)})
    horizontal_lengths: dict[int, float] = {}
    alignments = sorted(
        model.by_type("IfcAlignment"), key=lambda a: parent_of(a) is not None
    )  # parents first
    for al in alignments:
        name, guid = al.Name or al.GlobalId, al.GlobalId
        parent = parent_of(al)
        role = "child" if parent is not None and parent.is_a("IfcAlignment") else "standalone"
        if children_of(al):
            role = "parent" if role == "standalone" else "child"
        info = {"name": name, "guid": guid, "role": role, "horizontal": None, "vertical": None, "cant": None}
        if parent is None or not (
            parent.is_a("IfcProject") or (parent.is_a("IfcAlignment") and parent_of(parent) is not None)
        ):
            add(
                findings,
                "not-in-project",
                f"{name}: not aggregated to IfcProject (directly, or through a parent alignment that is)",
                [guid],
            )
        elif parent.is_a("IfcAlignment") and not parent_of(parent).is_a("IfcProject"):
            add(findings, "alignment-depth", f"{name}: alignments nest only one level deep", [guid])
        if al.ObjectPlacement is not None and not al.ObjectPlacement.is_a("IfcLocalPlacement"):
            add(findings, "placement", f"{name}: ObjectPlacement is {al.ObjectPlacement.is_a()}", [guid])
        hs, vs, cs = (
            nested(al, c) for c in ("IfcAlignmentHorizontal", "IfcAlignmentVertical", "IfcAlignmentCant")
        )
        n = (len(hs), len(vs), len(cs))
        allowed = {
            "standalone": {(1, 0, 0), (1, 1, 0), (1, 1, 1)},
            "parent": {(1, 0, 0)},
            "child": {(0, 1, 0), (0, 1, 1)},
        }[role]
        rule_id = "ALB031" if role == "standalone" else "ALB032"
        if n not in allowed:
            rule = "no-horizontal" if not hs and role != "child" else "layouts"
            add(
                findings,
                rule,
                f"{name} ({role}): {n[0]} horizontal, {n[1]} vertical, {n[2]} cant layout(s); allowed "
                + " or ".join(str(a) for a in sorted(allowed)),
                [guid],
            )
            findings[-1]["rule_id"] = rule_id
        if role == "standalone" and hs and not vs:
            info_list.append({"rule": "no-vertical", "detail": f"{name}: horizontal only (2D alignment)"})
        info["referents"] = referent_infos(al, name, info_list)
        if hs and not info["referents"]:
            info_list.append(
                {
                    "rule": "no-referents",
                    "detail": f"{name}: no nested IfcReferent (stations)",
                    "rule_id": "ALB010",
                }
            )
        types = {"horizontal": [], "vertical": [], "cant": []}
        if hs:
            info["horizontal"] = check_horizontal(
                name, nested(hs[0], "IfcAlignmentSegment"), scale, tol, findings, guid
            )
            types["horizontal"] = info["horizontal"]["types"]
            horizontal_lengths[al.id()] = info["horizontal"]["length"]
        if vs:
            info["vertical"] = check_vertical(
                name, nested(vs[0], "IfcAlignmentSegment"), scale, tol, findings, guid
            )
            types["vertical"] = info["vertical"]["types"]
        if cs:
            segs = [s.DesignParameters for s in nested(cs[0], "IfcAlignmentSegment") if s.DesignParameters]
            info["cant"] = {"segments": len(segs)}
            types["cant"] = [s.PredefinedType for s in segs]
            zero_length_end(
                name,
                "cant",
                [s.HorizontalLength * scale["length"] for s in segs],
                tol["length"],
                findings,
                guid,
            )
        h_length = horizontal_lengths.get(parent.id() if role == "child" and parent is not None else al.id())
        if h_length is not None and info["vertical"]:
            diff = abs(h_length - info["vertical"]["length"])
            if diff > tol["mismatch"]:
                add(
                    findings,
                    "length-mismatch",
                    f"{name}: horizontal {h_length} m, vertical {info['vertical']['length']} m",
                    [guid],
                )
        check_representation(al, name, types, tol["length"], findings, info_list)
        result["alignments"].append(info)
    if not result["alignments"]:
        add(findings, "no-alignment", f"{path.name}: no IfcAlignment in the file")
    result["units"] = {"metres_per_length_unit": scale["length"], "radians_per_angle_unit": scale["angle"]}
    return {**result, "findings": findings, "info": info_list}


def to_issues(r: dict) -> dict:
    issues = []
    model = Path(r["file"]).name
    for n, f in enumerate(r["findings"], start=1):
        key = hashlib.sha1(
            "|".join(str(p) for p in ["alignment", f["rule"], model, *f.get("guids", [])]).encode("utf-8")
        ).hexdigest()[:12]
        rule = f["rule"] + (f" ({f['rule_id']})" if f.get("rule_id") else "")
        guids = [g for g in f.get("guids", [])[:1] if isinstance(g, str)]
        issues.append(
            {
                "id": f"AL-{n:04d}",
                "title": f"{rule}: {f['detail'].split(':', 1)[0]}",
                "description": f["detail"],
                "category": "geometry",
                "severity": "major"
                if f.get("rule_id", "").startswith(("ALB", "ALS"))
                or f["rule"]
                in (
                    "gap",
                    "tangency",
                    "vertical-continuity",
                    "length-mismatch",
                    "schema",
                    "no-alignment",
                    "no-horizontal",
                    "layouts",
                )
                else "minor",
                "status": "open",
                "location": None,
                "elements": [{"guid": g, "ifc_class": "IfcAlignment", "model": model} for g in guids],
                "labels": ["alignment", f["rule"]],
                "assigned_to": None,
                "data": {"rule": f["rule"], "rule_id": f.get("rule_id"), "key": key},
            }
        )
    return {
        "schema": "bim-skills/issues@1",
        "source": SOURCE,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "models": [r["file"]],
        "issues": issues,
    }


def print_table(r: dict) -> None:
    print(f"{r['file']} ({r['schema']})")
    for f in r["facilities"]:
        print(f"  facility  {f['class']} {f['name']}: {f['parts']} part(s)")
    for a in r["alignments"]:
        print(f"  alignment {a['name']} ({a['role']}, {a.get('referents', 0)} referent(s))")
        h, v, c = a["horizontal"], a["vertical"], a["cant"]
        if h:
            segs = ", ".join(f"{k} {n}" for k, n in h["segments"].items())
            rmin = f"{h['min_radius']:.3f} m" if h["min_radius"] else "-"
            print(
                f"    horizontal {h['length']:.3f} m: {segs}; min radius {rmin}; "
                f"unchecked joints {h['unchecked_joints']}"
            )
        if v:
            segs = ", ".join(f"{k} {n}" for k, n in v["segments"].items())
            g = v["grade_range_ratio"]
            grades = f"{g[0] * 100:.3f} % to {g[1] * 100:.3f} %" if g else "-"
            print(f"    vertical   {v['length']:.3f} m: {segs}; grades {grades}")
        if c:
            print(f"    cant       {c['segments']} segment(s)")
    for f in r["findings"]:
        rid = f" ({f['rule_id']})" if f.get("rule_id") else ""
        print(f"  [{f['rule']}{rid}] {f['detail']}")
    for f in r["info"]:
        print(f"  info [{f['rule']}] {f['detail']}")
    print(f"{len(r['findings'])} finding(s), {len(r['info'])} info")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path)
    parser.add_argument(
        "--tolerance",
        type=float,
        default=1e-4,
        help="length tolerance in metres for gaps, vertical continuity and zero-length ends (default 1e-4)",
    )
    parser.add_argument(
        "--angle-tolerance",
        type=float,
        default=1e-4,
        help="tangency tolerance in radians, whatever the file's angle unit (default 1e-4)",
    )
    parser.add_argument(
        "--mismatch-tolerance",
        type=float,
        default=0.1,
        help="allowed difference in metres between horizontal and vertical length (default 0.1)",
    )
    parser.add_argument("--format", choices=["table", "json", "issues"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not args.ifc.is_file():
        print(f"error: {args.ifc} not found", file=sys.stderr)
        return 2
    tol = {"length": args.tolerance, "angle": args.angle_tolerance, "mismatch": args.mismatch_tolerance}
    try:
        r = inspect(args.ifc, tol)
    except Exception as exc:  # unreadable IFC
        print(f"error: cannot read {args.ifc}: {exc}", file=sys.stderr)
        return 2
    if any(f["rule"] == "no-alignment" for f in r["findings"]):
        print(f"warning: {args.ifc} has no IfcAlignment: nothing was checked", file=sys.stderr)
    for a in r["alignments"]:
        if (a["horizontal"] or {}).get("unchecked_joints"):
            print(
                f"warning: {a['name']}: {a['horizontal']['unchecked_joints']} joint(s) after transition "
                "types other than CLOTHOID not checked",
                file=sys.stderr,
            )
    if args.format == "json":
        print(json.dumps(r, indent=2))
    elif args.format == "issues":
        print(json.dumps(to_issues(r), indent=2))
    else:
        print_table(r)
    return 1 if r["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
