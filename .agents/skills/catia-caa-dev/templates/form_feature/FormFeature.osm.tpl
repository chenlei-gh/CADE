// ==============================================================================
// {{FEATURE_NAME}}.osm — CATIA CAA Mechanical Form Feature StartUp Definition
// Catalog: {{CATALOG_NAME}}.CATfct
// Target:  CATIA V5 R28 (MechMod.feat)
// ==============================================================================
document `{{CATALOG_NAME}}.CATfct` {
  container `RootCont` #root {
    feature `{{FEATURE_NAME}}`#65 #subsuOf(`MechanicalFormFeature`#65@`MechMod.feat`) #startup {
      // ------------------------------------------------------------------------
      // Geometric / Functional Parameters (#in)
      // Note: Must have newline between braces when adding attributes
      // ------------------------------------------------------------------------
{{OSM_ATTRIBUTES}}
    }
  }
}
