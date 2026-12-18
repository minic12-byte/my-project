# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9", "numpy"]
# ///
"""Check crane reach and lifting loads for IFC elements against a crane load chart.

For each selected element the script finds the plan radius from the crane centre to the
element's centre (bounding-box centre of its body geometry), the mass of the lift, and the
chart capacity at that radius:

* mass: Qto NetWeight or GrossWeight (the quantity's own unit, else MASSUNIT, converted to
  kg), else volume (Qto NetVolume or GrossVolume, else the geometry's volume) x
  ``--density`` kg/m3; Qto_* sets are read before other sets such as BaseQuantities;
* load = (mass + ``--rigging`` tonnes of hook block, slings and spreader) x ``--factor``;
* capacity: the chart value at the smallest chart radius that is not below the governing
  radius (no interpolation, which is on the safe side); beyond the largest radius the
  element is out of reach. Below the minimum radius the hook cannot reach either: the
  trolley stop of a saddle jib (``--min-radius``, default 0), the steepest jib angle of a
  luffing jib or the boom angle limit of a mobile crane (``--crane-type luffing|mobile``:
  the first chart radius unless ``--min-radius`` is given) -> inside-min-radius.
  Without ``--pick`` the governing radius is the set-down radius (crane to element).
  With ``--pick X,Y`` (the truck bay or laydown area where the load is picked up) it is
  the larger of the pick radius and the set-down radius, since the load travels through
  both.

The load chart CSV has the columns ``radius_m,capacity_t[,hook_height_m]`` for the crane
model, jib length and configuration you will use (the manufacturer's chart, never an
estimate). A ``hook_height_m`` column (luffing jib, mobile crane: the hook drops as the
radius grows) gives the hook height at each chart row, used instead of ``--hook-height``.
For a mobile crane the chart also depends on outrigger spread, counterweight and working
sector: one chart file per configuration. Crane
position and hook height are in the model's engineering coordinates, in metres.

Density: ``--density`` (one value) or ``--density-map IfcBeam=7850,IfcSlab=2500`` (per class,
subclasses included; the map wins). One ``--density`` used for several classes is warned
on stderr: steel and concrete need different values.

Findings per element: overload (load above capacity), critical-lift (utilisation at or
above ``--critical``, for example 0.75: plan the lift specifically), out-of-reach,
inside-min-radius, hook-height (top of the element plus ``--sling-height`` above the hook
height), no-mass (no weight, no volume, or no density), no-geometry.

``--format issues`` writes bim-skills/issues@1 JSON (one issue per element with a finding,
stable ``data.key``) for ``bcf-workflow``.

This is a planning check: the lifting plan is still made and approved by a competent person.

Examples::

    uv run scripts/crane_reach.py model.ifc --crane 25,40 --chart chart.csv --class IfcBeam \\
        --density 7850 --rigging 0.5 --factor 1.1
    uv run scripts/crane_reach.py model.ifc --crane 25,40 --chart chart.csv --hook-height 62 --format csv
    uv run scripts/crane_reach.py model.ifc --crane 25,40 --pick 5,12 --chart chart.csv --class IfcBeam

Exit codes: 0 every lift is within the chart, 1 findings, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import sys
from pathlib import Path

FIELDS = [
    "GlobalId",
    "class",
    "name",
    "radius_m",
    "pick_radius_m",
    "governing_radius_m",
    "top_z_m",
    "hook_height_m",
    "mass_t",
    "mass_source",
    "load_t",
    "capacity_t",
    "utilisation",
    "status",
]


SEVERITY = {
    "overload": "critical",
    "out-of-reach": "major",
    "inside-min-radius": "major",
    "hook-height": "major",
    "critical-lift": "minor",
    "no-mass": "minor",
    "no-geometry": "minor",
}


def read_chart(path: Path) -> list[tuple[float, float, float | None]]:
    """Rows (radius_m, capacity_t, hook_height_m or None), sorted by radius."""
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or not {"radius_m", "capacity_t"} <= set(rows[0]):
        raise ValueError("load chart CSV needs the columns radius_m, capacity_t[, hook_height_m]")
    has_hook = "hook_height_m" in rows[0]
    try:
        chart = sorted(
            (
                float(r["radius_m"]),
                float(r["capacity_t"]),
                float(r["hook_height_m"]) if has_hook else None,
            )
            for r in rows
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"load chart: every value must be a number ({exc})") from exc
    if any(r <= 0 or c <= 0 for r, c, _ in chart):
        raise ValueError("load chart radii and capacities must be positive")
    return chart


def chart_row(chart: list[tuple[float, float, float | None]], radius: float):
    """The first chart row with radius >= radius; None when beyond the chart."""
    for row in chart:
        if row[0] >= radius - 1e-9:
            return row
    return None


def capacity_at(chart, radius: float) -> float | None:
    """Capacity at the first chart radius >= radius; None when beyond the chart."""
    row = chart_row(chart, radius)
    return row[1] if row else None


def density_map(text: str | None) -> dict[str, float]:
    out: dict[str, float] = {}
    for item in filter(None, (i.strip() for i in (text or "").split(","))):
        cls, _, value = item.partition("=")
        try:
            out[cls.strip()] = float(value)
        except ValueError as exc:
            raise ValueError(f"--density-map: expected IfcClass=kg/m3, not {item!r}") from exc
        if out[cls.strip()] <= 0:
            raise ValueError(f"--density-map: density of {cls} must be > 0")
    return out


def density_for(element, density: float | None, by_class: dict[str, float]) -> float | None:
    for cls, value in by_class.items():
        if element.is_a(cls):
            return value
    return density


def unit_to_si(unit) -> float:
    import ifcopenshell.util.unit as uu

    scale = 1.0
    while unit is not None and unit.is_a("IfcConversionBasedUnit"):
        scale *= unit.ConversionFactor.ValueComponent.wrappedValue
        unit = unit.ConversionFactor.UnitComponent
    if unit is not None and unit.is_a("IfcSIUnit"):
        # An SI prefix applies to the metre before the exponent: MILLI SQUARE_METRE is mm2 (1e-6 m2).
        power = {"SQUARE_METRE": 2, "CUBIC_METRE": 3}.get(unit.Name, 1)
        scale *= uu.get_prefix_multiplier(unit.Prefix) ** power
        if unit.Name == "GRAM":
            scale /= 1000.0  # report kilograms
    return scale


def project_scale(model, unit_type: str) -> float:
    projects = model.by_type("IfcProject")
    units = projects[0].UnitsInContext if projects else None
    for unit in getattr(units, "Units", None) or []:
        if getattr(unit, "UnitType", None) == unit_type:
            return unit_to_si(unit)
    return 1.0


def first_quantity(model, qtos: dict, names: tuple[str, ...], default_scale: float) -> float | None:
    """First positive quantity among ``names`` in SI: Qto_* sets first, the quantity's own Unit
    before the project unit."""
    for name in names:
        for set_name in sorted(qtos, key=lambda n: (not n.startswith("Qto_"), n)):
            for q in getattr(model.by_id(qtos[set_name]["id"]), "Quantities", None) or []:
                if q.Name != name or not q.is_a("IfcPhysicalSimpleQuantity"):
                    continue
                value = q[3]
                if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                    unit = getattr(q, "Unit", None)
                    return value * (unit_to_si(unit) if unit is not None else default_scale)
    return None


def mass_kg(element, geometry_volume, density: float | None, mass_scale: float, volume_scale: float):
    import ifcopenshell.util.element as ue

    model = element.file
    qtos = ue.get_psets(element, qtos_only=True)
    weight = first_quantity(model, qtos, ("NetWeight", "GrossWeight"), mass_scale)
    if weight is not None:
        return weight, "qto-weight"
    volume = first_quantity(model, qtos, ("NetVolume", "GrossVolume"), volume_scale)
    source = "qto-volume"
    if volume is not None:
        pass
    elif geometry_volume:
        volume, source = geometry_volume, "geometry-volume"
    if not volume or density is None:
        return None, "none"
    return volume * density, source


def check(args) -> dict:
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.shape as us
    import numpy as np

    chart = read_chart(args.chart)
    by_class = density_map(args.density_map)
    min_radius = args.min_radius
    if min_radius is None:
        min_radius = chart[0][0] if args.crane_type in ("luffing", "mobile") else 0.0
    model = ifcopenshell.open(str(args.ifc))
    classes = args.classes or ["IfcElement"]
    found = {e.id(): e for c in classes for e in model.by_type(c)}
    found = {
        i: e for i, e in found.items() if not e.is_a("IfcFeatureElement") and not e.is_a("IfcVirtualElement")
    }
    # Lift leaf parts, not the aggregate that contains them (unless the parts are not selected).
    elements = [
        e
        for e in found.values()
        if not any(p.id() in found for rel in e.IsDecomposedBy or [] for p in rel.RelatedObjects)
    ]
    mass_scale, volume_scale = project_scale(model, "MASSUNIT"), project_scale(model, "VOLUMEUNIT")
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    shapes = {}
    if elements:
        iterator = ifcopenshell.geom.iterator(settings, model, include=elements)
        if iterator.initialize():
            while True:
                shape = iterator.get()
                # copy now: the iterator reuses its buffers on next()
                verts = np.array(shape.geometry.verts, dtype=float).reshape(-1, 3)
                if len(verts):
                    shapes[shape.id] = (verts.min(axis=0), verts.max(axis=0), us.get_volume(shape.geometry))
                if not iterator.next():
                    break
    cx, cy = args.crane
    pick_radius = math.hypot(args.pick[0] - cx, args.pick[1] - cy) if args.pick else None
    rows, findings = [], []
    shared_density: set[str] = set()
    for element in elements:
        shape = shapes.get(element.id())
        row = {"GlobalId": element.GlobalId, "class": element.is_a(), "name": element.Name or ""}
        if shape is None:
            row["status"] = "no-geometry"
            findings.append({"rule": "no-geometry", "detail": f"{element.is_a()} {element.Name}"})
            rows.append(row)
            continue
        lo, hi, geometry_volume = shape  # metres, world coordinates
        centre = (lo + hi) / 2
        radius = math.hypot(centre[0] - cx, centre[1] - cy)
        density = density_for(element, args.density, by_class)
        mass, source = mass_kg(element, geometry_volume, density, mass_scale, volume_scale)
        if source in ("qto-volume", "geometry-volume") and density == args.density:
            shared_density.add(element.is_a())
        governing = max(radius, pick_radius) if pick_radius is not None else radius
        nearest = min(radius, pick_radius) if pick_radius is not None else radius
        inside = nearest < min_radius - 1e-9
        hit = None if inside else chart_row(chart, governing)
        capacity = hit[1] if hit else None
        hook = hit[2] if hit and hit[2] is not None else args.hook_height
        row.update(
            radius_m=round(radius, 3),
            pick_radius_m=round(pick_radius, 3) if pick_radius is not None else "",
            governing_radius_m=round(governing, 3),
            top_z_m=round(float(hi[2]), 3),
            hook_height_m=hook if hook is not None else "",
            mass_source=source,
            capacity_t=capacity,
        )
        status = []
        if inside:
            status.append("inside-min-radius")
        elif capacity is None:
            status.append("out-of-reach")
        if mass is None:
            status.append("no-mass")
        else:
            load = (mass / 1000.0 + args.rigging) * args.factor
            row.update(mass_t=round(mass / 1000.0, 3), load_t=round(load, 3))
            if capacity is not None:
                row["utilisation"] = round(load / capacity, 3)
                if load > capacity:
                    status.append("overload")
                elif args.critical is not None and load >= args.critical * capacity:
                    status.append("critical-lift")
        if hook is not None and hi[2] + args.sling_height > hook:
            status.append("hook-height")
        row["status"] = ",".join(status) or "ok"
        for rule in status:
            findings.append(
                {
                    "rule": rule,
                    "detail": f"{element.is_a()} {element.Name} ({element.GlobalId}) at {governing:.2f} m",
                }
            )
        row["_location"] = [round(float(v), 3) for v in centre]
        rows.append(row)
    if len(shared_density) > 1 and args.density is not None:
        print(
            f"warning: one --density ({args.density:g} kg/m3) used for {', '.join(sorted(shared_density))}; "
            "use --density-map or one run per material",
            file=sys.stderr,
        )
    return {
        "file": str(args.ifc),
        "crane": {
            "x": cx,
            "y": cy,
            "type": args.crane_type,
            "hook_height": args.hook_height,
            "min_radius_m": min_radius,
            "max_radius_m": chart[-1][0],
        },
        "pick": {"x": args.pick[0], "y": args.pick[1], "radius_m": round(pick_radius, 3)}
        if args.pick
        else None,
        "rigging_t": args.rigging,
        "factor": args.factor,
        "elements": len(rows),
        "rows": sorted(rows, key=lambda r: -(r.get("utilisation") or 0)),
        "findings": findings,
    }


def to_issues(result: dict, ifc: Path) -> dict:
    """bim-skills/issues@1: one issue per element with a finding."""
    issues = []
    for row in result["rows"]:
        rules = [r for r in row["status"].split(",") if r != "ok"]
        if not rules:
            continue
        worst = min(rules, key=lambda r: ["critical", "major", "minor", "info"].index(SEVERITY[r]))
        key = hashlib.sha1("|".join(["crane-reach", row["GlobalId"]]).encode()).hexdigest()[:12]
        issues.append(
            {
                "id": f"CR-{len(issues) + 1:04d}",
                "title": f"{row['class']} {row['name']}: {row['status']}",
                "description": f"governing radius {row.get('governing_radius_m', '')} m, load "
                f"{row.get('load_t', '')} t, capacity {row.get('capacity_t', '')} t",
                "category": "other",
                "severity": SEVERITY[worst],
                "status": "open",
                "location": row.get("_location"),
                "elements": [
                    {
                        "guid": row["GlobalId"],
                        "ifc_class": row["class"],
                        "name": row["name"],
                        "model": ifc.name,
                    }
                ],
                "labels": ["LOGISTICS"],
                "assigned_to": None,
                "data": {"rules": rules, **{k: row.get(k) for k in FIELDS[3:] if k != "status"}, "key": key},
            }
        )
    return {
        "schema": "bim-skills/issues@1",
        "source": "construction/site-logistics",
        "generated": dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "models": [ifc.name],
        "issues": issues,
    }


def point(text: str) -> tuple[float, float]:
    try:
        x, y = (float(v) for v in text.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected X,Y in metres") from exc
    return x, y


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path)
    parser.add_argument(
        "--crane", type=point, required=True, help="crane centre X,Y in model coordinates (m)"
    )
    parser.add_argument(
        "--chart", type=Path, required=True, help="load chart CSV: radius_m,capacity_t[,hook_height_m]"
    )
    parser.add_argument(
        "--crane-type",
        choices=["saddle", "luffing", "mobile"],
        default="saddle",
        help="luffing and mobile: the first chart radius is the minimum radius (default saddle)",
    )
    parser.add_argument("--min-radius", type=float, help="minimum hook radius in metres")
    parser.add_argument(
        "--critical", type=float, help="flag lifts at or above this share of the chart (e.g. 0.75)"
    )
    parser.add_argument(
        "--pick", type=point, help="pick-up point X,Y (truck bay, laydown) in model coordinates (m)"
    )
    parser.add_argument("--class", dest="classes", action="append", default=[], help="IFC class (repeatable)")
    parser.add_argument("--density", type=float, help="kg/m3 used when an element has no weight quantity")
    parser.add_argument("--density-map", help="per-class densities, e.g. IfcBeam=7850,IfcSlab=2500 (kg/m3)")
    parser.add_argument(
        "--rigging", type=float, default=0.0, help="tonnes added to every lift (hook block, slings)"
    )
    parser.add_argument(
        "--factor", type=float, default=1.0, help="multiplier on the lift (dynamic or contingency)"
    )
    parser.add_argument("--hook-height", type=float, help="max hook height under the jib, model z in metres")
    parser.add_argument(
        "--sling-height", type=float, default=0.0, help="height of slings above the element (m)"
    )
    parser.add_argument("--format", choices=["table", "json", "csv", "issues"], default="table")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for p in (args.ifc, args.chart):
        if not p.is_file():
            print(f"error: {p} not found", file=sys.stderr)
            return 2
    if args.factor < 1.0 or args.rigging < 0 or (args.density is not None and args.density <= 0):
        print("error: --factor must be >= 1, --rigging >= 0 and --density > 0", file=sys.stderr)
        return 2
    if (args.critical is not None and not 0 < args.critical <= 1) or (
        args.min_radius is not None and args.min_radius < 0
    ):
        print("error: --critical must be in (0, 1] and --min-radius >= 0", file=sys.stderr)
        return 2
    try:
        result = check(args)
    except Exception as exc:  # bad chart, unreadable IFC, unknown class
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not result["elements"]:
        print("warning: no elements matched the selected classes", file=sys.stderr)
        result["findings"].append(
            {"rule": "no-elements", "detail": ", ".join(args.classes or ["IfcElement"])}
        )
    if args.format == "issues":
        print(json.dumps(to_issues(result, args.ifc), indent=2))
        return 1 if result["findings"] else 0
    for row in result["rows"]:
        row.pop("_location", None)
    if args.format == "json":
        print(json.dumps(result, indent=2))
    elif args.format == "csv":
        writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(result["rows"])
    else:
        print(" | ".join(FIELDS))
        for row in result["rows"]:
            print(" | ".join(str(row.get(c, "")) for c in FIELDS))
        print(f"{len(result['findings'])} finding(s) for {result['elements']} element(s)")
    return 1 if result["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
