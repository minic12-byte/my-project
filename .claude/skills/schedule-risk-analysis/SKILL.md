---
name: schedule-risk-analysis
description: "Runs a quantitative schedule risk analysis (QSRA) on a CPM schedule - why a deterministic date is optimistic (merge bias), three-point duration ranges, risk events with probability and impact, Monte Carlo simulation, P50/P80 confidence dates, the chance of meeting a target, criticality index, schedule contingency and how to report it - with a script that simulates a Primavera P6 XER or Microsoft Project MSPDI XML schedule. Use when the user asks how likely a completion date is, wants P50 or P80 dates, a Monte Carlo of the programme, schedule contingency for a contract or funding date, or a risk-adjusted schedule. Not for building or fixing the network (scheduling-fundamentals), DCMA checks (schedule-quality-check) or delay claims (delay-analysis)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Schedule risk analysis

A CPM date assumes every duration is exactly right. Where paths merge, the merge point
waits for the latest of several uncertain paths (**merge bias**), so the deterministic date
usually sits well below P50. A QSRA puts a probability on the dates.

## 1. Fix the network first

Run `schedule-quality-check` and the critical path test (`scheduling-fundamentals`) before
any simulation. Open ends, hard constraints and leads make the result meaningless: an open
end cannot push the finish, a hard constraint hides every risk behind it. Simulate a copy
with hard constraints removed and report that you did.

## 2. Ranges and risk events

* **Uncertainty (ranges):** three-point remaining durations (min, most likely, max) per
  activity, from the people who own the work, in workshops. Ask for the max first
  ("what would it take to double?"), then the min, to reduce anchoring.
* **Risk events:** discrete events from the risk register with a probability and an
  impact range, mapped to the activity they hit (ground conditions, late design, permit).
  Do not double count: a range covers normal variability, a risk event something that
  may or may not happen.
* **Correlation:** related work (all concrete, all one subcontractor) does not vary
  independently. Independent sampling cancels out and makes the spread too narrow;
  model correlation in a full tool or widen the ranges of related work together.
* Typical starting ranges where no data exists: 0.95 / 1.0 / 1.25 of remaining duration;
  replace them with elicited values for the driving and near-critical paths.

## 3. Run the simulation

```
uv run scripts/qsra.py update07.xer --default-range 0.95,1,1.25 --iterations 2000
uv run scripts/qsra.py update07.xer --ranges ranges.csv --risks risks.csv --target 2027-12-31 --finish M900
uv run scripts/qsra.py project.xml --ranges ranges.csv --format json --seed 7 > qsra.json
```

`scripts/qsra.py` samples triangular durations and risk events, runs a forward and
backward pass per iteration and reports the deterministic finish and its percentile,
P10/P50/P80/P90 finish (working days and approximate dates), the chance of meeting
`--target`, risk occurrence and the **criticality index** (share of iterations an
activity is on the driving path). The finish is the latest open-end activity (one with
no successor) unless `--finish` names a milestone; a dangling SS/FF-only activity does
not drive it. A finish on the `--target` date counts as meeting it; `--target` needs a
data date in the schedule. `ranges.csv`: `code,min,most_likely,max` in working days (or
`min_factor,ml_factor,max_factor`); `risks.csv`:
`id,code,probability,min,most_likely,max`. Use 1,000-5,000 iterations; fix `--seed` so a
reviewer can reproduce the run.

## 4. Read and report

* Report P50 and P80 (or the confidence level the client or funder sets) against the
  deterministic and contract dates. **Schedule contingency** = P80 − deterministic finish;
  hold it as a visible buffer activity owned by the project, not hidden in durations.
* An activity with a high criticality index but positive deterministic float is a hidden
  driver: put it in the narrative and the look-ahead.
* State the inputs: source of ranges, risks included, correlation treatment, iterations,
  seed, constraints removed. A P80 date without its assumptions is not reviewable.
* Re-run at each major update or when the risk register changes.

## Limits

* `qsra.py` uses the same approximation as `cpm_calc.py`: working days, no holidays,
  constraints ignored, no resource levelling, in-progress work starts at the data date.
* Durations are sampled independently (no correlation): the spread is too narrow and P80
  is optimistic. No probabilistic branching, conditional logic, weather calendars or
  sensitivity (tornado) ranking. For those use a full tool (for example Primavera Cloud
  risk analysis, Safran Risk, Deltek Acumen Risk, Oracle Primavera Risk Analysis).
* Output quality is bounded by the elicited ranges; ranges given by one optimistic
  person make P80 meaningless. Results are a forecast, not a commitment.
