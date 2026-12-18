# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Price a quantity takeoff CSV with a rates CSV and compare it with a previous estimate.

Inputs:

* the takeoff CSV from ``qto_from_ifc.py --csv`` (one row per group, quantity columns with
  their SI unit suffix such as ``NetVolume_m3``), or any CSV with a key column and quantity
  columns;
* a rates CSV with the columns ``key,quantity,code,description,unit,rate,source,date``:
  ``key`` is the value of the takeoff column chosen with ``--key`` (a type name, a
  classification code or a cost code), ``quantity`` names the takeoff column to price (or
  ``count``), ``unit`` is the bill unit (m, m2, m3, kg, t, nr) and must agree with the
  column's suffix (kg columns may be priced per t). A key can have several rate rows (for
  example concrete by m3 and formwork by m2).

An optional ``currency`` column in the rates CSV is carried to the priced lines; rates in
more than one currency are reported (amounts in different currencies are never added
silently, but the total is still their plain sum: convert first).

Findings: unmapped (a takeoff row with no rate), unit-mismatch, no-quantity (the rate names
a column that is empty or missing), no-source (a rate without source or date), unused-rate,
zero-rate (a rate of 0 is a placeholder, not a price: the line is left unpriced),
mixed-currency, stale-rate (with ``--base-date YYYY-MM``: a rate dated more than
``--max-age`` months, default 12, before the estimate's base date; escalate it with a named
index), bad-rate-date (a date that is not ISO YYYY-MM or YYYY-MM-DD, with ``--base-date``).

``--compare previous.csv`` reads an earlier ``--out`` file of this script and reports, per
key and code, the quantity and amount change, largest first.

``--adjustments adj.csv`` adds percentage lines after the measured items, in file order:
columns ``code,description,percent[,base]`` where ``base`` is ``measured`` (percent of the
measured total, the default; for preliminaries) or ``running`` (percent of the measured
total plus the adjustments above it; for contingency and escalation). They are written with
key ``(adjustment)``, the base amount as quantity, unit ``%`` and the percent as rate.

Numbers: a comma is read as a thousands separator only when nothing else makes sense
(``1,234,567`` or ``1,234.5``). A value such as ``1,5`` or ``1,234`` is refused: ``1,234``
is 1.234 in a decimal-comma file and 1234 in a thousands-comma file, a factor of 1000.
Give ``--decimal-comma`` (``1.234,5``) or ``--thousands-comma`` (``1,234``) to say which.
Text files may be UTF-8 (with or without BOM), UTF-16 with BOM, or cp1252.

Examples::

    uv run scripts/cost_from_qto.py qto.csv rates.csv --key type --out estimate.csv
    uv run scripts/cost_from_qto.py qto.csv rates.csv --key type --compare estimate-rev1.csv --format json
    uv run scripts/cost_from_qto.py qto.csv rates.csv --adjustments adj.csv --out estimate.csv

Exit codes: 0 every row priced, 1 findings, 2 usage or input error.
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
from datetime import date
from pathlib import Path

RATE_COLUMNS = {"key", "quantity", "code", "description", "unit", "rate", "source", "date"}
OUT_FIELDS = [
    "key",
    "code",
    "description",
    "quantity_column",
    "quantity",
    "unit",
    "rate",
    "amount",
    "source",
    "date",
    "currency",
]
SUFFIX_UNITS = {"_m": {"m"}, "_m2": {"m2"}, "_m3": {"m3"}, "_kg": {"kg", "t"}}
THOUSANDS = re.compile(r"^[-+]?\d{1,3}(,\d{3})+(\.\d+)?$")
ONE_GROUP = re.compile(r"^[-+]?\d{1,3},\d{3}$")  # 1,234: thousands or decimal? cannot tell
COMMA_MODE = ""  # "", "decimal" or "thousands"; set by --decimal-comma / --thousands-comma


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


def read_csv(path: Path) -> list[dict]:
    return list(csv.DictReader(io.StringIO(read_text(path), newline="")))


def number(text) -> float | None:
    """A float, None for empty or non-numeric text; ValueError for an ambiguous comma."""
    s = str(text if text is not None else "").strip().replace(" ", "")
    if not s:
        return None
    if COMMA_MODE == "decimal":
        s = s.replace(".", "").replace(",", ".")
    elif COMMA_MODE == "thousands":
        s = s.replace(",", "")
    elif "," in s:
        if ONE_GROUP.match(s):
            raise ValueError(
                f"ambiguous number {text!r}: 1000x apart in decimal-comma and thousands-comma files; "
                "give --decimal-comma or --thousands-comma"
            )
        if THOUSANDS.match(s):
            s = s.replace(",", "")
        elif re.fullmatch(r"[-+]?[\d.,]+", s):
            raise ValueError(
                f"ambiguous number {text!r}: use --decimal-comma if the comma is the decimal mark"
            )
    try:
        return float(s)
    except ValueError:
        return None


def column_units(column: str) -> set[str]:
    if column == "count":
        return {"nr", "no", "ea", "each", "item"}
    for suffix in sorted(SUFFIX_UNITS, key=len, reverse=True):
        if column.endswith(suffix):
            return SUFFIX_UNITS[suffix]
    return set()


def price(qto: list[dict], rates: list[dict], key: str) -> tuple[list[dict], list[dict]]:
    if qto and key not in qto[0]:
        raise ValueError(f"takeoff CSV has no column {key!r} (columns: {', '.join(qto[0])})")
    by_key: dict[str, list[dict]] = defaultdict(list)
    for rate in rates:
        by_key[rate["key"].strip()].append(rate)
    quantities: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in qto:
        for column, value in row.items():
            v = number(value)
            if column != key and v is not None:
                quantities[row[key].strip()][column] += v
    lines, findings = [], []
    for k in sorted(quantities):
        if k not in by_key:
            findings.append({"rule": "unmapped", "detail": f"{key}={k}"})
            continue
        for rate in by_key[k]:
            column, unit = rate["quantity"].strip(), rate["unit"].strip()
            allowed = column_units(column)
            if allowed and unit.lower() not in allowed:
                findings.append(
                    {"rule": "unit-mismatch", "detail": f"{k} {rate['code']}: {column} priced per {unit}"}
                )
                continue
            if not (rate.get("source") or "").strip() or not (rate.get("date") or "").strip():
                findings.append(
                    {"rule": "no-source", "detail": f"{k} {rate['code']}: rate without source or date"}
                )
            qty = quantities[k].get(column)
            rate_value = number(rate["rate"])
            if qty is None:
                findings.append(
                    {"rule": "no-quantity", "detail": f"{k} {rate['code']}: no {column} in the takeoff"}
                )
                continue
            if rate_value is None:
                raise ValueError(f"rate for {k} {rate['code']} is not a number: {rate['rate']!r}")
            if rate_value == 0:
                findings.append(
                    {
                        "rule": "zero-rate",
                        "detail": f"{k} {rate['code']}: rate 0 is a placeholder, left unpriced",
                    }
                )
                continue
            if unit.lower() == "t" and column.endswith("_kg"):
                qty /= 1000.0
            lines.append(
                {
                    "key": k,
                    "code": rate["code"].strip(),
                    "description": rate.get("description", "").strip(),
                    "quantity_column": column,
                    "quantity": round(qty, 6),
                    "unit": unit,
                    "rate": rate_value,
                    "amount": round(qty * rate_value, 2),
                    "source": (rate.get("source") or "").strip(),
                    "date": (rate.get("date") or "").strip(),
                    "currency": (rate.get("currency") or "").strip().upper(),
                }
            )
    for k in sorted(set(by_key) - set(quantities)):
        findings.append({"rule": "unused-rate", "detail": f"{key}={k}"})
    return lines, findings


def adjustments(lines: list[dict], rows: list[dict]) -> list[dict]:
    """Percentage lines on the measured total (base measured) or the running total."""
    if rows and not {"code", "percent"} <= set(rows[0]):
        raise ValueError("adjustments CSV needs the columns code,description,percent[,base]")
    measured = sum(line["amount"] for line in lines)
    running = measured
    out = []
    for n, row in enumerate(rows, start=2):
        percent = number(row.get("percent"))
        base_kind = (row.get("base") or "measured").strip().lower()
        if percent is None or base_kind not in ("measured", "running"):
            raise ValueError(f"adjustments line {n}: percent must be a number and base measured or running")
        base = measured if base_kind == "measured" else running
        amount = round(base * percent / 100, 2)
        running += amount
        out.append(
            {
                "key": "(adjustment)",
                "code": (row.get("code") or "").strip(),
                "description": (row.get("description") or "").strip(),
                "quantity_column": f"{base_kind} total",
                "quantity": round(base, 2),
                "unit": "%",
                "rate": percent,
                "amount": amount,
                "source": (row.get("source") or "").strip(),
                "date": (row.get("date") or "").strip(),
                "currency": "",
            }
        )
    return out


def month(text: str) -> tuple[int, int]:
    """(year, month) of an ISO YYYY-MM or YYYY-MM-DD date; ValueError otherwise."""
    text = text.strip()
    if re.fullmatch(r"\d{4}-\d{2}", text):
        text += "-01"
    d = date.fromisoformat(text)
    return d.year, d.month


def rate_findings(lines: list[dict], rates: list[dict], base_date: str | None, max_age: int) -> list[dict]:
    """mixed-currency (over the whole rates file), and with a base date stale-rate and bad-rate-date."""
    findings = []
    currencies = sorted({(r.get("currency") or "").strip().upper() for r in rates} - {""})
    if len(currencies) > 1:
        findings.append(
            {"rule": "mixed-currency", "detail": f"{', '.join(currencies)}: convert to one currency first"}
        )
    if base_date:
        by, bm = month(base_date)
        for line in lines:
            if not line["date"]:
                continue  # already reported as no-source
            try:
                y, m = month(line["date"])
            except ValueError:
                findings.append(
                    {"rule": "bad-rate-date", "detail": f"{line['key']} {line['code']}: {line['date']!r}"}
                )
                continue
            age = (by - y) * 12 + (bm - m)
            if age > max_age:
                findings.append(
                    {
                        "rule": "stale-rate",
                        "detail": f"{line['key']} {line['code']}: dated {line['date']}, {age} months "
                        f"before the base date {base_date}; escalate with a named index",
                    }
                )
    return findings


def compare(lines: list[dict], previous: list[dict]) -> list[dict]:
    def index(rows):
        out = {}
        for r in rows:
            out[(r["key"], r["code"])] = (number(r["quantity"]) or 0.0, number(r["amount"]) or 0.0)
        return out

    now, before = index(lines), index(previous)
    deltas = []
    for item in sorted(set(now) | set(before)):
        q1, a1 = now.get(item, (0.0, 0.0))
        q0, a0 = before.get(item, (0.0, 0.0))
        if abs(a1 - a0) < 0.005 and abs(q1 - q0) < 1e-9:
            continue
        deltas.append(
            {
                "key": item[0],
                "code": item[1],
                "quantity_before": q0,
                "quantity_now": q1,
                "amount_before": round(a0, 2),
                "amount_now": round(a1, 2),
                "amount_change": round(a1 - a0, 2),
                "status": "new" if item not in before else "removed" if item not in now else "changed",
            }
        )
    return sorted(deltas, key=lambda d: -abs(d["amount_change"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("qto", type=Path, help="takeoff CSV (qto_from_ifc.py --csv)")
    parser.add_argument(
        "rates", type=Path, help="rates CSV: key,quantity,code,description,unit,rate,source,date"
    )
    parser.add_argument("--key", default="type", help="takeoff column that rates are keyed on (default type)")
    parser.add_argument("--compare", type=Path, help="previous --out CSV of this script")
    parser.add_argument("--out", type=Path, help="write the priced lines to this CSV")
    parser.add_argument(
        "--adjustments", type=Path, help="CSV of percentage lines: code,description,percent[,base]"
    )
    commas = parser.add_mutually_exclusive_group()
    commas.add_argument("--decimal-comma", action="store_true", help="numbers use a decimal comma (1.234,5)")
    commas.add_argument(
        "--thousands-comma", action="store_true", help="a comma is a thousands separator (1,234 = 1234)"
    )
    parser.add_argument("--base-date", help="price base date of the estimate, YYYY-MM (enables stale-rate)")
    parser.add_argument(
        "--max-age", type=int, default=12, help="months a rate may predate --base-date (default 12)"
    )
    parser.add_argument("--format", choices=["table", "json"], default="table")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    global COMMA_MODE
    COMMA_MODE = "decimal" if args.decimal_comma else "thousands" if args.thousands_comma else ""
    if args.base_date:
        try:
            month(args.base_date)
        except ValueError:
            print(f"error: --base-date must be YYYY-MM, not {args.base_date!r}", file=sys.stderr)
            return 2
    if args.max_age < 0:
        print("error: --max-age must be >= 0", file=sys.stderr)
        return 2
    for p in (args.qto, args.rates, args.compare, args.adjustments):
        if p is not None and not p.is_file():
            print(f"error: {p} not found", file=sys.stderr)
            return 2
    try:
        rates = read_csv(args.rates)
        if not rates or not RATE_COLUMNS <= set(rates[0]):
            raise ValueError(f"rates CSV needs the columns {', '.join(sorted(RATE_COLUMNS))}")
        lines, findings = price(read_csv(args.qto), rates, args.key)
        findings += rate_findings(lines, rates, args.base_date, args.max_age)
        subtotals: dict[str, float] = defaultdict(float)
        for line in lines:
            subtotals[line["key"]] += line["amount"]
        measured_total = round(sum(line["amount"] for line in lines), 2)
        if args.adjustments:
            lines += adjustments(lines, read_csv(args.adjustments))
        deltas = compare(lines, read_csv(args.compare)) if args.compare else None
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    total = round(sum(line["amount"] for line in lines), 2)
    if args.out:
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=OUT_FIELDS)
                writer.writeheader()
                writer.writerows(lines)
        except OSError as exc:
            print(f"error: cannot write {args.out}: {exc}", file=sys.stderr)
            return 2
    currencies = sorted({line["currency"] for line in lines if line["currency"]})
    result = {
        "lines": lines,
        "subtotals": {k: round(v, 2) for k, v in sorted(subtotals.items())},
        "measured_total": measured_total,
        "total": total,
        "currency": currencies[0] if len(currencies) == 1 else None,
        "base_date": args.base_date,
        "findings": findings,
    }
    if deltas is not None:
        result["changes"] = deltas
    if args.format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(" | ".join(OUT_FIELDS))
        for line in lines:
            print(" | ".join(str(line[c]) for c in OUT_FIELDS))
        for k, v in result["subtotals"].items():
            print(f"subtotal {k}: {v}")
        unit = f" {result['currency']}" if result["currency"] else ""
        if total != measured_total:
            print(f"measured total: {measured_total}{unit}")
        print(f"total: {total}{unit}" + (f" (price base {args.base_date})" if args.base_date else ""))
        for d in deltas or []:
            print(f"  [{d['status']}] {d['key']} {d['code']}: {d['amount_before']} -> {d['amount_now']}")
        for f in findings:
            print(f"  [{f['rule']}] {f['detail']}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
