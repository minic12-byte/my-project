# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Sort scan-to-model distances into tolerance classes and summarise them.

Reads a point file with a distance column, such as a CloudCompare cloud-to-mesh result
saved as ASCII (``-C_EXPORT_FMT ASC -ADD_HEADER``), and counts the points per class:

* ``within``: -tolerance <= d <= +tolerance;
* ``warning``: outside the tolerance but within the warning limits;
* ``out``: outside the warning limits (or the tolerance when no warning limit is given).

``--tolerance`` and ``--warning`` set both sides; ``--tolerance-minus`` / ``--tolerance-plus``
and ``--warning-minus`` / ``--warning-plus`` set one side each (as magnitudes), for
asymmetric limits such as a slab level of +5 / -10 mm.

Acceptance: scans always carry some noise, so ``--max-out-percent`` accepts the check when
at most that share of points is out (for example 5 for "95 % within the warning limits").
The default 0 fails on any point out.

Besides the classes it reports min, max, mean, RMS and the 50th, 95th and 99th
percentiles of |d|: a mean near zero hides a wall that leans one way and a slab that sags
the other. The counts follow scan density, not area (surfaces near the scanner dominate):
subsample the cloud to a uniform spacing first when the shares matter. Points with no
distance (NaN, beyond CloudCompare's -MAX_DIST) are counted as skipped.

Distances are kept in memory as 8-byte floats (about 0.8 GB for 100 million points):
subsample or crop larger clouds.

The distance column is ``--column`` or the first header containing "C2M", "C2C" or
"distance". Separators (comma, semicolon, space, tab) are detected; a leading ``//`` on
the header line (CloudCompare) is ignored. Distances are in the units of the cloud
(normally metres).

Examples::

    uv run scripts/deviation_classes.py c2m.asc --tolerance 0.010 --warning 0.020
    uv run scripts/deviation_classes.py c2m.csv --column "C2M signed distances" --tolerance 0.015
    uv run scripts/deviation_classes.py c2m.asc --tolerance-minus 0.010 --tolerance-plus 0.005 \\
        --max-out-percent 5

Exit codes: 0 accepted (out share at most --max-out-percent), 1 not accepted, 2 usage or
input error.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from array import array
from pathlib import Path


def open_text(path: Path):
    """Open a text file: UTF-16 with BOM, UTF-8 (BOM or not), else cp1252."""
    head = path.open("rb").read(65536)
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return path.open(encoding="utf-16")
    try:
        head.decode("utf-8-sig")
        encoding = "utf-8-sig"
    except UnicodeDecodeError as exc:
        encoding = "cp1252" if exc.start < len(head) - 3 else "utf-8-sig"
    return path.open(encoding=encoding, errors="strict")


def percentile(sorted_values, q: float) -> float:
    """Linear-interpolation percentile (q in 0..100) of an ascending sequence."""
    if not sorted_values:
        return float("nan")
    pos = (len(sorted_values) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def split(line: str) -> list[str]:
    for sep in (",", ";", "\t"):
        if sep in line:
            return [c.strip() for c in line.split(sep)]
    return line.split()


def find_column(header: list[str], wanted: str | None) -> int:
    if wanted:
        if wanted not in header:
            raise ValueError(f"no column {wanted!r} (columns: {', '.join(header)})")
        return header.index(wanted)
    for i, name in enumerate(header):
        if re.search(r"c2m|c2c|distance", name, re.IGNORECASE):
            return i
    raise ValueError(f"no distance column found (columns: {', '.join(header)}); use --column")


def classify(
    path: Path,
    column: str | None,
    tolerance: float | tuple[float, float],
    warning: float | tuple[float, float] | None,
) -> dict:
    """Count points per class; tolerance and warning are a magnitude or (minus, plus) magnitudes."""
    tol_minus, tol_plus = tolerance if isinstance(tolerance, tuple) else (tolerance, tolerance)
    if warning is None:
        warn_minus = warn_plus = None
    else:
        warn_minus, warn_plus = warning if isinstance(warning, tuple) else (warning, warning)
    with open_text(path) as fh:
        lines = (line.strip() for line in fh)
        header = None
        counts = {"within": 0, "warning": 0, "out": 0}
        values = array("d")
        skipped = 0
        for line in lines:
            if not line:
                continue
            if header is None:
                header = split(line.lstrip("/").strip())
                idx = find_column(header, column)
                continue
            cells = split(line)
            try:
                d = float(cells[idx])
            except (ValueError, IndexError):
                skipped += 1
                continue
            if math.isnan(d):
                skipped += 1
                continue
            values.append(d)
            if -tol_minus <= d <= tol_plus:
                counts["within"] += 1
            elif warn_minus is not None and -warn_minus <= d <= warn_plus:
                counts["warning"] += 1
            else:
                counts["out"] += 1
    if header is None or not values:
        raise ValueError(f"{path} has no distance values")
    n = len(values)
    magnitudes = sorted(abs(v) for v in values)
    return {
        "file": str(path),
        "column": header[idx],
        "points": n,
        "skipped": skipped,
        "tolerance": {"minus": tol_minus, "plus": tol_plus},
        "warning": None if warn_minus is None else {"minus": warn_minus, "plus": warn_plus},
        "classes": {k: {"points": v, "percent": round(100.0 * v / n, 2)} for k, v in counts.items()},
        "min": min(values),
        "max": max(values),
        "mean": sum(values) / n,
        "rms": math.sqrt(sum(v * v for v in values) / n),
        "abs_percentiles": {f"p{q}": percentile(magnitudes, q) for q in (50, 95, 99)},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("points", type=Path, help="ASCII point file with a header and a distance column")
    parser.add_argument("--column", help="name of the distance column")
    parser.add_argument("--tolerance", type=float, help="tolerance both sides, same unit as the distances")
    parser.add_argument("--tolerance-minus", type=float, help="tolerance below the model (magnitude)")
    parser.add_argument("--tolerance-plus", type=float, help="tolerance above the model (magnitude)")
    parser.add_argument("--warning", type=float, help="limit of the warning class both sides (> tolerance)")
    parser.add_argument("--warning-minus", type=float, help="warning limit below the model (magnitude)")
    parser.add_argument("--warning-plus", type=float, help="warning limit above the model (magnitude)")
    parser.add_argument(
        "--max-out-percent",
        type=float,
        default=0.0,
        help="accept when at most this %% of points is out (default 0)",
    )
    parser.add_argument("--format", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not args.points.is_file():
        print(f"error: {args.points} not found", file=sys.stderr)
        return 2
    tol_minus = args.tolerance_minus if args.tolerance_minus is not None else args.tolerance
    tol_plus = args.tolerance_plus if args.tolerance_plus is not None else args.tolerance
    warn_minus = args.warning_minus if args.warning_minus is not None else args.warning
    warn_plus = args.warning_plus if args.warning_plus is not None else args.warning
    problems = []
    if tol_minus is None or tol_plus is None:
        problems.append("give --tolerance, or --tolerance-minus and --tolerance-plus")
    elif tol_minus <= 0 or tol_plus <= 0:
        problems.append("tolerances must be > 0")
    elif (warn_minus is None) != (warn_plus is None):
        problems.append("give both warning limits")
    elif warn_minus is not None and (warn_minus <= tol_minus or warn_plus <= tol_plus):
        problems.append("warning limits must be larger than the tolerances")
    if not 0 <= args.max_out_percent <= 100:
        problems.append("--max-out-percent must be between 0 and 100")
    if problems:
        print(f"error: {'; '.join(problems)}", file=sys.stderr)
        return 2
    warning = None if warn_minus is None else (warn_minus, warn_plus)
    try:
        result = classify(args.points, args.column, (tol_minus, tol_plus), warning)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    out_points = result["classes"]["out"]["points"]
    out_pct = result["classes"]["out"]["percent"]
    result["max_out_percent"] = args.max_out_percent
    result["accepted"] = 100.0 * out_points / result["points"] <= args.max_out_percent
    if args.format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(f"{result['points']} point(s), {result['skipped']} skipped, column {result['column']!r}")
        for name, c in result["classes"].items():
            print(f"  {name}: {c['points']} ({c['percent']} %)")
        print(
            f"  min {result['min']:.4f}, max {result['max']:.4f}, "
            f"mean {result['mean']:.4f}, rms {result['rms']:.4f}"
        )
        pct = result["abs_percentiles"]
        print(f"  |d| P50 {pct['p50']:.4f}, P95 {pct['p95']:.4f}, P99 {pct['p99']:.4f}")
        verdict = "accepted" if result["accepted"] else "NOT accepted"
        print(f"  {verdict}: {out_pct} % out, limit {args.max_out_percent} %")
    return 0 if result["accepted"] else 1


if __name__ == "__main__":
    sys.exit(main())
