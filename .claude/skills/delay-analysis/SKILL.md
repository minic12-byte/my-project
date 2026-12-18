---
name: delay-analysis
description: "Supports preparing time-related claims and extension of time (EOT) submissions - contract notice and time-bar requirements, delay events and contemporaneous records, the delay analysis methods of the SCL Delay and Disruption Protocol and AACE RP 29R-03 (impacted as-planned, time impact analysis, time slice and as-planned vs as-built windows, retrospective longest path, collapsed as-built) and when each fits, the limits of retrospective TIA, concurrency, pacing and float ownership, disruption and the measured mile, reconciling delay with the actual movement of completion, a delay event register, an EOT submission outline and a script for the mechanical part of a windows analysis on XER or MSPDI updates. Use when the user records delay events, prepares a notice or EOT submission, chooses or runs a delay analysis method on schedule updates, reviews a delay claim, or asks about loss of productivity. Not legal advice and not a substitute for a delay expert; not for routine updates (schedule-updating)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Delay analysis

**Scope:** delay analysis for claims is expert and legal work. This skill helps prepare
records, notices and a transparent analysis; entitlement, concurrency and quantum are
decided under the contract and the law of the project, by the parties, their advisers
and, if disputed, a tribunal. Say so in every output.

## Contract first

* Read the clauses on notices, extension of time, programme submission, employer's risk
  events, concurrent delay and float. Standard forms (for example the FIDIC families,
  NEC, JCT, AIA) differ by edition and are often amended by particular conditions;
  public and donor-funded projects may impose their own forms and governing law.
* Note the **notice periods** and form (to whom, how, by when), counted from the date the
  event became known (or should have been). Tribunals may read time bars differently from
  the contract text: ask counsel in the project's jurisdiction.
* Note which programme the analysis must use (accepted programme, updates) and any
  required method.

## Records

| Record | Why |
|---|---|
| Baseline and every schedule update (native files, XER or XML, PDF) | The analysis is built on them; keep them unchanged |
| Site diaries, daily reports, labour and plant returns | Actual dates, resources, productivity |
| Instructions, RFIs and responses, drawing issue registers | When information was late or changed |
| Correspondence, notices, meeting minutes | When events were raised and by whom |
| Photos (dated), weather records, inspection and test records | Independent evidence of status |
| Delay event register | One line per event; copy [assets/delay-event-register.csv](assets/delay-event-register.csv) |

Start the register on day one; records made at the time weigh far more than ones built
later. The register carries the knowledge date, the notice due date (diarise it), the
window and whether days are calendar or working days.

## Methods

| Method (SCL 2nd ed. name) | How | Fits when | AACE 29R-03 MIP |
|---|---|---|---|
| Impacted as-planned | Add delay fragnets to the baseline, reschedule | Early, prospective estimate; ignores actual progress | 3.6 |
| Time impact analysis (TIA) | Insert a fragnet into the update just before the event, reschedule, compare completion | Prospective EOT during the project (AACE RP 52R-06) | 3.7 |
| Time slice windows | Use each contemporaneous update as is; measure completion movement and the critical path per window | Retrospective, reliable updates exist | 3.3, 3.4 (3.5 with recreated updates) |
| As-planned vs as-built windows | Compare planned and actual dates of the critical path period by period | Retrospective, poor update quality, good as-built records | 3.2 |
| Retrospective longest path | Trace the as-built critical path backwards from actual completion, then explain delays on it | Retrospective, good as-built records | 3.1 / 3.2 (observational) |
| Collapsed as-built (but-for) | Remove delay events from an as-built schedule to see when work would have finished | Retrospective, good as-built records, poor updates | 3.8 (single step), 3.9 (multiple steps) |

MIP numbers follow AACE RP 29R-03; check the mapping against the RP itself before citing
it. Choose by contract requirements, the records available, the time of analysis
(prospective or retrospective) and proportionality, and state the method and why.

**Retrospective TIA:** TIA is designed as prospective (RP 52R-06). Used after the event it
models theoretical delay and is often criticised for ignoring what actually happened;
reconcile its result with as-built dates before relying on it.

### Windows analysis: the mechanical part

```
uv run scripts/windows_analysis.py UPD01.xer UPD02.xer UPD03.xer UPD04.xer --milestone M900
uv run scripts/windows_analysis.py UPD*.xer --milestone M900 --format json > windows.json
```

`scripts/windows_analysis.py` gives per window: completion at the start and end and the
delay or recovery, the critical path at the start of the window (P6 driving-path flags,
else lowest float) and which of its activities slipped most, activities that joined or
left the path, and a reconciliation that window delays add up to the total movement. The
analyst still checks each update, corrects errors on a copy with a record of every
correction, and ties each slip to events and records.

## Key issues

* **Critical path:** only delay to the critical path (or the path that becomes critical)
  moves completion; show the path in each window.
* **Concurrency:** distinguish true concurrency (same period, each event independently
  critical) from sequential delays and from **pacing** (a party slowing down because the
  other's delay created float). Approaches in practice include "time but no money",
  apportionment and dominant cause; the contract and governing law decide. Present the
  facts per window; do not state a conclusion.
* **Float ownership:** check whether the contract says who owns float; if silent,
  practice differs. Show float consumed by each event.
* **Reconcile:** whatever the method, the delay attributed across events and windows must
  equal the actual movement of completion; show the reconciliation.
* **Units:** state whether delay is in calendar or working days, and on which calendar.
* **Mitigation and acceleration:** record what was done and its cost.

## Disruption (loss of productivity)

Disruption is lost productivity, not lost time; it can occur with no delay to completion.
Measure it with a **measured mile**: compare productivity (units per labour hour) on the
same work in an unimpacted period against the impacted period, from contemporaneous
labour and quantity records. Avoid total-cost or global claims: they assume the whole
overrun is the other party's fault and are weak evidence. Industry productivity studies are
a fallback only when no measured mile exists.

## Output

Use [assets/eot-submission-outline.md](assets/eot-submission-outline.md): event and dates,
clauses relied on, notices given, method and why, schedule used (data date, version),
fragnets or windows, result (days to completion and key dates, unit stated),
reconciliation, concurrency and float facts, records attached, assumptions and
limitations. Schedule checks before analysis: `schedule-quality-check`; update history:
`schedule-updating`; write-up: `document-writer`.

## Limits

* The agent cannot verify that records are complete or authentic, cannot judge
  entitlement, and must not present a modelled delay as fact: every method's result
  depends on the schedule and assumptions chosen.
* `windows_analysis.py` reads stored dates and float of each update; it does not
  reschedule, attribute responsibility, or detect update errors. Without driving-path
  flags, "critical" means the lowest-float open activities, which misleads with
  constraints or several calendars. Delay is in calendar days.

## Pitfalls

* A missed notice time bar can lose entitlement whatever the analysis shows.
* Correcting logic in the contemporaneous updates themselves: analyse a copy, list
  every correction with its reason, and keep the originals unchanged as evidence.
* Impacted as-planned used retrospectively ignores actual progress; once reliable updates
  or as-built records exist, use a windows method or collapsed as-built.
* Counting delay to activities with float as delay to completion.

## References

* SCL Delay and Disruption Protocol, 2nd edition (Society of Construction Law, February
  2017); still the current edition (no 3rd edition found; last verified: 2026-12-17).
* AACE International RP 29R-03, Forensic Schedule Analysis (revision of April 2011, still
  the latest published; an update was reported in draft, unverified; last verified:
  2026-12-17).
* AACE International RP 52R-06, Time Impact Analysis - as applied in construction
  (prospective TIA; no later revision found, unverified).
* Use them as guidance on method and terminology; the contract prevails.
