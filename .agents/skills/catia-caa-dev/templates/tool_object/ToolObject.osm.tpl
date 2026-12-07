// ==============================================================================
// {{TOOL_NAME}}.osm — CATIA CAA Part-Root Tool Object StartUp Definition
// Catalog: {{CATALOG_NAME}}.CATfct
// Target:  CATIA V5 R28 (MechMod.feat / B-Class Tool Mount)
// ==============================================================================
document `{{CATALOG_NAME}}.CATfct` {
  container `RootCont` #root {
    feature `{{TOOL_NAME}}` {{BASE_STARTUP_REF}} #startup {
      // ------------------------------------------------------------------------
      // Configuration & Tool Parameters (#in)
      // ------------------------------------------------------------------------
{{OSM_ATTRIBUTES}}
    }
{{CONTAINER_FEATURE}}  }
}
