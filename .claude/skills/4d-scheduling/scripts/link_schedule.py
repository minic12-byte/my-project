# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9"]
# ///
"""Link schedule tasks to IFC elements and check the links before building a 4D model.

Tasks come from a CSV exported from the scheduling tool (MS Project, Primavera P6...):
``id,name,start,finish[,selector][,type][,predecessors]``. ``type`` is ``task`` (default),
``summary``, ``milestone`` or ``loe`` (level of effort): only ``task`` rows must have
elements, so WBS summary rows, milestones and LOE activities are not reported as
task-no-elements. ``predecessors`` lists task ids separated by ``;`` (finish-to-start).
A leading weekday ("Mon 1/4/27", "Fri, 01-Jan-27") is dropped before parsing.
Dates are ISO (YYYY-MM-DD) unless ``--date-format`` gives a strptime pattern
(P6 "01-Jan-26": ``%d-%b-%y``; MS Project "1/5/26": ``%m/%d/%y``).
A time of day after the date ("01-Jan-27 08:00", "2027-01-04T17:00", "1/5/27 8:00 AM") is
dropped when the pattern has none, so P6 and MS Project exports with times parse as dates.
``--write-ifc`` sets ScheduleStart, ScheduleFinish and ScheduleDuration (elapsed calendar
days, first and last day included, DurationType ELAPSEDTIME); work-day durations need the
project calendar in the scheduling tool.
Elements are linked in one of two ways:

* ``--task-property CPset_Construction.TaskId``: each element carries the task id in a property
  (a part of an aggregate without its own value takes the value of its aggregate);
* a ``selector`` column: conditions joined by ``;`` that all must match, for example
  ``class=IfcWall;storey=Level 1`` or ``type=WAL-EXT-200`` or ``CPset_Zone.Zone=A`` or
  ``name~CORE`` or ``Pset_WallCommon.IsExternal=true``. Booleans compare case-insensitively
  and numbers by value (``Width=200`` matches 200.0). ``class=`` also matches the parts of an
  aggregate of that class (``class=IfcCurtainWall`` selects its plates and members).

Only leaf elements are linked: an aggregate (curtain wall, stair, assembly) is represented
by its parts, which take the storey of the aggregate when they have none.

Findings: duplicate-task, bad-dates, task-no-elements, unlinked-elements, unknown-predecessor,
multiple-tasks (an element linked to more than one task), unknown-task (a property value
that is not a task id), sequence (a task on a higher storey starts before a task with the
same element class on a lower storey).

``--write-ifc out.ifc`` writes a copy of the model with an IfcWorkSchedule, one IfcTask per
task (IfcTaskTime ScheduleStart/ScheduleFinish; milestones get IsMilestone), the links as
IfcRelAssignsToProduct and the predecessors as IfcRelSequence (FINISH_START, no lag). It
writes no calendar and no WBS hierarchy: the scheduling tool stays the master.

``--unlinked-out unlinked.csv`` writes every unlinked element (the findings list only the
first ten).

Cost: every element is tested against every selector (elements x tasks); expect minutes
on 100 000+ elements with thousands of selector tasks.

Examples::

    uv run scripts/link_schedule.py model.ifc tasks.csv --out links.csv
    uv run scripts/link_schedule.py model.ifc tasks.csv --task-property CPset_Construction.TaskId
    uv run scripts/link_schedule.py model.ifc p6.csv --date-format %d-%b-%y --write-ifc 4d.ifc

Exit codes: 0 clean, 1 findings, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

TASK_TYPES = {"task", "summary", "milestone", "loe"}
WEEKDAY = re.compile(r"^(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+", re.IGNORECASE)
TIME_OF_DAY = re.compile(r"[ T]+\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?(\s*[AaPp]\.?[Mm]\.?)?$")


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


def parse_date(text: str, fmt: str | None) -> date:
    text = WEEKDAY.sub("", text.strip())
    try:
        return datetime.strptime(text, fmt).date() if fmt else date.fromisoformat(text)
    except ValueError:
        bare = TIME_OF_DAY.sub("", text)
        if bare == text:
            raise
        return datetime.strptime(bare, fmt).date() if fmt else date.fromisoformat(bare)


def parse_tasks(path: Path, date_format: str | None = None) -> tuple[list[dict], list[dict]]:
    findings: list[dict] = []
    rows = list(csv.DictReader(io.StringIO(read_text(path), newline="")))
    if not rows or not {"id", "name", "start", "finish"} <= set(rows[0]):
        raise ValueError("tasks CSV needs the columns id, name, start, finish")
    seen: set[str] = set()
    tasks = []
    for row in rows:
        tid = (row.get("id") or "").strip()
        if tid in seen:
            findings.append({"rule": "duplicate-task", "detail": tid})
            continue
        seen.add(tid)
        try:
            start, finish = parse_date(row["start"], date_format), parse_date(row["finish"], date_format)
            if finish < start:
                findings.append(
                    {"rule": "bad-dates", "detail": f"{tid}: finish {finish} before start {start}"}
                )
                # Never write a reversed or negative-duration TaskTime into the IFC.
                start = finish = None
        except ValueError:
            expected = date_format or "YYYY-MM-DD"
            findings.append({"rule": "bad-dates", "detail": f"{tid}: dates must be {expected}"})
            start = finish = None
        kind = (row.get("type") or "").strip().lower() or "task"
        if kind not in TASK_TYPES:
            raise ValueError(f"task {tid}: type must be one of {', '.join(sorted(TASK_TYPES))}, not {kind!r}")
        preds = [p.strip() for p in re.split(r"[;,]", row.get("predecessors") or "") if p.strip()]
        tasks.append(
            {
                "id": tid,
                "name": row["name"],
                "start": start,
                "finish": finish,
                "selector": (row.get("selector") or "").strip(),
                "type": kind,
                "predecessors": preds,
            }
        )
    ids = {t["id"] for t in tasks}
    for task in tasks:
        for pred in task["predecessors"]:
            if pred not in ids:
                findings.append({"rule": "unknown-predecessor", "detail": f"{task['id']}: {pred}"})
    return tasks, findings


def ancestors(element) -> list:
    """The aggregates the element is a part of, nearest first."""
    import ifcopenshell.util.element as ue

    chain = []
    parent = ue.get_aggregate(element)
    while parent is not None and parent.is_a("IfcElement"):
        chain.append(parent)
        parent = ue.get_aggregate(parent)
    return chain


def storey_of(element) -> object | None:
    """The IfcBuildingStorey an element belongs to, climbing through spaces and aggregates."""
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


def element_facts(element) -> dict:
    import ifcopenshell.util.element as ue

    etype = ue.get_type(element)
    parents = ancestors(element)
    storey = storey_of(element)
    psets: dict = {}
    for source in reversed([element, *parents]):  # the element's own values win
        for name, props in ue.get_psets(source).items():
            psets.setdefault(name, {}).update(props)
    return {
        "class": element,
        "parents": parents,
        "type": etype.Name if etype else "",
        "storey": storey.Name if storey else "",
        "elevation": getattr(storey, "Elevation", None) if storey else None,
        "name": element.Name or "",
        "psets": psets,
    }


def same_value(actual, wanted: str) -> bool:
    """Compare a property value with selector text: booleans and numbers by value."""
    if isinstance(actual, bool):
        return wanted.strip().lower() == str(actual).lower()
    if isinstance(actual, (int, float)):
        try:
            return abs(float(wanted) - float(actual)) <= 1e-9 * max(1.0, abs(float(actual)))
        except ValueError:
            return False
    return actual is not None and str(actual) == wanted


def matches(facts: dict, selector: str) -> bool:
    for cond in filter(None, (c.strip() for c in selector.split(";"))):
        if "~" in cond and "=" not in cond:
            key, value = cond.split("~", 1)
            if key.strip() != "name" or value.strip().lower() not in facts["name"].lower():
                return False
            continue
        if "=" not in cond:
            raise ValueError(f"bad selector condition {cond!r}")
        key, value = (s.strip() for s in cond.split("=", 1))
        if key == "class":
            if not any(e.is_a(value) for e in [facts["class"], *facts["parents"]]):
                return False
        elif key in ("type", "storey", "name"):
            if facts[key] != value:
                return False
        elif "." in key:
            pset, prop = key.split(".", 1)
            if not same_value(facts["psets"].get(pset, {}).get(prop), value):
                return False
        else:
            raise ValueError(f"unknown selector key {key!r}")
    return True


def leaf_elements(model) -> list:
    elements = [
        e
        for e in model.by_type("IfcElement")
        if not e.is_a("IfcFeatureElement") and not e.is_a("IfcVirtualElement")
    ]
    ids = {e.id() for e in elements}

    def has_parts(e) -> bool:
        return any(p.id() in ids for rel in e.IsDecomposedBy or [] for p in rel.RelatedObjects)

    return [e for e in elements if not has_parts(e)]


def sequence_findings(tasks: list[dict], links: dict, facts_by_gid: dict) -> list[dict]:
    """Tasks on a higher storey that start before a task of the same class on a lower storey."""
    span: dict[tuple[str, str], list[float]] = {}
    for gid, tids in links.items():
        facts = facts_by_gid[gid]
        if facts["elevation"] is None:
            continue
        for tid in tids:
            key = (tid, facts["class"].is_a())
            lo_hi = span.setdefault(key, [facts["elevation"], facts["elevation"]])
            lo_hi[0], lo_hi[1] = min(lo_hi[0], facts["elevation"]), max(lo_hi[1], facts["elevation"])
    starts = {t["id"]: t["start"] for t in tasks if t["start"]}
    out = []
    for (upper, cls), (u_lo, _) in span.items():
        for (lower, cls2), (_, l_hi) in span.items():
            if cls != cls2 or upper == lower or upper not in starts or lower not in starts:
                continue
            if u_lo > l_hi and starts[upper] < starts[lower]:
                out.append(
                    {
                        "rule": "sequence",
                        "detail": f"{cls}: {upper} (higher) starts {starts[upper]} before {lower} "
                        f"(lower) starts {starts[lower]}",
                    }
                )
    return out


def write_ifc(model, tasks: list[dict], links: dict, target: Path) -> None:
    import contextlib

    # Without networkx the sequence API prints a note on stdout; keep stdout for results.
    with contextlib.redirect_stdout(sys.stderr):
        import ifcopenshell.api.sequence as seq

    schedule = seq.add_work_schedule(model, name="4D schedule")
    ifc_tasks = {}
    for task in tasks:
        ifc_task = seq.add_task(
            model,
            work_schedule=schedule,
            name=task["name"],
            identification=task["id"],
            predefined_type="CONSTRUCTION",
        )
        if task["type"] == "milestone":
            ifc_task.IsMilestone = True
        if task["start"] and task["finish"]:
            time = seq.add_task_time(model, task=ifc_task)
            seq.edit_task_time(
                model,
                task_time=time,
                attributes={
                    "ScheduleStart": f"{task['start'].isoformat()}T00:00:00",
                    "ScheduleFinish": f"{task['finish'].isoformat()}T23:59:59",
                },
            )
            # Elapsed calendar days, both ends included; set directly so no calendar is needed.
            time.DurationType = "ELAPSEDTIME"
            time.ScheduleDuration = f"P{(task['finish'] - task['start']).days + 1}D"
        ifc_tasks[task["id"]] = ifc_task
    for task in tasks:
        for pred in task["predecessors"]:
            if pred in ifc_tasks:
                seq.assign_sequence(
                    model,
                    relating_process=ifc_tasks[pred],
                    related_process=ifc_tasks[task["id"]],
                    sequence_type="FINISH_START",
                )
    for gid, tids in links.items():
        element = model.by_guid(gid)
        for tid in tids:
            # the task's output: IfcRelAssignsToProduct(RelatingProduct=element, RelatedObjects=[task])
            seq.assign_product(model, relating_product=element, related_object=ifc_tasks[tid])
    model.write(str(target))


def link(
    ifc_path: Path,
    tasks_path: Path,
    task_property: str | None,
    date_format: str | None = None,
    write_to: Path | None = None,
) -> dict:
    import ifcopenshell

    tasks, findings = parse_tasks(tasks_path, date_format)
    by_id = {t["id"]: t for t in tasks}
    model = ifcopenshell.open(str(ifc_path))
    elements = leaf_elements(model)
    links: dict[str, list[str]] = defaultdict(list)
    info = {}
    facts_by_gid = {}
    for element in elements:
        facts = element_facts(element)
        facts_by_gid[element.GlobalId] = facts
        info[element.GlobalId] = (element.is_a(), element.Name, facts["storey"])
        if task_property:
            pset, prop = task_property.split(".", 1)
            value = facts["psets"].get(pset, {}).get(prop)
            if value in (None, ""):
                continue
            if str(value) not in by_id:
                findings.append({"rule": "unknown-task", "detail": f"{element.GlobalId}: {value}"})
                continue
            links[element.GlobalId].append(str(value))
        else:
            for task in tasks:
                if task["selector"] and matches(facts, task["selector"]):
                    links[element.GlobalId].append(task["id"])

    per_task = defaultdict(int)
    for gid, tids in links.items():
        for tid in tids:
            per_task[tid] += 1
        if len(tids) > 1:
            findings.append({"rule": "multiple-tasks", "detail": f"{gid}: {', '.join(tids)}"})
    for task in tasks:
        if task["type"] == "task" and not per_task.get(task["id"]):
            findings.append({"rule": "task-no-elements", "detail": f"{task['id']} {task['name']}"})
    unlinked = [gid for gid in info if gid not in links]
    if unlinked:
        findings.append(
            {
                "rule": "unlinked-elements",
                "detail": f"{len(unlinked)} of {len(info)}: "
                + ", ".join(f"{info[g][0]} {info[g][1]}" for g in unlinked[:10]),
            }
        )
    findings += sequence_findings(tasks, links, facts_by_gid)
    rows = [
        {
            "GlobalId": gid,
            "class": info[gid][0],
            "name": info[gid][1],
            "task": tid,
            "start": str(by_id[tid]["start"] or ""),
            "finish": str(by_id[tid]["finish"] or ""),
        }
        for gid, tids in links.items()
        for tid in tids
    ]
    if write_to:
        write_ifc(model, tasks, links, write_to)
    return {
        "tasks": len(tasks),
        "elements": len(info),
        "linked": len(links),
        "per_task": dict(per_task),
        "links": rows,
        "unlinked": [
            {"GlobalId": g, "class": info[g][0], "name": info[g][1] or "", "storey": info[g][2]}
            for g in unlinked
        ],
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path)
    parser.add_argument("tasks", type=Path, help="CSV: id,name,start,finish[,selector]")
    parser.add_argument("--task-property", help="Pset.Property holding the task id on each element")
    parser.add_argument("--date-format", help="strptime pattern of the start/finish dates (default ISO)")
    parser.add_argument("--out", type=Path, help="write element-task links to this CSV")
    parser.add_argument("--unlinked-out", type=Path, help="write every unlinked element to this CSV")
    parser.add_argument("--write-ifc", type=Path, help="write a copy of the model with IfcTask links here")
    parser.add_argument("--format", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for p in (args.ifc, args.tasks):
        if not p.is_file():
            print(f"error: {p} not found", file=sys.stderr)
            return 2
    if args.task_property and "." not in args.task_property:
        print("error: --task-property must be Pset.Property", file=sys.stderr)
        return 2
    if args.write_ifc and args.write_ifc.resolve() == args.ifc.resolve():
        print("error: --write-ifc must not overwrite the input model", file=sys.stderr)
        return 2
    try:
        result = link(args.ifc, args.tasks, args.task_property, args.date_format, args.write_ifc)
    except Exception as exc:  # bad CSV, bad selector, unreadable IFC
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(
                    fh, fieldnames=["GlobalId", "class", "name", "task", "start", "finish"]
                )
                writer.writeheader()
                writer.writerows(result["links"])
        if args.unlinked_out:
            args.unlinked_out.parent.mkdir(parents=True, exist_ok=True)
            with args.unlinked_out.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=["GlobalId", "class", "name", "storey"])
                writer.writeheader()
                writer.writerows(result["unlinked"])
    except OSError as exc:
        print(f"error: cannot write output: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps({k: v for k, v in result.items() if k not in ("links", "unlinked")}, indent=2))
    else:
        print(f"{result['tasks']} task(s), {result['linked']} of {result['elements']} element(s) linked")
        for tid, n in result["per_task"].items():
            print(f"  {tid}: {n} element(s)")
        for f in result["findings"]:
            print(f"  [{f['rule']}] {f['detail']}")
        print(f"{len(result['findings'])} finding(s)")
    return 1 if result["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
