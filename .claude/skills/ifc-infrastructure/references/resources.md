# Resources

Specifications, rules and libraries for IFC 4.3 infrastructure. Check that a project is
maintained and matches your software version and licence before depending on it.
Last verified: 2026-12-17.

## Specification and rules

| Source | Use |
|---|---|
| [buildingSMART/IFC4.x-development](https://github.com/buildingSMART/IFC4.x-development) | IFC 4.3 specification sources (entities, concept templates) |
| [buildingSMART/ifc-gherkin-rules](https://github.com/buildingSMART/ifc-gherkin-rules) | The ALB, ALS, GRF... rules the validation service runs |
| [validate.buildingsmart.org](https://validate.buildingsmart.org) | buildingSMART validation service (uploads the file) |
| [buildingSMART/IFC4.x-IF](https://github.com/buildingSMART/IFC4.x-IF) | IFC 4.x Implementers Forum: issues and agreements between vendors |
| [ISO 16739-1:2024](https://www.iso.org/standard/84123.html) | The ISO edition of IFC 4.3 (schema IFC4X3_ADD2) |

## Libraries

| Library | Use |
|---|---|
| [IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell) `ifcopenshell.api.alignment` | Create alignments (`create_by_pi_method`, `add_stationing_referent`, `create_representation`), read layouts and curves |
| IfcOpenShell `ifcopenshell.util.element` | Read Pset_Stationing on referents |
