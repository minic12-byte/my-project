---
name: cost-estimation
description: "Builds BIM-based cost estimates (5D) that can be traced and updated - estimate classes by project maturity, linking model quantities to cost items and unit rates, rate build-up (labour, material, plant, overheads, profit), currency and price base date, escalation by index, risk-based contingency (P50/P80), a script that prices a takeoff CSV with a rates CSV (ambiguous numbers, zero and stale rates, mixed currencies flagged), adds percentage lines and compares estimate revisions, and a cost report with assumptions. Use when the user prepares or reviews a cost estimate from model quantities, sets up 5D, compares design options by cost, or tracks cost changes between model revisions. Not for extracting quantities (see quantity-takeoff), lifecycle or maintenance costs (see maintenance-planning), cost dashboards (see powerbi-bim) or investment or financial advice."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Cost estimation (5D)

## Estimate class by maturity

| Stage | Method | Class (AACE-style, indicative) |
|---|---|---|
| Concept | Cost per m² of floor area or per functional unit, from benchmarks | 5 to 4: widest range |
| Schematic | Elemental estimate (substructure, frame, envelope, services...) | 4 to 3 |
| Detailed design | Measured quantities × unit rates per work item | 3 to 2 |
| Tender / construction | Priced bill of quantities, change control | 2 to 1: contract basis |

The class follows **how mature the project definition is**, not the accuracy you hope for.
AACE accuracy ranges (Recommended Practice 18R-97) show how the range narrows from Class 5
to Class 1; they are indicative, not targets, and depend on the project's risk. The
published numbers are behind AACE's paywall and secondary sources disagree, so this skill
quotes none (unverified, last verified: 2026-12-17): use the ranges the client or the
estimating standard sets, and state class and range on every estimate.

## Structure

1. **Cost breakdown:** one structure for the whole project (elemental for early stages,
   work items for detailed ones), with codes the model classification maps to.
2. **Quantities:** from `quantity-takeoff`, with the model revision.
3. **Unit rates:** each rate has a source, a date, a **currency** and a measurement
   basis: a rate build-up, a quote, a published price list or a past project. Rate
   build-up = labour + material + plant (consumptions × current prices), then overheads
   and profit. Where a contract requires a published norm or price method, use the
   edition in force at the base date, use its work codes as rate keys, and cite it; mark
   unchecked rates *Unverified*.
4. **Not from the model:** preliminaries, temporary works, fees, items measured by
   ratio (rebar kg/m³, formwork). List them separately; never hide them in rates.
5. **Price base and escalation:** one price base date for the estimate. Bring every rate
   to it with a named index series: `rate × index(base date) / index(rate date)`. Never
   add amounts in different currencies or price bases; escalation to the construction
   midpoint is a separate line.
6. **Contingency:** derive it from the risk register (a Monte Carlo of the estimate's
   ranges gives P50 and P80), not from habit; say which percentile the estimate is.
   Owner's contingency and the contractor's risk allowance are different lines.
7. **Scope boundary:** say which client-side costs are in or out (fees, land, taxes,
   owner's contingency, financing).

Keep inputs, quantities, rates and results on separate sheets (see `spreadsheet-builder`):
quantities and rates are inputs, every amount is a formula.

## Linking model and cost

* Map by classification code or a cost-code parameter on the type. Types that do not map
  are reported, never dropped.
* A 5D tool (RIB 4.0, formerly iTWO 4.0; RIB CostX; Navisworks Quantification; Bonsai or
  IfcOpenShell `ifc5d` writing `IfcCostSchedule`) or a spreadsheet keyed by the takeoff
  CSV both work; the rule is that a new model revision is re-imported without retyping.
  Product names last verified: 2026-12-17.
* Model changes: compare quantities by item first (`qto_compare.py` in
  `quantity-takeoff`), then amounts; report the items that moved most and the model change
  that caused them.

### Price a takeoff with the script

```bash
uv run scripts/cost_from_qto.py qto.csv rates.csv --key type --out estimate-rev2.csv
uv run scripts/cost_from_qto.py qto.csv rates.csv --key type --base-date 2027-01 --compare estimate-rev1.csv
uv run scripts/cost_from_qto.py qto.csv rates.csv --adjustments adj.csv --format json
```

* `qto.csv` comes from `qto_from_ifc.py --csv` (SI columns such as `NetVolume_m3`).
  `rates.csv` (start from [assets/rates.csv](assets/rates.csv)) has
  `key,quantity,code,description,unit,rate,source,date[,currency]`: `key` is the value of
  the takeoff column named by `--key`, `quantity` the takeoff column to price. A key may
  have several rows (concrete per m³, formwork per m²).
* Findings (exit 1): `unmapped`, `unit-mismatch`, `no-quantity`, `no-source`,
  `unused-rate`, `zero-rate` (0 is a placeholder: the line stays unpriced),
  `mixed-currency`, and with `--base-date` `stale-rate` (older than `--max-age` months,
  default 12) and `bad-rate-date`. Output has `subtotals` per key, the currency and the
  base date.
* `--adjustments adj.csv` (`code,description,percent[,base]`) adds percentage lines;
  `base` is `measured` (preliminaries) or `running` (measured plus the lines above:
  contingency, escalation).
* Numbers: `1,5` and `1,234` are refused (`1,234` is 1.234 or 1234 depending on the
  locale, a factor of 1000); give `--decimal-comma` or `--thousands-comma`. `1,234.5` and
  `1,234,567` are read as thousands.

## Report

* Estimate class and range, price base date, currency, and the percentile of the
  contingency.
* Summary by element or work group, then detail.
* Assumptions, exclusions, included client-side costs, escalation index and basis.
* Change from the previous estimate with reasons.

Do not give investment or financing advice; the estimate is input for the people who
decide.

## Limits

* The script multiplies and adds. It does not escalate, convert currency, apply wastage
  or laps, or check that a rate's measurement basis matches the takeoff column beyond
  the unit suffix (a gross-area rate on a net column passes).
* It prices by the takeoff key: rows from several storeys with the same key are summed.
* `mixed-currency` is a warning: the total is still a plain sum of the lines.
* Contingency from a percentage line is a placeholder until a risk analysis backs it;
  the script cannot produce P50/P80.
* An estimate from a design model prices only what is modelled: preliminaries, temporary
  works and unmodelled items come from other methods and set the floor of the error.

## Pitfalls

* A rate built for one measure priced against another (a gross wall-area rate on a net
  takeoff column) is wrong by the openings: match the rate basis and the measurement
  rules, not only the unit.
* Percent lines compound: a `running` base includes the lines above it, so the order of
  `adj.csv` changes the total; follow the client's estimate format.
* A spread of accuracy shown as ±x % around a single figure hides the skew: early
  estimates are more often low than high.

## Resources

Tools and libraries: [references/resources.md](references/resources.md).
