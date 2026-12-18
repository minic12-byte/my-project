# /// script
# requires-python = ">=3.10"
# ///
"""Compare two schedules (Primavera P6 XER or Microsoft Project MSPDI XML) after a
conversion or between two updates.

Reports, for source and target: activity, milestone and relationship counts, relationships
by type, constraints by type, calendars, project start and finish, data date; then
activities missing on either side, relationships added or removed (pair, type and lag),
activities that joined or left the critical set (incomplete, total float <= 0), and matched
activities whose start, finish or total float differ by more than --tolerance-days.

Activities are matched by --match:
  code  P6 Activity ID (task_code) / Microsoft Project ID; use when IDs survived the move
  name  activity name; use when IDs were renumbered. Names used more than once on a side
        are not paired: they are warned about and listed as unmatched

--mode decides what counts as a difference (and so the exit code):
  conversion  everything listed above, including dates, float and the data date
  update      two updates of one schedule: dates, float and data date are expected to move
              and are reported only; the exit code reflects scope and logic changes
              (activities, relationships, constraints, calendars) that need a change log

Constraints use one vocabulary for both formats (the Microsoft Project names): P6 Start
On and Mandatory Start both count as must-start-on, as a conversion maps them (likewise
Finish On / Mandatory Finish). The P6 secondary constraint (cstr_type2) is counted too.
Level-of-effort activities are kept (a conversion must carry them); WBS summaries and MS
Project summary tasks are left out.

Limits: compares stored values; it does not reschedule. Calendars are compared by name and
hours per day (MSPDI has one project-level MinutesPerDay, not one per calendar), not by
working days or holidays. MSPDI lags in elapsed or percent formats are compared in raw
working-time units.

Examples::

    uv run scripts/schedule_compare.py source.xer converted.xml --match name
    uv run scripts/schedule_compare.py upd06.xer upd07.xer --mode update
    uv run scripts/schedule_compare.py upd06.xer upd07.xer --mode update --format json

Exit codes: 0 no differences, 1 differences found, 2 usage or read error. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

# One vocabulary for both formats, so a correct P6 <-> MSPDI conversion compares equal.
P6_CONSTRAINT = {
    "CS_MSO": "must-start-on",
    "CS_MANDSTART": "must-start-on",
    "CS_MEO": "must-finish-on",
    "CS_MANDFIN": "must-finish-on",
    "CS_MSOA": "start-no-earlier-than",
    "CS_MSOB": "start-no-later-than",
    "CS_MEOA": "finish-no-earlier-than",
    "CS_MEOB": "finish-no-later-than",
    "CS_ALAP": "as-late-as-possible",
}
MSP_CONSTRAINT = {
    "1": "as-late-as-possible",
    "2": "must-start-on",
    "3": "must-finish-on",
    "4": "start-no-earlier-than",
    "5": "start-no-later-than",
    "6": "finish-no-earlier-than",
    "7": "finish-no-later-than",
}
MSP_LINK = {"0": "FF", "1": "FS", "2": "SF", "3": "SS"}
STRUCTURE = ("activities", "milestones", "relationships", "relationship_types", "constraints", "calendars")
DATES = ("start", "finish", "data_date")


def num(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def date(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value[:19] if "T" in value else value, fmt)
        except ValueError:
            continue
    return None


def read_text(path: Path) -> str:
    """UTF-8 (with or without BOM), UTF-16 with BOM, else cp1252; NFC-normalised."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    elif raw.startswith(b"\xef\xbb\xbf"):
        text = raw[3:].decode("utf-8")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
    return unicodedata.normalize("NFC", text)


def read_xer(path: Path, project: str | None) -> dict:
    tables: dict[str, list[dict]] = {}
    current, fields = None, []
    for line in read_text(path).splitlines():
        parts = line.split("\t")
        if parts[0] == "%T" and len(parts) > 1:
            current = parts[1]
            tables[current] = []
        elif parts[0] == "%F":
            fields = parts[1:]
        elif parts[0] == "%R" and current:
            tables[current].append(dict(zip(fields, parts[1:], strict=False)))
    if "TASK" not in tables:
        raise ValueError("no TASK table: not a P6 XER export")
    projects = tables.get("PROJECT") or [{}]
    names = ", ".join(p.get("proj_short_name") or "?" for p in projects)
    if project:
        projects = [p for p in projects if p.get("proj_short_name") == project]
        if not projects:
            raise ValueError(f"project {project!r} not in the XER (projects: {names})")
    elif len(projects) > 1:
        raise ValueError(f"the XER holds several projects ({names}); choose one with --project")
    proj = projects[0]
    pid = proj.get("proj_id")
    cals = tables.get("CALENDAR", [])
    cal_hours = {c.get("clndr_id"): num(c.get("day_hr_cnt")) for c in cals}
    acts = []
    for t in tables["TASK"]:
        if (pid and t.get("proj_id") and t.get("proj_id") != pid) or t.get("task_type") == "TT_WBS":
            continue
        tf = num(t.get("total_float_hr_cnt"))
        hpd = cal_hours.get(t.get("clndr_id")) or 8.0
        acts.append(
            {
                "id": t.get("task_id"),
                "code": t.get("task_code"),
                "name": t.get("task_name"),
                "milestone": t.get("task_type") in ("TT_Mile", "TT_FinMile"),
                "complete": t.get("status_code") == "TK_Complete",
                "hpd": hpd,
                "start": date(
                    t.get("act_start_date") or t.get("early_start_date") or t.get("target_start_date")
                ),
                "finish": date(t.get("act_end_date") or t.get("early_end_date") or t.get("target_end_date")),
                "float_days": tf / hpd if tf is not None else None,
                "constraints": [
                    P6_CONSTRAINT.get(c, c) for c in (t.get("cstr_type"), t.get("cstr_type2")) if c
                ],
            }
        )
    by_id = {a["id"]: a for a in acts}
    rels = [
        (
            r.get("pred_task_id"),
            r.get("task_id"),
            (r.get("pred_type") or "")[3:],
            round((num(r.get("lag_hr_cnt")) or 0.0) / by_id[r.get("pred_task_id")]["hpd"], 1),
        )
        for r in tables.get("TASKPRED", [])
        if r.get("task_id") in by_id and r.get("pred_task_id") in by_id
    ]
    used = {t.get("clndr_id") for t in tables["TASK"] if not pid or t.get("proj_id") == pid}
    calendars = sorted(
        f"{c.get('clndr_name')} ({num(c.get('day_hr_cnt')) or 0:g} h/d)"
        for c in cals
        if c.get("clndr_id") in used
    )
    dd = date(proj.get("last_recalc_date") or proj.get("next_data_date"))
    return {
        "format": "XER",
        "data_date": dd,
        "activities": acts,
        "relationships": rels,
        "calendars": calendars,
    }


def read_msp(path: Path) -> dict:
    root = ET.parse(path).getroot()
    if root.tag.rsplit("}", 1)[-1] != "Project":
        raise ValueError("root element is not a Microsoft Project XML Project")
    ns = root.tag[1:].split("}")[0] if root.tag.startswith("{") else ""

    def q(tag: str) -> str:
        return f"{{{ns}}}{tag}" if ns else tag

    def text(node, tag):
        el = node.find(q(tag))
        if el is None or el.text is None:
            return None
        return unicodedata.normalize("NFC", el.text)

    mpd = num(text(root, "MinutesPerDay")) or 480.0
    hpd = mpd / 60
    acts, rels = [], []
    used_calendars = set()
    default_calendar = text(root, "CalendarUID")
    if default_calendar:
        used_calendars.add(default_calendar)
    for t in root.iter(q("Task")):
        if text(t, "Summary") == "1" or text(t, "IsNull") == "1" or text(t, "UID") == "0":
            continue
        if text(t, "Active") == "0":
            continue  # inactive tasks do not schedule; they stay in the XML
        if text(t, "CalendarUID"):
            used_calendars.add(text(t, "CalendarUID"))
        uid = text(t, "UID")
        slack = num(text(t, "TotalSlack"))  # tenths of a minute
        acts.append(
            {
                "id": uid,
                "code": text(t, "ID"),
                "name": text(t, "Name"),
                "milestone": text(t, "Milestone") == "1",
                "complete": (num(text(t, "PercentComplete")) or 0) >= 100,
                "start": date(text(t, "ActualStart") or text(t, "Start")),
                "finish": date(text(t, "ActualFinish") or text(t, "Finish")),
                "float_days": slack / 10 / mpd if slack is not None else None,
                "constraints": [c for c in [MSP_CONSTRAINT.get(text(t, "ConstraintType") or "0")] if c],
            }
        )
        for link in t.findall(q("PredecessorLink")):
            lag_days = round((num(text(link, "LinkLag")) or 0.0) / 10 / mpd, 1)
            rels.append(
                (text(link, "PredecessorUID"), uid, MSP_LINK.get(text(link, "Type") or "1", "FS"), lag_days)
            )
    ids = {a["id"] for a in acts}
    rels = [r for r in rels if r[0] in ids]
    calendars = sorted(
        f"{text(c, 'Name')} ({hpd:g} h/d)"
        for c in root.iter(q("Calendar"))
        if text(c, "IsBaseCalendar") in ("1", None)
        and text(c, "Name")
        and (not used_calendars or text(c, "UID") in used_calendars)
    )
    return {
        "format": "MSPDI",
        "data_date": date(text(root, "StatusDate")),
        "activities": acts,
        "relationships": rels,
        "calendars": calendars,
    }


def read(path: Path, project: str | None) -> dict:
    return read_xer(path, project) if path.suffix.lower() == ".xer" else read_msp(path)


def summary(s: dict) -> dict:
    acts = s["activities"]
    starts = [a["start"] for a in acts if a["start"]]
    finishes = [a["finish"] for a in acts if a["finish"]]
    iso = lambda d: d.isoformat(sep=" ", timespec="minutes") if d else None  # noqa: E731
    return {
        "format": s["format"],
        "activities": len(acts),
        "milestones": sum(a["milestone"] for a in acts),
        "relationships": len(s["relationships"]),
        "relationship_types": dict(sorted(Counter(r[2] for r in s["relationships"]).items())),
        "constraints": dict(sorted(Counter(c for a in acts for c in a["constraints"]).items())),
        "calendars": s.get("calendars", []),
        "start": iso(min(starts) if starts else None),
        "finish": iso(max(finishes) if finishes else None),
        "data_date": iso(s["data_date"]),
    }


def critical(s: dict) -> set:
    return {
        a["id"]
        for a in s["activities"]
        if not a["complete"] and a["float_days"] is not None and a["float_days"] <= 0.001
    }


def compare(a: dict, b: dict, key: str, tol: float, mode: str = "conversion") -> dict:
    def index(s: dict) -> tuple[dict, list[str]]:
        counts = Counter(act[key] for act in s["activities"])
        dupes = sorted(str(k) for k, n in counts.items() if n > 1)
        return {act[key]: act for act in s["activities"] if counts[act[key]] == 1}, dupes

    (ia, dupes_a), (ib, dupes_b) = index(a), index(b)
    for side, dupes in (("source", dupes_a), ("target", dupes_b)):
        if dupes:
            print(
                f"warning: {len(dupes)} {key}(s) used more than once in the {side}, not paired: "
                + ", ".join(dupes[:10]),
                file=sys.stderr,
            )
    diffs = []
    for k in ia.keys() & ib.keys():
        x, y = ia[k], ib[k]
        row = {"key": k, "name": x["name"]}
        for field in ("start", "finish"):
            if x[field] and y[field]:
                delta = (y[field] - x[field]).total_seconds() / 86400
                if abs(delta) > tol:
                    row[f"{field}_days"] = round(delta, 2)
            elif bool(x[field]) != bool(y[field]):
                row[f"{field}_days"] = "missing"
        if x["float_days"] is not None and y["float_days"] is not None:
            delta = y["float_days"] - x["float_days"]
            if abs(delta) > tol:
                row["float_days"] = round(delta, 2)
        if len(row) > 2:
            diffs.append(row)

    def rel_set(s: dict, idx: dict) -> set:
        keys = {act["id"]: k for k, act in idx.items()}
        return {
            (str(keys[p]), str(keys[q]), t, lag)
            for p, q, t, lag in s["relationships"]
            if p in keys and q in keys
        }

    ra, rb = rel_set(a, ia), rel_set(b, ib)
    fmt = lambda r: f"{r[0]} -> {r[1]} {r[2]} {r[3]:+g}d"  # noqa: E731
    key_of = lambda s, idx: {act["id"]: k for k, act in idx.items()}  # noqa: E731
    ka, kb = key_of(a, ia), key_of(b, ib)
    ca = {str(ka[i]) for i in critical(a) if i in ka}
    cb = {str(kb[i]) for i in critical(b) if i in kb}
    sa, sb = summary(a), summary(b)
    fields = STRUCTURE + (() if mode == "update" else DATES)
    totals = [f for f in fields if sa[f] != sb[f]]
    return {
        "mode": mode,
        "source": sa,
        "target": sb,
        "totals_differ": totals,
        "only_in_source": sorted(str(k) for k in ia.keys() - ib.keys() if str(k) not in dupes_b),
        "only_in_target": sorted(str(k) for k in ib.keys() - ia.keys() if str(k) not in dupes_a),
        "unmatched_duplicates": sorted(set(dupes_a) | set(dupes_b)),
        "relationships_removed": sorted(fmt(r) for r in ra - rb),
        "relationships_added": sorted(fmt(r) for r in rb - ra),
        "critical_left": sorted(ca - cb),
        "critical_joined": sorted(cb - ca),
        "finish_movement_days": (
            round((date(sb["finish"]) - date(sa["finish"])).total_seconds() / 86400, 2)
            if sa["finish"] and sb["finish"]
            else None
        ),
        "differences": sorted(diffs, key=lambda r: str(r["key"])),
    }


def show(value) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in value.items()) or "-"
    if isinstance(value, list):
        return f"{len(value)}: " + "; ".join(value) if value else "-"
    return str(value)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description=" ".join(__doc__.split("\n\n")[0].split()),
        epilog="Exit codes: 0 no differences, 1 differences found, 2 usage or read error.",
    )
    parser.add_argument("source", type=Path, help="source (or earlier update) schedule (.xer or MSPDI .xml)")
    parser.add_argument("target", type=Path, help="target (or later update) schedule (.xer or MSPDI .xml)")
    parser.add_argument("--match", choices=["code", "name"], default="code", help="how to pair activities")
    parser.add_argument(
        "--mode",
        choices=["conversion", "update"],
        default="conversion",
        help="update: dates and float are expected to move; exit 1 only on scope or logic changes",
    )
    parser.add_argument(
        "--tolerance-days", type=float, default=1.0, help="report differences above this (days)"
    )
    parser.add_argument("--project", help="XER project short name when an XER holds several")
    parser.add_argument("--format", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)
    schedules = []
    for path in (args.source, args.target):
        if not path.is_file():
            print(f"error: {path} not found", file=sys.stderr)
            return 2
        try:
            schedules.append(read(path, args.project))
        except (OSError, ET.ParseError, ValueError) as exc:
            print(f"error: cannot read {path}: {exc}", file=sys.stderr)
            return 2
        if not schedules[-1]["activities"]:
            print(f"warning: no activities in {path}", file=sys.stderr)
    if args.mode == "update" and schedules[0]["data_date"] and schedules[1]["data_date"]:
        if schedules[1]["data_date"] < schedules[0]["data_date"]:
            print(
                "warning: the target's data date is earlier than the source's; arguments swapped?",
                file=sys.stderr,
            )
    result = compare(*schedules, args.match, args.tolerance_days, args.mode)
    if args.format == "json":
        print(json.dumps(result, indent=2, default=str))
    else:
        sa, sb = result["source"], result["target"]
        print(f"mode: {args.mode}")
        print(f"{'':<20} {'source':<34} target")
        for field in sa:
            mark = "  *" if field in result["totals_differ"] else ""
            print(f"{field:<20} {show(sa[field]):<34} {show(sb[field])}{mark}")
        if result["finish_movement_days"] is not None:
            print(f"project finish moved {result['finish_movement_days']:+g} day(s)")
        for side in (
            "only_in_source",
            "only_in_target",
            "unmatched_duplicates",
            "relationships_removed",
            "relationships_added",
            "critical_left",
            "critical_joined",
        ):
            if result[side]:
                print(f"{side.replace('_', ' ')}: {len(result[side])}: {', '.join(result[side][:20])}")
        print(f"activities differing by more than {args.tolerance_days} day(s): {len(result['differences'])}")
        for row in result["differences"][:50]:
            details = ", ".join(f"{k} {v}" for k, v in row.items() if k not in ("key", "name"))
            print(f"  {row['key']} {row['name']}: {details}")
    found = (
        result["totals_differ"]
        or result["only_in_source"]
        or result["only_in_target"]
        or result["unmatched_duplicates"]
        or result["relationships_removed"]
        or result["relationships_added"]
    )
    if args.mode == "conversion":
        found = found or result["differences"] or result["critical_left"] or result["critical_joined"]
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
