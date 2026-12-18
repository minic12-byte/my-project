# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9"]
# ///
"""Write element progress from a CSV into an IFC property set.

The CSV has a ``GlobalId`` column and one column per property, for example
``GlobalId,Status,ActualStart,ActualFinish,UpdatedBy,UpdatedOn``. Every other column is
written as a property of ``--pset`` (default ``CPset_Progress``; the ``Pset_`` prefix is
reserved for buildingSMART sets): ActualStart, ActualFinish and UpdatedOn as IfcDate or
IfcDateTime (IFC4 and later; text in IFC2X3), everything else as IfcLabel. Empty cells
are skipped. ``--status-values`` lists the
allowed Status values; anything else is reported.

Findings: unknown-guid (a CSV row whose GlobalId is not in the model), bad-status,
duplicate-guid, bad-date, finish-before-start and future-date (after ``--data-date``; both
rows are not written: they are data errors, not progress), status-without-date (a status
from ``--finished-statuses``, default Installed, Inspected, Accepted, without
ActualFinish; written, but reported). When a GlobalId appears in several rows, the newest
row is kept: the one with the latest ``UpdatedOn`` (ISO date or date-time), else the last
row of the file. ``--history`` treats repeated GlobalIds as a normal append-only log (no
duplicate-guid finding). Text input may be UTF-8, UTF-16 with BOM or cp1252.

``--tasks`` also writes actual dates to the 4D schedule: for every IfcTask assigned to the
updated elements (IfcRelAssignsToProduct, as ``link_schedule.py --write-ifc`` writes them),
IfcTaskTime.ActualStart is the earliest ActualStart of its elements, and ActualFinish the
latest ActualFinish once every element of the task has one (otherwise it is left empty
and the task is listed as ``tasks_open``). Dates are ISO (``2027-01-04`` or
``2027-01-04T08:00``).

The model is never overwritten: the result goes to ``--output`` (``--dry-run`` writes
nothing).

Examples::

    uv run scripts/progress_to_ifc.py model.ifc progress.csv -o model-progress.ifc
    uv run scripts/progress_to_ifc.py model.ifc progress.csv -o out.ifc \\
        --status-values "Not started,In progress,Installed,Inspected,Accepted"
    uv run scripts/progress_to_ifc.py model-4d.ifc progress.csv -o out.ifc --tasks

Exit codes: 0 all rows written, 1 findings (valid rows are still written), 2 usage or input error.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path

DATE_COLUMNS = ("ActualStart", "ActualFinish", "UpdatedOn")


def read_text(path: Path) -> str:
    """UTF-8 (BOM or not), UTF-16 with BOM, else cp1252; NFC. ValueError when undecodable."""
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = raw.decode("cp1252")
            except UnicodeDecodeError as exc:
                raise ValueError(f"{path}: cannot decode as UTF-8, UTF-16 or cp1252") from exc
    return unicodedata.normalize("NFC", text)


def iso(text: str | None) -> datetime | None:
    """ISO date or date-time; None when empty. ValueError when not ISO."""
    text = (text or "").strip()
    if not text:
        return None
    if len(text) == 10:
        return datetime.combine(date.fromisoformat(text), datetime.min.time())
    return datetime.fromisoformat(text)


def newest_rows(rows: list[dict], findings: list[dict], history: bool = False) -> list[dict]:
    """One row per GlobalId: the latest UpdatedOn, else the last one in the file."""
    chosen: dict[str, tuple[int, dict]] = {}
    for n, row in enumerate(rows, start=2):
        gid = (row.get("GlobalId") or "").strip()
        if gid not in chosen:
            chosen[gid] = (n, row)
            continue
        old_n, old = chosen[gid]
        try:
            new_dt = iso(row.get("UpdatedOn"))
        except ValueError:
            new_dt = None
        try:
            old_dt = iso(old.get("UpdatedOn"))
        except ValueError:
            old_dt = None
        newer = (new_dt or datetime.min) >= (old_dt or datetime.min)
        if newer:
            chosen[gid] = (n, row)
        kept = chosen[gid][0]
        if history:
            continue
        findings.append(
            {"rule": "duplicate-guid", "detail": f"{gid}: lines {old_n} and {n}, kept line {kept}"}
        )
    return [row for _, row in sorted(chosen.values(), key=lambda item: item[0])]


def write_task_times(
    model, dates: dict[str, tuple[datetime | None, datetime | None]], pset_name: str
) -> dict:
    """Actual start and finish on the IfcTasks assigned to the updated elements."""
    import ifcopenshell.util.element as ue

    tasks: dict[int, object] = {}
    for gid in dates:
        element = model.by_guid(gid)
        for rel in getattr(element, "ReferencedBy", None) or []:
            if rel.is_a("IfcRelAssignsToProduct"):
                for obj in rel.RelatedObjects:
                    if obj.is_a("IfcTask"):
                        tasks[obj.id()] = obj
    written, still_open = [], []
    for task in tasks.values():
        products = [
            rel.RelatingProduct
            for rel in getattr(task, "HasAssignments", None) or []
            if rel.is_a("IfcRelAssignsToProduct")
        ]
        starts, finishes = [], []
        for product in products:
            start, finish = dates.get(product.GlobalId, (None, None))
            if start is None or finish is None:
                props = ue.get_pset(product, pset_name) or {}
                start = start or (iso(props.get("ActualStart")) if props.get("ActualStart") else None)
                finish = finish or (iso(props.get("ActualFinish")) if props.get("ActualFinish") else None)
            if start:
                starts.append(start)
            finishes.append(finish)
        if not starts:
            continue
        time = task.TaskTime or model.createIfcTaskTime()
        task.TaskTime = time
        time.ActualStart = min(starts).isoformat(timespec="seconds")
        if finishes and all(finishes):
            time.ActualFinish = max(finishes).isoformat(timespec="seconds")
        else:
            time.ActualFinish = None
            still_open.append(task.Identification or task.Name or task.GlobalId)
        written.append(task.Identification or task.Name or task.GlobalId)
    return {"tasks_updated": sorted(written), "tasks_open": sorted(still_open)}


def date_logic(
    gid: str, row: dict, data_date: datetime | None, finished: set[str]
) -> tuple[list[dict], bool]:
    """Findings on the dates of one row, and whether the row is an error (not written)."""
    found, error = [], False
    start, finish = iso(row.get("ActualStart")), iso(row.get("ActualFinish"))
    if start and finish and finish < start:
        found.append(
            {"rule": "finish-before-start", "detail": f"{gid}: {finish.date()} before {start.date()}"}
        )
        error = True
    if data_date is not None:
        late = [c for c in DATE_COLUMNS if (iso(row.get(c)) or datetime.min) > data_date]
        if late:
            found.append(
                {
                    "rule": "future-date",
                    "detail": f"{gid}: {', '.join(late)} after the data date {data_date.date()}",
                }
            )
            error = True
    status = (row.get("Status") or "").strip()
    if status in finished and not finish:
        found.append({"rule": "status-without-date", "detail": f"{gid}: {status!r} without ActualFinish"})
    return found, error


def typed(model, column: str, value: str):
    """IfcDate / IfcDateTime for date columns (IFC4+), else the text itself (IfcLabel)."""
    if column not in DATE_COLUMNS or model.schema == "IFC2X3":
        return value
    return model.create_entity("IfcDate" if len(value) == 10 else "IfcDateTime", value)


def apply(
    ifc: Path,
    table: Path,
    pset_name: str,
    allowed: set[str] | None,
    output: Path | None,
    tasks: bool = False,
    data_date: datetime | None = None,
    finished: set[str] | None = None,
    history: bool = False,
) -> dict:
    import ifcopenshell
    import ifcopenshell.api.pset
    import ifcopenshell.util.element as ue

    rows = list(csv.DictReader(io.StringIO(read_text(table), newline="")))
    if not rows or "GlobalId" not in rows[0]:
        raise ValueError("progress CSV needs a GlobalId column")
    model = ifcopenshell.open(str(ifc))
    findings, updated = [], 0
    dates: dict[str, tuple[datetime | None, datetime | None]] = {}
    total = len(rows)
    finished = finished if finished is not None else {"Installed", "Inspected", "Accepted"}
    for row in newest_rows(rows, findings, history):
        gid = (row.get("GlobalId") or "").strip()
        try:
            element = model.by_guid(gid)
        except RuntimeError:
            element = None
        if element is None:
            findings.append({"rule": "unknown-guid", "detail": gid})
            continue
        status = (row.get("Status") or "").strip()
        if allowed is not None and status and status not in allowed:
            findings.append({"rule": "bad-status", "detail": f"{gid}: {status!r}"})
            continue
        try:
            start, finish = iso(row.get("ActualStart")), iso(row.get("ActualFinish"))
            iso(row.get("UpdatedOn"))  # validated here even when --data-date is not used
        except ValueError:
            findings.append(
                {
                    "rule": "bad-date",
                    "detail": f"{gid}: ActualStart, ActualFinish and UpdatedOn must be ISO dates",
                }
            )
            continue
        dates[gid] = (start, finish)
        found, error = date_logic(gid, row, data_date, finished)
        findings += found
        if error:
            dates.pop(gid, None)
            continue
        props = {
            k: typed(model, k, v.strip()) for k, v in row.items() if k and k != "GlobalId" and v and v.strip()
        }
        if not props:
            continue
        existing = ue.get_pset(element, pset_name)
        pset = (
            model.by_id(existing["id"])
            if existing
            else ifcopenshell.api.pset.add_pset(model, product=element, name=pset_name)
        )
        ifcopenshell.api.pset.edit_pset(model, pset=pset, properties=props)
        updated += 1
    result = {"rows": total, "updated": updated, "pset": pset_name, "findings": findings}
    if tasks:
        result.update(write_task_times(model, dates, pset_name))
        if not result["tasks_updated"]:
            print(
                "warning: --tasks: no IfcTask with actual dates is assigned to these elements",
                file=sys.stderr,
            )
    if output is not None:
        model.write(str(output))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path)
    parser.add_argument("csv", type=Path, help="CSV: GlobalId,Status,ActualStart,ActualFinish,...")
    parser.add_argument("-o", "--output", type=Path, help="output .ifc (required unless --dry-run)")
    parser.add_argument("--pset", default="CPset_Progress", help="property set name (default CPset_Progress)")
    parser.add_argument("--status-values", help="comma-separated allowed Status values")
    parser.add_argument("--data-date", help="ISO data date of the update: later dates are future-date errors")
    parser.add_argument(
        "--finished-statuses",
        default="Installed,Inspected,Accepted",
        help="statuses that need an ActualFinish (default Installed,Inspected,Accepted)",
    )
    parser.add_argument(
        "--history", action="store_true", help="the CSV is an append-only log: repeated GlobalIds are normal"
    )
    parser.add_argument("--dry-run", action="store_true", help="check the CSV, write nothing")
    parser.add_argument(
        "--tasks",
        action="store_true",
        help="also write IfcTaskTime.ActualStart/ActualFinish of the linked tasks",
    )
    parser.add_argument("--format", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for p in (args.ifc, args.csv):
        if not p.is_file():
            print(f"error: {p} not found", file=sys.stderr)
            return 2
    if not args.dry_run and args.output is None:
        print("error: give --output (or --dry-run)", file=sys.stderr)
        return 2
    if args.output is not None and args.output.resolve() == args.ifc.resolve():
        print("error: --output must not overwrite the input model", file=sys.stderr)
        return 2
    if args.pset.startswith("Pset_"):
        print("warning: the Pset_ prefix is reserved for buildingSMART property sets", file=sys.stderr)
    allowed = {s.strip() for s in args.status_values.split(",")} if args.status_values else None
    try:
        data_date = iso(args.data_date)
    except ValueError:
        print(f"error: --data-date must be an ISO date, not {args.data_date!r}", file=sys.stderr)
        return 2
    if data_date is not None and len(args.data_date.strip()) == 10:
        data_date = data_date.replace(hour=23, minute=59, second=59)
    finished = {s.strip() for s in args.finished_statuses.split(",") if s.strip()}
    try:
        result = apply(
            args.ifc,
            args.csv,
            args.pset,
            allowed,
            None if args.dry_run else args.output,
            args.tasks,
            data_date,
            finished,
            args.history,
        )
    except Exception as exc:  # bad CSV, unreadable IFC
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(f"{result['updated']} of {result['rows']} row(s) written to {result['pset']}")
        if args.tasks:
            print(f"  tasks with actual dates: {', '.join(result['tasks_updated']) or 'none'}")
            if result["tasks_open"]:
                print(f"  tasks not finished (no ActualFinish yet): {', '.join(result['tasks_open'])}")
        for f in result["findings"]:
            print(f"  [{f['rule']}] {f['detail']}")
    return 1 if result["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
