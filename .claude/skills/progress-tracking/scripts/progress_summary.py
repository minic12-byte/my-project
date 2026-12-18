# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9"]
# ///
"""Percent complete per storey, class or type from element status, weighted by a model quantity.

Reads the status of each element from a property set (default ``CPset_Progress.Status``,
as written by ``progress_to_ifc.py``) and converts it to earned credit with a rule of
credit given by ``--credit``, for example ``"Not started=0,In progress=0.5,Installed=1"``
(0/100, 50/50 or weighted milestones; values from 0 to 1). Each element is weighted by
``--weight``: a quantity name such as ``NetVolume`` or ``NetSideArea`` (in SI: m, m2, m3,
kg; the Qto_* set first, then other sets; each kind with its own project unit), or
``count`` (every element weighs 1, which overweights small elements).

Per group: elements, weight_total, weight_earned, percent_complete, and the elements that
could not be credited: ``no_status`` (no status: credited 0), ``unknown_status`` (a status
not in ``--credit``: credited 0) and ``no_weight`` (the quantity is missing: left out of
both totals). Each of these is a finding, so the percentages are never silently
optimistic or pessimistic.

Aggregates are counted on their parts, like ``qto_from_ifc.py``.

Examples::

    uv run scripts/progress_summary.py model-progress.ifc --credit "Not started=0,In progress=0.5,Installed=1"
    uv run scripts/progress_summary.py model-progress.ifc --class IfcWall --weight NetSideArea \\
        --credit "Studs=0.3,Board one side=0.6,Board both sides=0.8,Taped=1" --group-by storey

Exit codes: 0 every element credited and weighted, 1 findings, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

GROUP_KEYS = ("class", "type", "storey")
SKIP = ("IfcFeatureElement", "IfcVirtualElement")
UNIT_OF = {
    "IfcQuantityLength": ("LENGTHUNIT", "m"),
    "IfcQuantityArea": ("AREAUNIT", "m2"),
    "IfcQuantityVolume": ("VOLUMEUNIT", "m3"),
    "IfcQuantityWeight": ("MASSUNIT", "kg"),
    "IfcQuantityCount": (None, "nr"),
}


def unit_to_si(unit) -> float:
    """Factor to SI (m, m2, m3, kg): an SI prefix is raised to the unit's power, mass in kg."""
    import ifcopenshell.util.unit as uu

    scale = 1.0
    while unit is not None and unit.is_a("IfcConversionBasedUnit"):
        scale *= unit.ConversionFactor.ValueComponent.wrappedValue
        unit = unit.ConversionFactor.UnitComponent
    if unit is not None and unit.is_a("IfcSIUnit"):
        power = {"SQUARE_METRE": 2, "CUBIC_METRE": 3}.get(unit.Name, 1)
        scale *= uu.get_prefix_multiplier(unit.Prefix) ** power
        if unit.Name == "GRAM":
            scale /= 1000.0
    return scale


def project_scales(model) -> dict[str, float]:
    scales = {"LENGTHUNIT": 1.0, "AREAUNIT": 1.0, "VOLUMEUNIT": 1.0, "MASSUNIT": 1.0}
    projects = model.by_type("IfcProject")
    units = projects[0].UnitsInContext if projects else None
    for unit in getattr(units, "Units", None) or []:
        if getattr(unit, "UnitType", None) in scales:
            scales[unit.UnitType] = unit_to_si(unit)
    return scales


def parse_credit(text: str) -> dict[str, float]:
    credit = {}
    for item in filter(None, (i.strip() for i in text.split(","))):
        status, sep, value = item.rpartition("=")
        try:
            share = float(value)
        except ValueError:
            share = -1.0
        if not sep or not status.strip() or not 0 <= share <= 1:
            raise ValueError(f"--credit: expected Status=share with share 0..1, not {item!r}")
        credit[unicodedata.normalize("NFC", status.strip())] = share
    if not credit:
        raise ValueError("--credit is empty")
    return credit


def weight_of(model, element, name: str, scales: dict) -> tuple[float | None, str]:
    import ifcopenshell.util.element as ue

    if name == "count":
        return 1.0, "nr"
    qtos = ue.get_psets(element, qtos_only=True)
    for set_name in sorted(qtos, key=lambda n: (not n.startswith("Qto_"), n)):
        for q in getattr(model.by_id(qtos[set_name]["id"]), "Quantities", None) or []:
            if q.Name != name or not q.is_a("IfcPhysicalSimpleQuantity"):
                continue
            value = q[3]
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                unit_type, label = UNIT_OF.get(q.is_a(), (None, ""))
                unit = getattr(q, "Unit", None)
                scale = unit_to_si(unit) if unit is not None else scales.get(unit_type, 1.0)
                return value * scale, label
    return None, ""


def storey_of(element) -> object | None:
    """The IfcBuildingStorey an element belongs to, climbing through spaces and aggregates.

    Elements can be contained in an IfcSpace (or aggregated to an assembly); the storey is
    one level further up, not the space name.
    """
    import ifcopenshell.util.element as ue

    current, seen = element, set()
    while current is not None and current.id() not in seen:
        seen.add(current.id())
        container = ue.get_container(current)
        if container is not None:
            if container.is_a("IfcBuildingStorey"):
                return container
            current = container
            continue
        parent = ue.get_aggregate(current)
        if parent is None:
            return None
        if parent.is_a("IfcBuildingStorey"):
            return parent
        if parent.is_a("IfcSpatialElement") and current.is_a("IfcSpatialElement"):
            current = parent
            continue
        current = parent
    return None


def summarise(args) -> dict:
    import ifcopenshell
    import ifcopenshell.util.element as ue

    credit = parse_credit(args.credit)
    model = ifcopenshell.open(str(args.ifc))
    found = {e.id(): e for c in (args.classes or ["IfcElement"]) for e in model.by_type(c)}
    found = {i: e for i, e in found.items() if not any(e.is_a(s) for s in SKIP)}
    elements = [
        e
        for e in found.values()
        if not any(p.id() in found for rel in e.IsDecomposedBy or [] for p in rel.RelatedObjects)
    ]
    scales = project_scales(model)
    pset_name, _, prop = args.status.partition(".")
    groups: dict[tuple, dict] = defaultdict(
        lambda: {
            "elements": 0,
            "weight_total": 0.0,
            "weight_earned": 0.0,
            "no_status": 0,
            "unknown_status": 0,
            "no_weight": 0,
        }
    )
    findings: list[dict] = []
    units = set()
    for element in elements:
        etype = ue.get_type(element)
        storey = storey_of(element)
        keys = {
            "class": element.is_a(),
            "type": (etype.Name if etype else None) or "(no type)",
            "storey": (storey.Name if storey else None) or "(no storey)",
        }
        group = groups[tuple(keys[k] for k in args.group_by)]
        group["elements"] += 1
        weight, unit = weight_of(model, element, args.weight, scales)
        if weight is None:
            group["no_weight"] += 1
            continue
        units.add(unit)
        status = unicodedata.normalize(
            "NFC", str((ue.get_pset(element, pset_name) or {}).get(prop) or "").strip()
        )
        if not status:
            group["no_status"] += 1
            share = 0.0
        elif status not in credit:
            group["unknown_status"] += 1
            share = 0.0
        else:
            share = credit[status]
        group["weight_total"] += weight
        group["weight_earned"] += weight * share
    rows = []
    for key, data in sorted(groups.items(), key=lambda kv: [str(k) for k in kv[0]]):
        row = dict(zip(args.group_by, key, strict=True))
        row.update(data)
        row["weight_total"] = round(data["weight_total"], 6)
        row["weight_earned"] = round(data["weight_earned"], 6)
        row["percent_complete"] = (
            round(100.0 * data["weight_earned"] / data["weight_total"], 2) if data["weight_total"] else None
        )
        rows.append(row)
        label = " / ".join(str(k) for k in key)
        for rule in ("no_status", "unknown_status", "no_weight"):
            if data[rule]:
                findings.append(
                    {"rule": rule.replace("_", "-"), "detail": f"{label}: {data[rule]} element(s)"}
                )
    total_w = sum(g["weight_total"] for g in groups.values())
    earned = sum(g["weight_earned"] for g in groups.values())
    if len(units) > 1:
        findings.append(
            {"rule": "mixed-units", "detail": f"--weight {args.weight} has units {sorted(units)}"}
        )
    return {
        "file": str(args.ifc),
        "status_property": args.status,
        "credit": credit,
        "weight": args.weight,
        "weight_unit": next(iter(units)) if len(units) == 1 else None,
        "elements": len(elements),
        "percent_complete": round(100.0 * earned / total_w, 2) if total_w else None,
        "rows": rows,
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path)
    parser.add_argument(
        "--credit", required=True, help='rule of credit, e.g. "Not started=0,In progress=0.5,Installed=1"'
    )
    parser.add_argument(
        "--weight", default="count", help="quantity name (NetVolume, NetSideArea...) or count"
    )
    parser.add_argument("--status", default="CPset_Progress.Status", help="Pset.Property holding the status")
    parser.add_argument("--class", dest="classes", action="append", default=[], help="IFC class (repeatable)")
    parser.add_argument(
        "--group-by", default="storey,class", help=f"comma-separated keys from {', '.join(GROUP_KEYS)}"
    )
    parser.add_argument("--format", choices=["table", "json"], default="table")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args.group_by = [k.strip() for k in args.group_by.split(",") if k.strip()]
    if not args.group_by or any(k not in GROUP_KEYS for k in args.group_by):
        print(f"error: --group-by takes {', '.join(GROUP_KEYS)}", file=sys.stderr)
        return 2
    if "." not in args.status:
        print("error: --status must be Pset.Property", file=sys.stderr)
        return 2
    if not args.ifc.is_file():
        print(f"error: {args.ifc} not found", file=sys.stderr)
        return 2
    try:
        result = summarise(args)
    except Exception as exc:  # bad --credit, unreadable IFC, unknown class
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not result["elements"]:
        print("warning: no elements matched the selected classes", file=sys.stderr)
        result["findings"].append(
            {"rule": "no-elements", "detail": ", ".join(args.classes or ["IfcElement"])}
        )
    if args.format == "json":
        print(json.dumps(result, indent=2))
    else:
        cols = [
            *args.group_by,
            "elements",
            "weight_total",
            "weight_earned",
            "percent_complete",
            "no_status",
            "unknown_status",
            "no_weight",
        ]
        print(
            f"weight {args.weight} ({result['weight_unit'] or '?'}), overall {result['percent_complete']} %"
        )
        print(" | ".join(cols))
        for row in result["rows"]:
            print(" | ".join(str(row.get(c, "")) for c in cols))
        for f in result["findings"]:
            print(f"  [{f['rule']}] {f['detail']}")
    return 1 if result["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
