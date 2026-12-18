# /// script
# requires-python = ">=3.10"
# ///
"""Cut and fill volumes between two TIN surfaces in LandXML (existing and design).

Both surfaces are sampled on a square grid (``--cell``); in each cell where both exist the
height difference times the cell area is added to cut (design below existing) or fill
(design above existing). Smaller cells give more precise results; compare with the
TIN-to-TIN volume of your civil software. Optional factors convert bank volumes:
``--swell`` (loose volume of cut to haul) and ``--fill-factor`` (bank volume needed per
compacted fill volume). ``--boundary`` limits the computation to a polygon (contract or
stage limit) given as a CSV of ``easting,northing`` vertices; ``--grid-csv`` writes every
sampled cell (easting, northing, dz) for a heatmap. Volumes are in the cube of the file's
linear unit, read from the LandXML ``Units`` element and reported; the ``*_m2`` and ``*_m3``
fields give the same values in SI when the unit is known.

Surface boundaries (``Surface/SourceData/Boundaries``) are honoured: a point counts only
inside the outer boundaries (when there are any), outside voids, or inside an island within
a void. Faces flagged invisible (``i="1"``) are skipped too.

``--check-convergence`` repeats the run with half the cell size and reports the change of
cut and fill in percent; above 0.5 % use the smaller cell or a TIN-to-TIN volume.

``--strip-depth`` removes topsoil of that depth from the existing ground over the compared
area: the strip volume is reported on its own (``topsoil_strip``), and cut and fill are
computed from the stripped ground, so topsoil is not counted as cut and the fill includes
replacing it. With a boundary, cells are kept or dropped by their centre point, so the
compared area differs from the polygon area by up to about one cell along the edge; the
script reports both areas and the difference in percent.

The grid has (width / cell) x (height / cell) cells and runs in pure Python: about a
million cells take tens of seconds. Use a coarser cell or a boundary for large sites.

Examples::

    uv run scripts/cut_fill.py existing.xml design.xml --cell 1.0
    uv run scripts/cut_fill.py site.xml site.xml --existing-surface EG --design-surface FG --swell 1.25
    uv run scripts/cut_fill.py eg.xml fg.xml --boundary stage1.csv --grid-csv cells.csv
    uv run scripts/cut_fill.py eg.xml fg.xml --cell 2 --check-convergence

Exit codes: 0 computed, 1 the surfaces do not overlap, 2 usage or read error.
Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


LINEAR_UNITS = {
    "meter": 1.0,
    "millimeter": 0.001,
    "centimeter": 0.01,
    "kilometer": 1000.0,
    "foot": 0.3048,
    "usSurveyFoot": 1200 / 3937,
    "inch": 0.0254,
}


class Tin:
    def __init__(self, points: dict[str, tuple[float, float, float]], faces: list[tuple[str, str, str]]):
        self.tris = [(points[a], points[b], points[c]) for a, b, c in faces]
        self.boundaries: list[tuple[str, list[tuple[float, float]]]] = []
        xs = [p[0] for p in points.values()]
        ys = [p[1] for p in points.values()]
        self.bbox = (min(xs), min(ys), max(xs), max(ys))
        # Square buckets about the size of an average triangle, so long narrow corridor
        # surfaces do not put thousands of triangles in one bucket.
        w, h = self.bbox[2] - self.bbox[0], self.bbox[3] - self.bbox[1]
        n = max(1, len(self.tris))
        self.bucket = math.sqrt(w * h / n) if w * h > 0 else (max(w, h) or 1.0) / n
        self.index: dict[tuple[int, int], list[int]] = defaultdict(list)
        for i, (p, q, r) in enumerate(self.tris):
            x0, x1 = min(p[0], q[0], r[0]), max(p[0], q[0], r[0])
            y0, y1 = min(p[1], q[1], r[1]), max(p[1], q[1], r[1])
            for bx in range(self._b(x0, 0), self._b(x1, 0) + 1):
                for by in range(self._b(y0, 1), self._b(y1, 1) + 1):
                    self.index[(bx, by)].append(i)

    def _b(self, v: float, axis: int) -> int:
        return int((v - self.bbox[axis]) // self.bucket)

    def z(self, x: float, y: float) -> float | None:
        outers = [p for k, p in self.boundaries if k == "outer"]
        if outers and not any(inside(x, y, p) for p in outers):
            return None
        voided = any(inside(x, y, p) for k, p in self.boundaries if k == "void")
        if voided and not any(inside(x, y, p) for k, p in self.boundaries if k == "island"):
            return None
        for i in self.index.get((self._b(x, 0), self._b(y, 1)), []):
            (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = self.tris[i]
            det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
            if det == 0:
                continue
            a = ((y2 - y3) * (x - x3) + (x3 - x2) * (y - y3)) / det
            b = ((y3 - y1) * (x - x3) + (x1 - x3) * (y - y3)) / det
            c = 1 - a - b
            if min(a, b, c) >= -1e-9:
                return a * z1 + b * z2 + c * z3
        return None


def linear_unit(root: ET.Element) -> str | None:
    units = next((u for u in root if local(u.tag) == "Units"), None)
    for system in list(units) if units is not None else []:
        return system.get("linearUnit")
    return None


def load_surface(path: Path, name: str | None) -> tuple[str, Tin, str | None]:
    root = ET.parse(path).getroot()
    if local(root.tag) != "LandXML":
        raise ValueError(f"{path}: root element is not LandXML")
    surfaces = [s for s in root.iter() if local(s.tag) == "Surface"]
    if name:
        surfaces = [s for s in surfaces if s.get("name") == name]
    if not surfaces:
        raise ValueError(f"{path}: surface {name or '(any)'} not found")
    s = surfaces[0]
    points, faces = {}, []
    for el in s.iter():
        tag = local(el.tag)
        if tag == "P":
            a, b, c = (float(v) for v in (el.text or "").split()[:3])
            points[el.get("id")] = (b, a, c)  # LandXML order is northing easting elevation
        elif tag == "F" and el.get("i") != "1":
            ids = (el.text or "").split()[:3]
            if len(ids) == 3:
                faces.append(tuple(ids))
    if not faces:
        raise ValueError(f"{path}: surface {s.get('name')} has no faces")
    tin = Tin(points, faces)
    tin.boundaries = surface_boundaries(s)
    return s.get("name") or "(unnamed)", tin, linear_unit(root)


def surface_boundaries(surface: ET.Element) -> list[tuple[str, list[tuple[float, float]]]]:
    """(bndType, polygon in easting, northing) for every Boundary of a LandXML surface."""
    out = []
    for b in (e for e in surface.iter() if local(e.tag) == "Boundary"):
        kind = (b.get("bndType") or "outer").lower()
        if kind not in ("outer", "void", "island"):
            continue
        for pl in b:
            tag = local(pl.tag)
            if tag not in ("PntList2D", "PntList3D"):
                continue
            values = [float(v) for v in (pl.text or "").split()]
            step = 2 if tag == "PntList2D" else 3
            poly = [(values[i + 1], values[i]) for i in range(0, len(values) - step + 1, step)]
            if len(poly) >= 3:
                out.append((kind, poly))
    return out


def load_boundary(path: Path) -> list[tuple[float, float]]:
    """Polygon vertices from a CSV of easting,northing rows (a header row is skipped)."""
    poly = []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.reader(fh):
            if len(row) < 2 or not row[0].strip():
                continue
            try:
                poly.append((float(row[0]), float(row[1])))
            except ValueError:
                if poly:
                    raise ValueError(f"{path}: bad boundary row {row}") from None
    if len(poly) < 3:
        raise ValueError(f"{path}: a boundary needs at least 3 vertices")
    return poly


def inside(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    """Even-odd ray casting."""
    result = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1], strict=True):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            result = not result
    return result


def polygon_area(poly: list[tuple[float, float]]) -> float:
    return (
        abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1], strict=True))) / 2
    )


def volumes(
    eg: Tin, fg: Tin, cell: float, boundary=None, cells: list | None = None, strip: float = 0.0
) -> dict:
    x0, y0 = max(eg.bbox[0], fg.bbox[0]), max(eg.bbox[1], fg.bbox[1])
    x1, y1 = min(eg.bbox[2], fg.bbox[2]), min(eg.bbox[3], fg.bbox[3])
    if boundary:
        x0, y0 = max(x0, min(p[0] for p in boundary)), max(y0, min(p[1] for p in boundary))
        x1, y1 = min(x1, max(p[0] for p in boundary)), min(y1, max(p[1] for p in boundary))
    cut = fill = area = 0.0
    if x1 <= x0 or y1 <= y0:
        return {"cut": 0.0, "fill": 0.0, "area": 0.0, "strip": 0.0}
    nx, ny = max(1, round((x1 - x0) / cell)), max(1, round((y1 - y0) / cell))
    dx, dy = (x1 - x0) / nx, (y1 - y0) / ny
    for i in range(nx):
        x = x0 + (i + 0.5) * dx
        for j in range(ny):
            y = y0 + (j + 0.5) * dy
            if boundary and not inside(x, y, boundary):
                continue
            z_eg, z_fg = eg.z(x, y), fg.z(x, y)
            if z_eg is None or z_fg is None:
                continue
            dz = z_fg - (z_eg - strip)
            if cells is not None:
                cells.append((x, y, dz))
            d = dz * dx * dy
            area += dx * dy
            if d > 0:
                fill += d
            else:
                cut -= d
    return {"cut": cut, "fill": fill, "area": area, "strip": strip * area}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("existing", type=Path)
    parser.add_argument("design", type=Path)
    parser.add_argument("--existing-surface", help="surface name in the existing file (default: first)")
    parser.add_argument("--design-surface", help="surface name in the design file (default: first)")
    parser.add_argument("--cell", type=float, default=1.0, help="grid cell size in file units (default 1.0)")
    parser.add_argument("--swell", type=float, default=1.0, help="loose/bank factor for cut (e.g. 1.25)")
    parser.add_argument(
        "--fill-factor", type=float, default=1.0, help="bank volume per compacted fill (e.g. 1.1)"
    )
    parser.add_argument("--boundary", type=Path, help="CSV of easting,northing polygon vertices")
    parser.add_argument(
        "--strip-depth", type=float, default=0.0, help="topsoil strip depth in file units, reported apart"
    )
    parser.add_argument("--grid-csv", type=Path, help="write easting,northing,dz per sampled cell")
    parser.add_argument(
        "--check-convergence", action="store_true", help="rerun at half the cell and report the change in %%"
    )
    parser.add_argument("--format", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.cell <= 0 or args.strip_depth < 0:
        print("error: --cell must be positive and --strip-depth not negative", file=sys.stderr)
        return 2
    try:
        eg_name, eg, eg_unit = load_surface(args.existing, args.existing_surface)
        fg_name, fg, fg_unit = load_surface(args.design, args.design_surface)
        boundary = load_boundary(args.boundary) if args.boundary else None
    except (OSError, ET.ParseError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if eg_unit and fg_unit and eg_unit != fg_unit:
        print(f"error: linear units differ ({eg_unit} vs {fg_unit}); convert one surface", file=sys.stderr)
        return 2
    unit = eg_unit or fg_unit
    if not unit:
        print("warning: no Units element; volumes are in cubic file units", file=sys.stderr)
    cells: list | None = [] if args.grid_csv else None
    v = volumes(eg, fg, args.cell, boundary, cells, args.strip_depth)
    if args.grid_csv:
        try:
            args.grid_csv.parent.mkdir(parents=True, exist_ok=True)
            with args.grid_csv.open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["easting", "northing", "dz"])
                w.writerows((round(x, 3), round(y, 3), round(dz, 4)) for x, y, dz in cells)
        except OSError as exc:
            print(f"error: cannot write {args.grid_csv}: {exc}", file=sys.stderr)
            return 2
    result = {
        "existing": eg_name,
        "design": fg_name,
        "linear_unit": unit,
        "cell": args.cell,
        "boundary": str(args.boundary) if args.boundary else None,
        "area": round(v["area"], 3),
        "boundary_area": round(polygon_area(boundary), 3) if boundary else None,
        "area_difference_percent": round(
            100 * (v["area"] - polygon_area(boundary)) / polygon_area(boundary), 3
        )
        if boundary and polygon_area(boundary)
        else None,
        "strip_depth": args.strip_depth,
        "topsoil_strip": round(v["strip"], 3),
        "cut_bank": round(v["cut"], 3),
        "fill_compacted": round(v["fill"], 3),
        "fill_minus_cut": round(v["fill"] - v["cut"], 3),
        "cut_loose": round(v["cut"] * args.swell, 3),
        "fill_bank_needed": round(v["fill"] * args.fill_factor, 3),
    }
    result["balance"] = round(result["cut_bank"] - result["fill_bank_needed"], 3)
    mpu = LINEAR_UNITS.get(unit or "")
    result["metres_per_unit"] = mpu
    if mpu:
        result["area_m2"] = round(v["area"] * mpu**2, 3)
        for k in (
            "topsoil_strip",
            "cut_bank",
            "fill_compacted",
            "fill_minus_cut",
            "cut_loose",
            "fill_bank_needed",
        ):
            result[f"{k}_m3"] = round(result[k] * mpu**3, 3)
        result["balance_m3"] = round(result["balance"] * mpu**3, 3)
    elif unit:
        print(f"warning: linear unit {unit!r} not known; no *_m3 fields", file=sys.stderr)
    if args.check_convergence:
        half = volumes(eg, fg, args.cell / 2, boundary, None, args.strip_depth)
        change = {k: round(100 * (half[k] - v[k]) / v[k], 3) if v[k] else None for k in ("cut", "fill")}
        result["convergence"] = {"half_cell": args.cell / 2, "change_percent": change}
        worst = max((abs(c) for c in change.values() if c is not None), default=0.0)
        if worst > 0.5:
            print(
                f"warning: cut or fill changes by {worst:.2f} % at half the cell: use a smaller cell "
                "or a TIN-to-TIN volume",
                file=sys.stderr,
            )
    if args.format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(
            f"{eg_name} -> {fg_name}, cell {args.cell}, compared area {result['area']} (unit: {unit or '?'})"
        )
        if boundary:
            print(
                f"  boundary area {result['boundary_area']}, compared area differs by "
                f"{result['area_difference_percent']} % (cells kept by centre point)"
            )
        if args.strip_depth:
            print(f"  topsoil strip       {result['topsoil_strip']:>14,.3f}  (depth {args.strip_depth})")
        print(f"  cut (bank)          {result['cut_bank']:>14,.3f}")
        print(f"  fill (compacted)    {result['fill_compacted']:>14,.3f}")
        print(f"  cut (loose, haul)   {result['cut_loose']:>14,.3f}")
        print(f"  fill (bank needed)  {result['fill_bank_needed']:>14,.3f}")
        print(f"  balance (+ surplus) {result['balance']:>14,.3f}")
        if mpu and mpu != 1.0:
            print(f"  in SI: cut {result['cut_bank_m3']:,.3f} m3, fill {result['fill_compacted_m3']:,.3f} m3")
        if "convergence" in result:
            c = result["convergence"]["change_percent"]
            print(f"  at cell {args.cell / 2}: cut {c['cut']} %, fill {c['fill']} % change")
    return 0 if v["area"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
