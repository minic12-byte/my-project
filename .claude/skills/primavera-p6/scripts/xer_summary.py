# /// script
# requires-python = ">=3.10"
# ///
"""Summarise a Primavera P6 XER file before using it: P6 version and export date, projects
and data dates, schedule options, calendars, activity code types, user-defined fields,
resources, activity counts by type and status, and relationships that leave the project.

Answers "what did they schedule with, and what global data will this import bring?" in
one run. Schedule options come from the SCHEDOPTIONS and PROJECT tables; fields the script
does not know are listed with their raw XER names. Calendar exception counts are read from
the calendar data string and are approximate.

Examples::

    uv run scripts/xer_summary.py received.xer
    uv run scripts/xer_summary.py received.xer --project DEMO --format json

Exit codes: 0 summary written, 2 usage or read error. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

# Known option fields (XER column -> label, after Oracle's XER data map). Values printed as stored..
OPTION_LABELS = {
    "critical_path_type": "Critical activities defined by",
    "critical_drtn_hr_cnt": "Critical if total float <= (hours)",
    "sched_retained_logic": "Out-of-sequence: retained logic",
    "sched_progress_override": "Out-of-sequence: progress override",
    "sched_outer_depend_type": "Relationships to other projects",
    "sched_open_critical_flag": "Make open-ended activities critical",
    "sched_lag_early_start_flag": "Start-to-start lag from early start",
    "sched_float_type": "Compute total float as",
    "sched_calendar_on_relationship_lag": "Calendar for relationship lag",
    "sched_use_expect_end_flag": "Use expected finish dates",
    "enable_multiple_longest_path_calc": "Calculate multiple float paths",
    "use_total_float_multiple_longest_paths": "Multiple float paths by total float",
    "max_multiple_longest_path": "Number of float paths",
    "level_all_rsrc_flag": "Level all resources",
    "def_duration_type": "Default duration type",
    "def_complete_pct_type": "Default % complete type",
    "def_task_type": "Default activity type",
}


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


def parse(path: Path) -> tuple[list[str], dict[str, list[dict]]]:
    header: list[str] = []
    tables: dict[str, list[dict]] = {}
    current, fields = None, []
    for line in read_text(path).splitlines():
        parts = line.split("\t")
        if parts[0] == "ERMHDR":
            header = parts[1:]
        elif parts[0] == "%T" and len(parts) > 1:
            current = parts[1]
            tables[current] = []
        elif parts[0] == "%F":
            fields = parts[1:]
        elif parts[0] == "%R" and current:
            tables[current].append(dict(zip(fields, parts[1:], strict=False)))
    if "TASK" not in tables and "PROJECT" not in tables:
        raise ValueError("no PROJECT or TASK table: not a P6 XER export")
    return header, tables


def summarise(header: list[str], tables: dict[str, list[dict]], project: str | None) -> dict:
    projects = tables.get("PROJECT", [])
    if project:
        projects = [p for p in projects if p.get("proj_short_name") == project]
        if not projects:
            raise ValueError(f"project {project!r} not in the XER")
    pids = {p.get("proj_id") for p in projects}
    in_scope = lambda row: not pids or row.get("proj_id") in pids or not row.get("proj_id")  # noqa: E731
    options = {p.get("proj_id"): p for p in tables.get("SCHEDOPTIONS", [])}
    proj_out = []
    for p in projects:
        opts = {**{k: v for k, v in p.items() if k in OPTION_LABELS}, **options.get(p.get("proj_id"), {})}
        opts.pop("proj_id", None)
        opts.pop("schedoptions_id", None)
        proj_out.append(
            {
                "short_name": p.get("proj_short_name"),
                "data_date": p.get("last_recalc_date") or p.get("next_data_date"),
                "planned_start": p.get("plan_start_date"),
                "must_finish_by": p.get("plan_end_date") or None,
                "scheduled_finish": p.get("scd_end_date"),
                "options": {OPTION_LABELS.get(k, k): v for k, v in sorted(opts.items()) if v != ""},
            }
        )
    tasks = [t for t in tables.get("TASK", []) if in_scope(t)]
    task_ids = {t.get("task_id") for t in tasks}
    used_cals = {t.get("clndr_id") for t in tasks}
    calendars = [
        {
            "name": c.get("clndr_name"),
            "type": c.get("clndr_type"),
            "hours_per_day": c.get("day_hr_cnt"),
            "used_by_activities": c.get("clndr_id") in used_cals,
            "exception_days_approx": len(re.findall(r"\(d\|\d{5}\)", c.get("clndr_data") or "")),
        }
        for c in tables.get("CALENDAR", [])
    ]
    code_types = [
        {"name": a.get("actv_code_type"), "scope": a.get("actv_code_type_scope")}
        for a in tables.get("ACTVTYPE", [])
        if in_scope(a)
    ]
    udfs = [
        {"table": u.get("table_name"), "label": u.get("udf_type_label")} for u in tables.get("UDFTYPE", [])
    ]
    external = [
        r
        for r in tables.get("TASKPRED", [])
        if (r.get("task_id") in task_ids) != (r.get("pred_task_id") in task_ids)
        or (r.get("proj_id") and r.get("pred_proj_id") and r.get("proj_id") != r.get("pred_proj_id"))
    ]
    warnings = []
    globals_ = [c["name"] for c in calendars if c["type"] == "CA_Base"]
    if globals_:
        warnings.append(
            f"{len(globals_)} global calendar(s) travel with the XER and can overwrite the receiver's"
        )
    global_codes = [c["name"] for c in code_types if c["scope"] == "AS_Global"]
    if global_codes:
        warnings.append(f"{len(global_codes)} global activity code type(s) travel with the XER")
    if external:
        warnings.append(f"{len(external)} relationship(s) to activities outside the exported project(s)")
    if len(projects) > 1:
        warnings.append(f"{len(projects)} projects in one file: scripts need --project")
    return {
        "p6_version": header[0] if header else None,
        "export_date": header[1] if len(header) > 1 else None,
        "exported_by": header[3] if len(header) > 3 else None,
        "projects": proj_out,
        "activities": len(tasks),
        "activities_by_type": dict(sorted(Counter(t.get("task_type") for t in tasks).items())),
        "activities_by_status": dict(sorted(Counter(t.get("status_code") for t in tasks).items())),
        "relationships": sum(r.get("task_id") in task_ids for r in tables.get("TASKPRED", [])),
        "external_relationships": len(external),
        "calendars": calendars,
        "activity_code_types": code_types,
        "udfs": udfs,
        "resources": len(tables.get("RSRC", [])),
        "resource_assignments": sum(a.get("task_id") in task_ids for a in tables.get("TASKRSRC", [])),
        "tables": sorted(tables),
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=" ".join(__doc__.split("\n\n")[0].split()))
    parser.add_argument("xer", type=Path, help="Primavera P6 .xer export")
    parser.add_argument("--project", help="limit to one project short name")
    parser.add_argument("--format", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)
    if not args.xer.is_file():
        print(f"error: {args.xer} not found", file=sys.stderr)
        return 2
    try:
        result = summarise(*parse(args.xer), args.project)
    except (OSError, ValueError) as exc:
        print(f"error: cannot read {args.xer}: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(result, indent=2))
        return 0
    print(f"{args.xer}: P6 version {result['p6_version']}, exported {result['export_date']}")
    for p in result["projects"]:
        print(f"project {p['short_name']}: data date {p['data_date']}, finish {p['scheduled_finish']}")
        for k, v in p["options"].items():
            print(f"    {k}: {v}")
    print(
        f"activities {result['activities']} {result['activities_by_type']}; "
        f"relationships {result['relationships']} (external {result['external_relationships']})"
    )
    print(f"status {result['activities_by_status']}")
    for c in result["calendars"]:
        used = "used" if c["used_by_activities"] else "unused"
        print(
            f"calendar {c['name']} [{c['type']}] {c['hours_per_day']} h/d, "
            f"~{c['exception_days_approx']} exception days, {used}"
        )
    for c in result["activity_code_types"]:
        print(f"activity code {c['name']} [{c['scope']}]")
    for u in result["udfs"]:
        print(f"UDF {u['table']}: {u['label']}")
    print(f"resources {result['resources']}, assignments {result['resource_assignments']}")
    for w in result["warnings"]:
        print(f"warning: {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
