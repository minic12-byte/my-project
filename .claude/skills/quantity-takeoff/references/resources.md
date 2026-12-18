# Resources

Read this when the model lacks base quantities or when you need a takeoff tool beside
the script. Check that a project is maintained and matches your software version and
licence before depending on it.

## Established

| Tool | Use |
|---|---|
| [IfcOpenShell `ifc5d`](https://github.com/IfcOpenShell/IfcOpenShell/tree/v0.8.0/src/ifc5d) | `qto` computes base quantities from geometry and writes `Qto_*` sets; LGPL |
| [Bonsai](https://bonsaibim.org) quantity takeoff | Computes and edits quantities in Blender on IFC models; GPL |
| `ifcopenshell.util.element.get_psets(..., qtos_only=True)` | Read quantity sets in your own scripts |

## Young projects (created 2026): 2D PDF takeoff

For items not in the model. Check recent activity, issues and licence before depending on
one.

| Repository | Use | Created |
|---|---|---|
| [OpenAEC-Foundation/open-pdf-studio](https://github.com/OpenAEC-Foundation/open-pdf-studio) | PDF drawing markup, scale measuring and quantities | 2026-01 |
| [Kentucky-ai/opentakeoff](https://github.com/Kentucky-ai/opentakeoff) | Local takeoff, estimating and bidding tool | 2026-06 |
| [planispan/planispan](https://github.com/planispan/planispan) | Offline PDF measurement and takeoff for plans | 2026-08 |
