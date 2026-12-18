---
name: site-logistics
description: "Plans construction site logistics with a site model - site layout by phase (hoarding, gates, access roads, laydown, site offices, welfare), tower and mobile crane selection, a script that checks each element's lift radius, weight and hook height against the crane load chart (minimum radius, luffing and mobile charts, critical-lift threshold, per-material density, BCF-ready issues), wind and sail-area limits, hoists, deliveries and just-in-time staging, temporary works, safety zones and pedestrian routes, and checking the plan in 3D and 4D. Use when the user prepares a site logistics plan, places cranes or laydown areas, checks crane reach and lifting loads against the model, compares tower, luffing or mobile crane options, or reviews site layout changes by phase. Not for permanent design (see the modeling plugin), the construction schedule logic (see 4d-scheduling) or designing lifting plans and crane foundations (competent engineers)."
license: MIT
compatibility: "Scripts need uv and Python 3.10+; dependencies install on first run."
---

# Site logistics

## 1. Inputs

* The site model: boundary, existing buildings and utilities, levels, neighbours,
  roads (from survey and GIS, in the project coordinates, see `shared-coordinates`).
* The building model, simplified, and the schedule with its phases.
* Constraints: working hours, road permits, noise and dust limits, neighbour access,
  utility diversions.

## 2. Layout per phase

Make one layout per phase (enabling works, substructure, frame, envelope, fit-out):

| Element | Check |
|---|---|
| Hoarding and gates | Gate width and turning paths for the largest vehicle; sight lines at the road |
| Access roads and ramps | Load capacity, gradient, wheel wash, one-way loop where possible |
| Laydown and storage | Inside crane reach, close to where the material is used, on firm ground |
| Site offices and welfare | Outside the fall zone of cranes and the building, near the gate |
| Pedestrian routes | Separated from vehicles and lifting zones, with protected entrances |
| Temporary services | Power, water, drainage, lighting, fire points |

Model these as simple, named elements (a `Phase` and `LogisticsType` parameter on each),
so they show in 4D and can be checked.

## 3. Cranes and hoists

* Choose the crane from the **heaviest lift at the longest radius** (precast units, steel
  members, formwork, plant) and the required hook height above the top of the building.
* **Crane type changes the geometry:** a saddle-jib tower crane has a constant hook
  height and a trolley that stops a few metres from the mast; a luffing jib and a mobile
  crane lose hook height as the radius grows and cannot work inside the radius of their
  steepest jib or boom angle. Read the height chart at the lift radius.
* **Mobile cranes:** the chart depends on boom length, counterweight, outrigger spread and
  the working sector (over side, over rear); the radius is measured from the slewing
  centre. Outrigger pad loads need a ground bearing check by the temporary works
  engineer.
* **Wind:** cranes stop lifting above the manufacturer's in-service wind speed, and
  large-area loads (formwork panels, precast facade units, glazing) have lower limits
  from their sail area. Mark those lifts as weather-sensitive in the schedule.
* Check the load chart of the specific crane model and configuration; the chart is the
  manufacturer's, never an estimate.
* Model the slewing radius, the radius of the heaviest lift, and the oversail zones over
  neighbours and roads (permits). With two cranes, check the overlap and set
  anti-collision rules.
* Hoists and loading bays: number by peak workforce and material flow; positions that do
  not block the facade sequence.

### Check every lift against the chart

```bash
uv run scripts/crane_reach.py model.ifc --crane 25.0,40.0 --chart chart.csv \
    --class IfcBeam --class IfcColumn --class IfcSlab --density-map IfcBeam=7850,IfcColumn=2500,IfcSlab=2500 \
    --rigging 0.5 --factor 1.1 --critical 0.75 --hook-height 62 --sling-height 4 --format csv > lifts.csv
uv run scripts/crane_reach.py model.ifc --crane 25,40 --crane-type luffing --chart luffer.csv \
    --class IfcBeam --density 7850 --format issues > lifts-issues.json
```

* `chart.csv` is `radius_m,capacity_t[,hook_height_m]` copied from the manufacturer's
  chart for the crane model, jib length, counterweight and reeving you will use; add
  `hook_height_m` for luffing and mobile cranes.
* `--crane-type luffing|mobile` makes the first chart radius the minimum radius;
  `--min-radius` sets it explicitly (the trolley stop of a saddle jib). Elements inside
  it are `inside-min-radius`, not given the first chart value.
* The crane centre and hook height are in the model's engineering coordinates in metres
  (place the crane as an element and read its position, or take it from the site plan).
* `--pick X,Y` gives the pick point; capacity is then read at the larger of the two radii
  (`governing_radius_m`). Run once per pick point.
* Radius goes to the element's bounding-box centre; mass comes from `NetWeight` or
  `GrossWeight` quantities, else volume × density: `--density-map` per class (steel
  about 7850, reinforced concrete about 2400-2500 kg/m³), or one `--density`, which the
  script warns about when it covers several classes. `--rigging` adds tonnes for hook
  block, slings and spreader; `--factor` covers dynamic effects or your company's margin.
* Capacity is the chart value at the next chart radius at or beyond the element (no
  interpolation). Findings: `overload`, `critical-lift` (at or above `--critical`, set
  from the lifting procedure, commonly 0.75 to 0.9), `out-of-reach`,
  `inside-min-radius`, `hook-height`, `no-mass`. Output is sorted by utilisation;
  `--format issues` writes issues@1 JSON for `bcf-workflow`.

Lifting plans and crane foundations are designed and approved by competent engineers;
the script screens the model, it does not replace the plan.

## Limits

* Screening only: radius to the bounding-box centre (the centre of gravity only for
  symmetric elements), a straight radial path for `--pick`, no slewing obstructions,
  crane-to-crane conflicts, oversail, wind, ground bearing or the rating of the lifting
  accessories.
* A pipe or duct modelled as a solid gets the mass of a solid; hollow and composite
  elements need weight quantities.
* The chart is read without interpolation and without derating for wind, side load or
  out-of-level; the manufacturer's notes on the chart still apply.
* Aggregates are checked by their parts: a unit lifted assembled (a prefabricated stair,
  a truss) needs the parent class selected alone.

## 4. Check in 3D and 4D

* Clash the logistics elements with the building and with each other per phase
  (cranes vs building edge, laydown vs excavation, routes vs scaffolds).
* Run the 4D simulation with the logistics elements as temporary tasks
  (`4d-scheduling`): the plan must work for every phase, not only the drawn one.
* Walk through gates, routes and evacuation paths in the model.

## 5. Output

One drawing or view per phase, with a legend, crane data (model, configuration, radius,
capacities), key dates, the permits and approvals needed under the local lifting and site
safety rules, and the inspection certificate of each crane and hoist with its expiry date. Update it when the phase
changes and keep the issued versions.

## Pitfalls

* The pick radius often governs: a load picked from a truck bay or laydown area further
  from the crane than its set-down point travels through the larger radius; pass `--pick`.
* A load chart for another jib length, counterweight or reeving is a different crane: copy
  the chart for the exact configuration.
* Crane positions placed in survey coordinates and a model in engineering coordinates
  give radii that are off by the site offset: use the model's coordinates (see
  `shared-coordinates`).
