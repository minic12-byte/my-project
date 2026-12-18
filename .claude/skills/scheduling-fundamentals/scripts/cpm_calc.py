# /// script
# requires-python = ">=3.10"
# ///
"""Recalculate a CPM network from a Primavera P6 XER or Microsoft Project MSPDI XML file and
run the critical path test: delay an activity by N working days and see whether the finish
moves by N.

Forward and backward pass in working days from the data date, with FS, SS, FF and SF links
and lags. Completed activities are dropped (their links are treated as satisfied);
in-progress activities start at the data date with their remaining duration (as progress
override would). Lags are converted to days with the predecessor's hours per day.

Reports the computed finish (working days after the data date, and an approximate date on
a --workweek of 5, 6 or 7 days, no holidays), the driving path to the finish, the
activities with zero float, open ends, dangling SS/FF-only links, and for each --delay
the finish movement before and after. The finish is the latest open-end activity (one
with no successor) unless --finish names a finish milestone; a dangling activity whose
only successor is SS/FF does not drive the project finish.

Approximation, not the scheduler: one calendar per activity in working days, no holidays,
no constraints, no resource levelling, no retained-logic handling of out-of-sequence work.
When the result disagrees with P6 or MS Project, trust the tool and find out why (calendars,
constraints, scheduling options). Confirm every critical path test in the native tool.

Examples::

    uv run scripts/cpm_calc.py update07.xer
    uv run scripts/cpm_calc.py update07.xer --delay A1040=10 --delay A2210=5
    uv run scripts/cpm_calc.py project.xml --finish 120 --format json

Exit codes: 0 done (every --delay moved the finish as expected), 1 a critical path test
failed, 2 usage or read error (including a logic loop). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

HARD_P6 = {"CS_MSO", "CS_MEO", "CS_MSOB", "CS_MEOB", "CS_MANDSTART", "CS_MANDFIN"}
HARD_MSP = {"2", "3", "5", "7"}
MSP_LINK = {"0": "FF", "1": "FS", "2": "SF", "3": "SS"}
EPS = 1e-6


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
        rem = num(t.get("remain_drtn_hr_cnt"))
        if rem is None:
            rem = num(t.get("target_drtn_hr_cnt")) or 0.0
        acts.append(
            {
                "id": t.get("task_id"),
                "code": t.get("task_code"),
                "name": t.get("task_name"),
                "milestone": t.get("task_type") in ("TT_Mile", "TT_FinMile"),
                "complete": t.get("status_code") == "TK_Complete",
                "started": bool(t.get("act_start_date")) or t.get("status_code") == "TK_Active",
                "days": rem / hpd,
                "hpd": hpd,
                "hard": t.get("cstr_type") in HARD_P6 or t.get("cstr_type2") in HARD_P6,
                "tool_finish": date(t.get("early_end_date")),
            }
        )
    by_id = {a["id"]: a for a in acts}
    rels = [
        {
            "pred": r.get("pred_task_id"),
            "succ": r.get("task_id"),
            "type": (r.get("pred_type") or "PR_FS")[3:],
            "lag": (num(r.get("lag_hr_cnt")) or 0.0) / by_id[r.get("pred_task_id")]["hpd"],
        }
        for r in tables.get("TASKPRED", [])
        if r.get("task_id") in by_id and r.get("pred_task_id") in by_id
    ]
    dd = date(proj.get("last_recalc_date") or proj.get("next_data_date"))
    return {"format": "XER", "data_date": dd, "activities": acts, "relationships": rels}


def iso_hours(value: str | None) -> float | None:
    m = re.fullmatch(r"-?PT(\d+(?:\.\d+)?)H(\d+(?:\.\d+)?)M(\d+(?:\.\d+)?)S", value or "")
    if not m:
        return None
    return float(m[1]) + float(m[2]) / 60 + float(m[3]) / 3600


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

    hpd = (num(text(root, "MinutesPerDay")) or 480.0) / 60
    acts, rels = [], []
    for t in root.iter(q("Task")):
        if text(t, "Summary") == "1" or text(t, "IsNull") == "1" or text(t, "UID") == "0":
            continue
        if text(t, "Active") == "0":
            continue  # inactive tasks do not schedule
        uid = text(t, "UID")
        pct = num(text(t, "PercentComplete")) or 0.0
        rem = iso_hours(text(t, "RemainingDuration"))
        if rem is None:
            rem = (iso_hours(text(t, "Duration")) or 0.0) * (1 - pct / 100)
        acts.append(
            {
                "id": uid,
                "code": text(t, "ID"),
                "name": text(t, "Name"),
                "milestone": text(t, "Milestone") == "1",
                "complete": pct >= 100,
                "started": bool(text(t, "ActualStart")),
                "days": rem / hpd,
                "hpd": hpd,
                "hard": text(t, "ConstraintType") in HARD_MSP,
                "tool_finish": date(text(t, "Finish")),
            }
        )
        for link in t.findall(q("PredecessorLink")):
            lag_format = int(num(text(link, "LagFormat")) or 7)
            lag = (num(text(link, "LinkLag")) or 0.0) / 600 / hpd  # tenths of a minute -> days
            if lag_format % 32 in (4, 6, 8, 10, 12):
                lag = lag * hpd / 24  # elapsed time -> working days (approximation)
            rels.append(
                {
                    "pred": text(link, "PredecessorUID"),
                    "succ": uid,
                    "type": MSP_LINK.get(text(link, "Type") or "1", "FS"),
                    "lag": lag,
                }
            )
    ids = {a["id"] for a in acts}
    rels = [r for r in rels if r["pred"] in ids]
    return {
        "format": "MSPDI",
        "data_date": date(text(root, "StatusDate")),
        "activities": acts,
        "relationships": rels,
    }


def read(path: Path, project: str | None) -> dict:
    return read_xer(path, project) if path.suffix.lower() == ".xer" else read_msp(path)


def network(s: dict) -> tuple[dict, list[dict], list[str]]:
    """Open activities, the links between them and a topological order (ValueError on a loop)."""
    acts = {a["id"]: a for a in s["activities"] if not a["complete"]}
    rels = [r for r in s["relationships"] if r["pred"] in acts and r["succ"] in acts]
    indeg = {i: 0 for i in acts}
    out: dict[str, list[dict]] = {i: [] for i in acts}
    for r in rels:
        indeg[r["succ"]] += 1
        out[r["pred"]].append(r)
    queue = deque(sorted(i for i, n in indeg.items() if n == 0))
    order = []
    while queue:
        i = queue.popleft()
        order.append(i)
        for r in out[i]:
            indeg[r["succ"]] -= 1
            if indeg[r["succ"]] == 0:
                queue.append(r["succ"])
    if len(order) != len(acts):
        loop = sorted(acts[i]["code"] or i for i, n in indeg.items() if n > 0)[:10]
        raise ValueError("logic loop through " + ", ".join(map(str, loop)))
    return acts, rels, order


def end_candidates(acts: dict, rels: list[dict]) -> list[str]:
    """Open activities with no successor: the project's finish candidates.

    A dangling activity that has only an SS/FF successor is not an open end; its finish
    does not drive the project. With several open ends the latest of them is the finish.
    """
    has_successor = {r["pred"] for r in rels}
    ends = [i for i in acts if i not in has_successor]
    return ends or list(acts)


def cpm(acts: dict, rels: list[dict], order: list[str], dur: dict, finish_id: str | None = None) -> dict:
    """Forward and backward pass; returns ES, EF, LS, LF, TF and the driving predecessors."""
    preds: dict[str, list[dict]] = {i: [] for i in acts}
    succs: dict[str, list[dict]] = {i: [] for i in acts}
    for r in rels:
        preds[r["succ"]].append(r)
        succs[r["pred"]].append(r)
    es, ef = {}, {}
    for i in order:
        d = dur[i]
        start = 0.0
        if not acts[i]["started"]:  # started work begins at the data date
            for r in preds[i]:
                p = r["pred"]
                start = max(
                    start,
                    {
                        "FS": ef[p] + r["lag"],
                        "SS": es[p] + r["lag"],
                        "FF": ef[p] + r["lag"] - d,
                        "SF": es[p] + r["lag"] - d,
                    }.get(r["type"], ef[p] + r["lag"]),
                )
        es[i], ef[i] = start, start + d
    finish = ef[finish_id] if finish_id else max(ef.values(), default=0.0)
    lf, ls = {}, {}
    for i in reversed(order):
        d = dur[i]
        late = finish
        for r in succs[i]:
            j = r["succ"]
            late = min(
                late,
                {
                    "FS": ls[j] - r["lag"],
                    "SS": ls[j] - r["lag"] + d,
                    "FF": lf[j] - r["lag"],
                    "SF": lf[j] - r["lag"] + d,
                }.get(r["type"], ls[j] - r["lag"]),
            )
        lf[i], ls[i] = late, late - d
    tf = {i: ls[i] - es[i] for i in acts}
    driving = {}
    for i in acts:
        driving[i] = [
            r["pred"]
            for r in preds[i]
            if not acts[i]["started"]
            and abs(
                {
                    "FS": ef[r["pred"]] + r["lag"],
                    "SS": es[r["pred"]] + r["lag"],
                    "FF": ef[r["pred"]] + r["lag"] - dur[i],
                    "SF": es[r["pred"]] + r["lag"] - dur[i],
                }.get(r["type"], 0.0)
                - es[i]
            )
            < EPS
            and es[i] > EPS
        ]
    return {"es": es, "ef": ef, "ls": ls, "lf": lf, "tf": tf, "finish": finish, "driving": driving}


def driving_path(res: dict, end: str) -> list[str]:
    seen, stack = set(), [end]
    while stack:
        i = stack.pop()
        if i in seen:
            continue
        seen.add(i)
        stack.extend(res["driving"][i])
    return sorted(seen, key=lambda i: (res["es"][i], res["ef"][i]))


def add_workdays(start: datetime, days: float, workweek: int) -> datetime:
    whole = int(-(-days // 1)) if days > EPS else 0
    current = start
    while whole > 0:
        current += timedelta(days=1)
        if current.weekday() < workweek:
            whole -= 1
    return current


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description=" ".join(__doc__.split("\n\n")[0].split()),
        epilog="Approximates the native scheduler; confirm in P6 or MS Project.",
    )
    parser.add_argument("schedule", type=Path, help=".xer (Primavera P6) or .xml (Microsoft Project MSPDI)")
    parser.add_argument(
        "--delay",
        action="append",
        default=[],
        metavar="CODE=DAYS",
        help="critical path test: add DAYS working days to activity CODE (repeatable, tested one at a time)",
    )
    parser.add_argument(
        "--finish",
        metavar="CODE",
        help="activity ID of the finish milestone (default: latest open-end finish)",
    )
    parser.add_argument("--workweek", type=int, choices=[5, 6, 7], default=5, help="days per week for dates")
    parser.add_argument("--project", help="XER project short name when an XER holds several")
    parser.add_argument("--format", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)
    delays = []
    for item in args.delay:
        code, _, value = item.partition("=")
        try:
            days = float(value.rstrip("dD"))
        except ValueError:
            print(f"error: --delay {item!r} must be CODE=DAYS", file=sys.stderr)
            return 2
        if days <= 0:
            print(f"error: --delay {item!r}: DAYS must be positive", file=sys.stderr)
            return 2
        delays.append((code, days))
    if not args.schedule.is_file():
        print(f"error: {args.schedule} not found", file=sys.stderr)
        return 2
    try:
        s = read(args.schedule, args.project)
        acts, rels, order = network(s)
    except (OSError, ET.ParseError, ValueError) as exc:
        print(f"error: cannot schedule {args.schedule}: {exc}", file=sys.stderr)
        return 2
    if not acts:
        print("error: no open activities to schedule", file=sys.stderr)
        return 2
    by_code = {a["code"]: i for i, a in acts.items()}
    finish_id = None
    if args.finish:
        if args.finish not in by_code:
            print(f"error: --finish {args.finish!r} is not an open activity", file=sys.stderr)
            return 2
        finish_id = by_code[args.finish]
    hard = sum(a["hard"] for a in acts.values())
    if hard:
        print(f"warning: {hard} hard constraint(s) ignored; the tool's dates may differ", file=sys.stderr)
    dur = {i: a["days"] for i, a in acts.items()}
    ends = end_candidates(acts, rels)
    base = cpm(acts, rels, order, dur, finish_id)
    if finish_id:
        end = finish_id
    else:
        end = max(ends, key=lambda i: (base["ef"][i], acts[i]["milestone"]))
        base = cpm(acts, rels, order, dur, end)
    path = driving_path(base, end)
    dd = s["data_date"]
    tool_finish = max((a["tool_finish"] for a in acts.values() if a["tool_finish"]), default=None)
    tests, failed = [], False
    for code, days in delays:
        if code not in by_code:
            print(f"error: --delay activity {code!r} is not an open activity", file=sys.stderr)
            return 2
        i = by_code[code]
        changed = dict(dur)
        changed[i] += days
        after = cpm(acts, rels, order, changed, finish_id)
        if finish_id:
            after_end = finish_id
        else:
            after_end = max(ends, key=lambda j: (after["ef"][j], acts[j]["milestone"]))
            after = cpm(acts, rels, order, changed, after_end)
        moved = round(after["finish"] - base["finish"], 2)
        expected = round(max(0.0, days - max(base["tf"][i], 0.0)), 2)
        ok = abs(moved - expected) < 0.01
        failed |= not ok
        tests.append(
            {
                "activity": code,
                "delay_days": days,
                "total_float_days": round(base["tf"][i], 2),
                "critical": base["tf"][i] <= EPS,
                "finish_moved_days": moved,
                "expected_days": expected,
                "pass": ok,
            }
        )
    in_types: dict[str, set[str]] = {}
    out_types: dict[str, set[str]] = {}
    for r in rels:
        in_types.setdefault(r["succ"], set()).add(r["type"])
        out_types.setdefault(r["pred"], set()).add(r["type"])
    dangling_starts = sorted(
        acts[i]["code"]
        for i in acts
        if i in in_types and not in_types[i] & {"FS", "SS"} and not acts[i]["started"]
    )
    dangling_finishes = sorted(
        acts[i]["code"] for i in acts if i in out_types and not out_types[i] & {"FS", "FF"}
    )
    result = {
        "format": s["format"],
        "data_date": dd.isoformat() if dd else None,
        "open_activities": len(acts),
        "finish_activity": acts[end]["code"],
        "finish_workdays": round(base["finish"], 2),
        "finish_date_approx": add_workdays(dd, base["finish"], args.workweek).date().isoformat()
        if dd
        else None,
        "tool_finish": tool_finish.date().isoformat() if tool_finish else None,
        "driving_path": [
            {
                "code": acts[i]["code"],
                "name": acts[i]["name"],
                "es": round(base["es"][i], 2),
                "ef": round(base["ef"][i], 2),
            }
            for i in path
        ],
        "zero_float": sorted(acts[i]["code"] for i in acts if base["tf"][i] <= EPS),
        "open_ends": sorted(
            acts[i]["code"]
            for i in acts
            if not any(r["succ"] == i for r in rels)
            and not acts[i]["started"]
            or not any(r["pred"] == i for r in rels)
            and i != end
        ),
        # FF-only incoming and SS-only outgoing links leave an activity dangling: its start
        # is not driven or its finish drives nothing, though it has a relationship.
        "dangling": sorted(set(dangling_starts) | set(dangling_finishes)),
        "dangling_starts": dangling_starts,
        "dangling_finishes": dangling_finishes,
        "critical_path_tests": tests,
    }
    if args.format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(
            f"{args.schedule} ({s['format']}): {len(acts)} open activities, data date {result['data_date']}"
        )
        print(
            f"computed finish: {result['finish_workdays']} working days after the data date "
            f"(~{result['finish_date_approx']} on a {args.workweek}-day week, no holidays); "
            f"tool's stored finish {result['tool_finish']}"
        )
        print(f"driving path to {result['finish_activity']} ({len(path)} activities):")
        for p in result["driving_path"]:
            print(f"  {p['code']:<12} {p['name']}  [{p['es']:g} - {p['ef']:g}]")
        if result["open_ends"]:
            print(f"open ends ({len(result['open_ends'])}): {', '.join(map(str, result['open_ends'][:20]))}")
        if result["dangling_starts"] or result["dangling_finishes"]:
            print(
                "dangling (SS/FF only): "
                f"starts {', '.join(map(str, result['dangling_starts'])) or '-'}; "
                f"finishes {', '.join(map(str, result['dangling_finishes'])) or '-'}"
            )
        for t in tests:
            mark = "PASS" if t["pass"] else "FAIL"
            print(
                f"{mark}  delay {t['activity']} by {t['delay_days']:g} d (TF {t['total_float_days']:g} d): "
                f"finish moved {t['finish_moved_days']:g} d, expected {t['expected_days']:g} d"
            )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
