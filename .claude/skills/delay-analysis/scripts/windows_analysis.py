# /// script
# requires-python = ">=3.10"
# ///
"""Contemporaneous windows analysis helper: the mechanical part of a windows / period
analysis over consecutive schedule updates (Primavera P6 XER or Microsoft Project MSPDI XML).

For each window between two consecutive data dates it reports: forecast completion at the
start and end of the window and the delay (or recovery) in calendar days; the critical path
at the start of the window (P6 driving path flags when present, else the open activities
with the lowest total float) and which of those activities slipped most during the window;
activities that joined or left the critical path; and a reconciliation that the window
delays add up to the total movement of completion.

It does not attribute responsibility, does not reschedule, and does not check that the
updates are reliable: an analyst must review each window, correct and record any update
errors on a copy, and tie each slip to events and records (see SKILL.md).

Examples::

    uv run scripts/windows_analysis.py UPD01.xer UPD02.xer UPD03.xer UPD04.xer
    uv run scripts/windows_analysis.py UPD*.xer --milestone M900 --format json > windows.json

Exit codes: 0 report written, 2 usage or read error. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

MSP_LINK = {"0": "FF", "1": "FS", "2": "SF", "3": "SS"}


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
    cal_hours = {c.get("clndr_id"): num(c.get("day_hr_cnt")) for c in tables.get("CALENDAR", [])}
    acts = []
    for t in tables["TASK"]:
        if (pid and t.get("proj_id") and t.get("proj_id") != pid) or t.get("task_type") in (
            "TT_WBS",
            "TT_LOE",
        ):
            continue
        hpd = cal_hours.get(t.get("clndr_id")) or 8.0
        tf = num(t.get("total_float_hr_cnt"))
        acts.append(
            {
                "id": t.get("task_id"),
                "code": t.get("task_code"),
                "name": t.get("task_name"),
                "milestone": t.get("task_type") in ("TT_Mile", "TT_FinMile"),
                "complete": t.get("status_code") == "TK_Complete",
                "start": date(t.get("act_start_date") or t.get("early_start_date")),
                "finish": date(t.get("act_end_date") or t.get("early_end_date")),
                "act_end": date(t.get("act_end_date")),
                "float_days": tf / hpd if tf is not None else None,
                "driving": t.get("driving_path_flag") == "Y",
            }
        )
    ids = {a["id"] for a in acts}
    code = {a["id"]: a["code"] for a in acts}
    rels = {
        (code[r.get("pred_task_id")], code[r.get("task_id")], (r.get("pred_type") or "")[3:])
        for r in tables.get("TASKPRED", [])
        if r.get("task_id") in ids and r.get("pred_task_id") in ids
    }
    dd = date(proj.get("last_recalc_date") or proj.get("next_data_date"))
    return {"format": "XER", "data_date": dd, "activities": acts, "relationships": rels}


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
    acts, links = [], []
    for t in root.iter(q("Task")):
        if text(t, "Summary") == "1" or text(t, "IsNull") == "1" or text(t, "UID") == "0":
            continue
        if text(t, "Active") == "0":
            continue  # inactive tasks do not schedule; they stay in the XML
        uid = text(t, "UID")
        slack = num(text(t, "TotalSlack"))
        acts.append(
            {
                "id": uid,
                "code": uid,  # Unique ID survives row moves; ID renumbers between updates
                "name": text(t, "Name"),
                "milestone": text(t, "Milestone") == "1",
                "complete": (num(text(t, "PercentComplete")) or 0) >= 100,
                "start": date(text(t, "ActualStart") or text(t, "Start")),
                "finish": date(text(t, "ActualFinish") or text(t, "Finish")),
                "act_end": date(text(t, "ActualFinish")),
                "float_days": slack / 10 / mpd if slack is not None else None,
                "driving": False,
            }
        )
        for link in t.findall(q("PredecessorLink")):
            links.append((text(link, "PredecessorUID"), uid, MSP_LINK.get(text(link, "Type") or "1", "FS")))
    ids = {a["id"] for a in acts}
    rels = {r for r in links if r[0] in ids}
    return {
        "format": "MSPDI",
        "data_date": date(text(root, "StatusDate")),
        "activities": acts,
        "relationships": rels,
    }


def read(path: Path, project: str | None) -> dict:
    s = read_xer(path, project) if path.suffix.lower() == ".xer" else read_msp(path)
    s["path"] = path
    if not s["data_date"]:
        raise ValueError("no data date / status date")
    return s


def load_all(paths: list[Path], project: str | None) -> list[dict]:
    schedules = []
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"{path} not found")
        schedules.append(read(path, project))
    order = sorted(schedules, key=lambda s: s["data_date"])
    if [s["path"] for s in order] != [s["path"] for s in schedules]:
        print("warning: files given out of data-date order; sorted by data date", file=sys.stderr)
    dates = [s["data_date"] for s in order]
    if len(set(dates)) != len(dates):
        raise ValueError("two files share a data date")
    return order


def completion(s: dict, milestone: str | None) -> datetime | None:
    if milestone:
        for a in s["activities"]:
            if a["code"] == milestone:
                return a["finish"]
        return None
    finishes = [a["finish"] for a in s["activities"] if a["finish"]]
    return max(finishes) if finishes else None


def critical_codes(s: dict) -> set:
    """Driving path flags when the XER has them, else open activities with the lowest total float."""
    open_acts = [a for a in s["activities"] if not a["complete"]]
    flagged = {a["code"] for a in open_acts if a["driving"]}
    if flagged:
        return flagged
    floats = [a["float_days"] for a in open_acts if a["float_days"] is not None]
    if not floats:
        return set()
    low = min(floats)
    return {a["code"] for a in open_acts if a["float_days"] is not None and a["float_days"] <= low + 0.001}


def days(a: datetime | None, b: datetime | None) -> float | None:
    return round((b - a).total_seconds() / 86400, 1) if a and b else None


def windows(updates: list[dict], milestone: str | None, top: int) -> dict:
    out = []
    for before, after in zip(updates, updates[1:], strict=False):
        f0, f1 = completion(before, milestone), completion(after, milestone)
        crit0, crit1 = critical_codes(before), critical_codes(after)
        by0 = {a["code"]: a for a in before["activities"]}
        by1 = {a["code"]: a for a in after["activities"]}
        slips = []
        for code in crit0:
            a0, a1 = by0.get(code), by1.get(code)
            if a0 and a1 and a0["finish"] and a1["finish"]:
                slips.append(
                    {
                        "code": code,
                        "name": a1["name"],
                        "finish_slip_days": days(a0["finish"], a1["finish"]),
                        "complete_at_end": a1["complete"],
                    }
                )
            elif a0 and not a1:
                slips.append(
                    {"code": code, "name": a0["name"], "finish_slip_days": None, "complete_at_end": None}
                )
        slips.sort(key=lambda r: -(r["finish_slip_days"] or 0))
        out.append(
            {
                "window": f"{before['path'].name} -> {after['path'].name}",
                "start": before["data_date"].date().isoformat(),
                "end": after["data_date"].date().isoformat(),
                "completion_start": f0.date().isoformat() if f0 else None,
                "completion_end": f1.date().isoformat() if f1 else None,
                "delay_days": days(f0, f1),
                "critical_at_start": len(crit0),
                "critical_joined": sorted(crit1 - crit0),
                "critical_left": sorted(crit0 - crit1),
                "critical_slips": slips[:top],
            }
        )
    first, last = completion(updates[0], milestone), completion(updates[-1], milestone)
    known = [w["delay_days"] for w in out if w["delay_days"] is not None]
    total = days(first, last)
    return {
        "milestone": milestone or "latest finish",
        "windows": out,
        "reconciliation": {
            "total_movement_days": total,
            "sum_of_windows_days": round(sum(known), 1),
            "delays_days": round(sum(d for d in known if d > 0), 1),
            "recoveries_days": round(sum(d for d in known if d < 0), 1),
            "reconciles": total is not None and len(known) == len(out) and abs(sum(known) - total) < 0.05,
        },
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=" ".join(__doc__.split("\n\n")[0].split()))
    parser.add_argument("updates", type=Path, nargs="+", help="two or more updates (.xer or MSPDI .xml)")
    parser.add_argument(
        "--milestone", metavar="CODE", help="activity ID of the completion or key-date milestone"
    )
    parser.add_argument(
        "--top", type=int, default=5, help="critical activities to list per window (default 5)"
    )
    parser.add_argument("--project", help="XER project short name when an XER holds several")
    parser.add_argument("--format", choices=["table", "json", "csv"], default="table")
    args = parser.parse_args(argv)
    if len(args.updates) < 2:
        print("error: give at least two updates", file=sys.stderr)
        return 2
    try:
        updates = load_all(args.updates, args.project)
    except (OSError, ET.ParseError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    missing = [s["path"].name for s in updates if args.milestone and not completion(s, args.milestone)]
    if args.milestone and len(missing) == len(updates):
        print(f"error: milestone {args.milestone!r} not found in any update", file=sys.stderr)
        return 2
    if missing:
        print(f"warning: milestone {args.milestone!r} missing in {', '.join(missing)}", file=sys.stderr)
    result = windows(updates, args.milestone, args.top)
    if args.format == "json":
        print(json.dumps(result, indent=2))
    elif args.format == "csv":
        w = csv.writer(sys.stdout, lineterminator="\n")
        w.writerow(
            ["window", "start", "end", "completion_start", "completion_end", "delay_days", "critical_slips"]
        )
        for x in result["windows"]:
            slips = "; ".join(f"{s['code']} {s['finish_slip_days']}" for s in x["critical_slips"])
            w.writerow(
                [
                    x["window"],
                    x["start"],
                    x["end"],
                    x["completion_start"],
                    x["completion_end"],
                    x["delay_days"],
                    slips,
                ]
            )
    else:
        for x in result["windows"]:
            print(
                f"{x['start']} -> {x['end']}: completion {x['completion_start']} -> {x['completion_end']} "
                f"({x['delay_days']:+g} d)"
                if x["delay_days"] is not None
                else f"{x['start']} -> {x['end']}: n/a"
            )
            for s in x["critical_slips"]:
                slip = "gone" if s["finish_slip_days"] is None else f"{s['finish_slip_days']:+g} d"
                print(f"    {s['code']:<12} {s['name']}: finish {slip}")
            if x["critical_joined"] or x["critical_left"]:
                print(
                    f"    path joined: {', '.join(x['critical_joined']) or '-'}; "
                    f"left: {', '.join(x['critical_left']) or '-'}"
                )
        rec = result["reconciliation"]
        print(
            f"total movement {rec['total_movement_days']} d = windows {rec['sum_of_windows_days']} d "
            f"(delays {rec['delays_days']}, recoveries {rec['recoveries_days']}): "
            f"{'reconciles' if rec['reconciles'] else 'DOES NOT reconcile'}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
