// ==============================================================================
// {{TOOL_NAME}}.osm — CATIA CAA Part-Root Tool Object StartUp Definition
// Catalog: {{CATALOG_NAME}}.CATfct
// Target:  CATIA V5 R28 (MechMod.feat / B-Class Tool Mount)
// ==============================================================================
document `{{CATALOG_NAME}}.CATfct` {
  container `RootCont` #root {
    feature `{{TOOL_NAME}}`#{{STARTUP_INDEX}} {{BASE_STARTUP_REF}} #startup
            #backup_startup({{BACKUP_STARTUP_REF}}) {
      // ------------------------------------------------------------------------
      // Configuration & Tool Parameters (#in)
      // Note: Must have newline between braces when adding attributes
      // ------------------------------------------------------------------------
{{OSM_ATTRIBUTES}}
    }
  }
}
