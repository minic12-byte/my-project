# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9"]
# ///
"""Take off quantities from an IFC model, grouped by class, type and storey, in SI units.

Sums the additive quantities in the elements' quantity sets (Qto_*BaseQuantities and
custom sets) and counts elements, so each total can be traced to the model. Additive means
areas, volumes, weights, counts and the lengths Length, Perimeter, GrossPerimeter and
NetPerimeter; dimensions such as Width, Height or Thickness are not summed. A quantity name
is taken once per element: from a standard Qto_* set if one has it, else from the first other
set in name order (so BaseQuantities does not double a Qto_* value).

Units: every value is converted to SI with the unit of its own kind (LENGTHUNIT, AREAUNIT,
VOLUMEUNIT, MASSUNIT of the project, or the quantity's own Unit when it has one), never with
the length scale squared or cubed. Columns carry the unit: Length_m, NetArea_m2,
NetVolume_m3, NetWeight_kg; counts have no suffix.

Aggregates: an element whose parts (IfcRelAggregates, e.g. a curtain wall and its plates,
a stair and its flights, an IfcElementAssembly) are also selected is left out, so quantities
are only counted on the leaf parts. Parts without a storey take the storey of their
aggregate; spaces take the storey they are aggregated in.

Missing data: elements without any quantity set are reported as ``missing-quantities``
and counted per group in ``count_missing`` (they are in ``count`` but add nothing to the
sums, so a total can look complete while it is short). ``--require NetVolume,NetSideArea``
also counts, per group, the elements that lack each quantity you will price
(``missing_NetVolume``): a Qto set can exist and still miss the value. Both make the exit
code 1. Export the IFC with base quantities, or compute them, before you trust the totals.

Not summed: IfcQuantityTime and IfcQuantityNumber (IFC4X3), and dimensions. ``Length`` is
summed for every class: meaningful for walls, beams and pipes, a mere dimension for slabs.

Examples::

    uv run scripts/qto_from_ifc.py model.ifc
    uv run scripts/qto_from_ifc.py model.ifc --class IfcWall --class IfcSlab --group-by class,type
    uv run scripts/qto_from_ifc.py model.ifc --csv qto.csv --format json
    uv run scripts/qto_from_ifc.py model.ifc --require NetVolume --format csv > qto.csv

Exit codes: 0 every element has quantities, 1 some do not, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

GROUP_KEYS = ("class", "type", "storey", "qto")
SKIP = ("IfcFeatureElement", "IfcVirtualElement")
# Quantities that add up across elements. Other lengths (Width, Height, Depth, Thickness)
# are dimensions of one element: summing them over a group means nothing, so they are left out.
ADDITIVE_CLASSES = ("IfcQuantityArea", "IfcQuantityVolume", "IfcQuantityWeight", "IfcQuantityCount")
ADDITIVE_LENGTHS = {"Length", "Perimeter", "GrossPerimeter", "NetPerimeter"}
# quantity class -> (IfcUnitEnum, column suffix)
UNIT_OF = {
    "IfcQuantityLength": ("LENGTHUNIT", "_m"),
    "IfcQuantityArea": ("AREAUNIT", "_m2"),
    "IfcQuantityVolume": ("VOLUMEUNIT", "_m3"),
    "IfcQuantityWeight": ("MASSUNIT", "_kg"),
    "IfcQuantityCount": (None, ""),
}


def unit_to_si(unit) -> float:
    """Factor from a named unit to SI (m, m2, m3, kg).

    Like ifcopenshell.util.unit.calculate_unit_scale (prefix and conversion factors), except
    that a prefix on SQUARE_METRE / CUBIC_METRE is squared / cubed (MILLI SQUARE_METRE = mm2)
    and mass is returned in kilograms (the SI mass unit is GRAM with prefix KILO).
    """
    import ifcopenshell.util.unit as uu

    scale = 1.0
    while unit is not None and unit.is_a("IfcConversionBasedUnit"):
        factor = unit.ConversionFactor
        scale *= factor.ValueComponent.wrappedValue
        unit = factor.UnitComponent
    if unit is not None and unit.is_a("IfcSIUnit"):
        # An SI prefix applies to the metre before the exponent: MILLI SQUARE_METRE is mm2 (1e-6 m2).
        power = {"SQUARE_METRE": 2, "CUBIC_METRE": 3}.get(unit.Name, 1)
        scale *= uu.get_prefix_multiplier(unit.Prefix) ** power
        if unit.Name == "GRAM":
            scale /= 1000.0
    return scale


def project_scales(model) -> dict[str, float]:
    """SI factor per unit type from IfcProject.UnitsInContext (1.0 when a type is not declared)."""
    scales = {"LENGTHUNIT": 1.0, "AREAUNIT": 1.0, "VOLUMEUNIT": 1.0, "MASSUNIT": 1.0}
    projects = model.by_type("IfcProject")
    units = projects[0].UnitsInContext if projects else None
    for unit in getattr(units, "Units", None) or []:
        unit_type = getattr(unit, "UnitType", None)
        if unit_type in scales:
            scales[unit_type] = unit_to_si(unit)
    return scales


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


def element_keys(element) -> dict:
    import ifcopenshell.util.element as ue

    etype = ue.get_type(element)
    storey = storey_of(element)
    return {
        "class": element.is_a(),
        "type": (etype.Name if etype else None) or "(no type)",
        "storey": (storey.Name if storey else None) or "(no storey)",
    }


def additive(quantity) -> bool:
    if quantity.is_a("IfcQuantityLength"):
        return quantity.Name in ADDITIVE_LENGTHS
    return quantity.is_a() in ADDITIVE_CLASSES


def element_quantities(model, qtos: dict, scales: dict[str, float]) -> dict[str, float]:
    """One SI value per quantity name for an element, from the first set that has it.

    Standard Qto_* sets come first, then other sets, each in name order, so a quantity
    exported in both Qto_WallBaseQuantities and BaseQuantities is counted once. Only
    additive quantities are kept (see ADDITIVE_CLASSES and ADDITIVE_LENGTHS). Keys carry
    the SI unit suffix (NetVolume_m3).
    """
    values: dict[str, float] = {}
    seen: set[str] = set()
    for set_name in sorted(qtos, key=lambda n: (not n.startswith("Qto_"), n)):
        for quantity in getattr(model.by_id(qtos[set_name]["id"]), "Quantities", None) or []:
            if quantity.Name in seen or not quantity.is_a("IfcPhysicalSimpleQuantity"):
                continue
            value = quantity[3]
            if not (additive(quantity) and isinstance(value, (int, float)) and not isinstance(value, bool)):
                continue
            seen.add(quantity.Name)
            unit_type, suffix = UNIT_OF.get(quantity.is_a(), (None, ""))
            if getattr(quantity, "Unit", None) is not None:
                scale = unit_to_si(quantity.Unit)
            else:
                scale = scales.get(unit_type, 1.0) if unit_type else 1.0
            values[quantity.Name + suffix] = value * scale
    return values


def strip_suffix(column: str) -> str:
    """NetVolume_m3 -> NetVolume (the quantity name without its SI unit suffix)."""
    for suffix in ("_m3", "_m2", "_kg", "_m"):
        if column.endswith(suffix):
            return column[: -len(suffix)]
    return column


def has_selected_parts(element, selected: set[int]) -> bool:
    for rel in getattr(element, "IsDecomposedBy", None) or []:
        if any(part.id() in selected for part in rel.RelatedObjects):
            return True
    return False


def take_off(path: Path, classes: list[str], group_by: list[str], required: list[str] | None = None) -> dict:
    import ifcopenshell
    import ifcopenshell.util.element as ue

    model = ifcopenshell.open(str(path))
    roots = classes or ["IfcElement"]
    found = {e.id(): e for c in roots for e in model.by_type(c)}
    found = {i: e for i, e in found.items() if not any(e.is_a(s) for s in SKIP)}
    selected = set(found)
    aggregates = [e for e in found.values() if has_selected_parts(e, selected)]
    skipped = {e.id() for e in aggregates}
    elements = [e for i, e in found.items() if i not in skipped]
    scales = project_scales(model)

    required = required or []
    groups: dict[tuple, dict] = defaultdict(
        lambda: {"count": 0, "missing": 0, "lacking": defaultdict(int), "quantities": defaultdict(float)}
    )
    missing, missing_required = [], []
    for element in elements:
        keys = element_keys(element)
        qtos = ue.get_psets(element, qtos_only=True)
        if not qtos:
            missing.append({"id": element.GlobalId, "class": element.is_a(), "name": element.Name})
        qto_names = sorted(qtos) or ["(none)"]
        keys["qto"] = ", ".join(qto_names)
        group = groups[tuple(keys[k] for k in group_by)]
        group["count"] += 1
        if not qtos:
            group["missing"] += 1
        values = element_quantities(model, qtos, scales)
        names = {strip_suffix(k) for k in values}
        for name, value in values.items():
            group["quantities"][name] += value
        for name in required:
            if name not in names:
                group["lacking"][name] += 1
                missing_required.append(
                    {
                        "rule": f"missing-{name}",
                        "id": element.GlobalId,
                        "class": element.is_a(),
                        "name": element.Name,
                    }
                )

    rows = []
    for key, data in sorted(groups.items(), key=lambda kv: [str(k) for k in kv[0]]):
        row = dict(zip(group_by, key, strict=True))
        row["count"] = data["count"]
        row["count_missing"] = data["missing"]
        for name in required:
            row[f"missing_{name}"] = data["lacking"][name]
        row.update({k: round(v, 6) for k, v in sorted(data["quantities"].items())})
        rows.append(row)
    return {
        "file": str(path),
        "schema": model.schema,
        "si_factors": scales,
        "elements": len(elements),
        "aggregates_skipped": [{"id": e.GlobalId, "class": e.is_a(), "name": e.Name} for e in aggregates],
        "rows": rows,
        "missing_quantities": missing,
        "required": required,
        "missing_required": missing_required,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path)
    parser.add_argument(
        "--class",
        dest="classes",
        action="append",
        default=[],
        help="IFC class to include, with subclasses (repeatable; default IfcElement)",
    )
    parser.add_argument(
        "--group-by", default="class,type,storey", help=f"comma-separated keys from {', '.join(GROUP_KEYS)}"
    )
    parser.add_argument("--csv", type=Path, help="also write the grouped table to this CSV file")
    parser.add_argument(
        "--require", default="", help="comma-separated quantity names every element must have (NetVolume,...)"
    )
    parser.add_argument("--format", choices=["table", "json", "csv"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    group_by = [k.strip() for k in args.group_by.split(",") if k.strip()]
    if not group_by or any(k not in GROUP_KEYS for k in group_by):
        print(f"error: --group-by takes {', '.join(GROUP_KEYS)}", file=sys.stderr)
        return 2
    if not args.ifc.is_file():
        print(f"error: {args.ifc} not found", file=sys.stderr)
        return 2
    try:
        required = [n.strip() for n in args.require.split(",") if n.strip()]
        result = take_off(args.ifc, args.classes, group_by, required)
    except Exception as exc:  # unreadable IFC, unknown class
        print(f"error: cannot take off {args.ifc}: {exc}", file=sys.stderr)
        return 2
    if not result["elements"]:
        print("warning: no elements matched the selected classes", file=sys.stderr)

    fixed = group_by + ["count", "count_missing"] + [f"missing_{n}" for n in result["required"]]
    columns = fixed + sorted({k for r in result["rows"] for k in r} - set(fixed))
    if args.csv:
        try:
            args.csv.parent.mkdir(parents=True, exist_ok=True)
            with args.csv.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=columns)
                writer.writeheader()
                writer.writerows(result["rows"])
        except OSError as exc:
            print(f"error: cannot write {args.csv}: {exc}", file=sys.stderr)
            return 2
    if args.format == "json":
        print(json.dumps(result, indent=2))
    elif args.format == "csv":
        writer = csv.DictWriter(sys.stdout, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(result["rows"])
    else:
        print(f"{result['file']} ({result['schema']}), {result['elements']} element(s), values in SI")
        print(" | ".join(columns))
        for row in result["rows"]:
            print(" | ".join(str(row.get(c, "")) for c in columns))
        if result["aggregates_skipped"]:
            print(
                f"[aggregates] {len(result['aggregates_skipped'])} parent element(s) counted by their parts"
            )
        for label, items in (
            ("missing-quantities", result["missing_quantities"]),
            ("missing-required", result["missing_required"]),
        ):
            if items:
                names = ", ".join(f"{m['class']} {m['name'] or m['id']}" for m in items[:10])
                more = f" (+{len(items) - 10} more, see --format json)" if len(items) > 10 else ""
                print(f"[{label}] {len(items)}: {names}{more}")
    return 1 if result["missing_quantities"] or result["missing_required"] else 0


if __name__ == "__main__":
    sys.exit(main())
