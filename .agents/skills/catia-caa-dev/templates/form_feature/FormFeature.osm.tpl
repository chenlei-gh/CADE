// ==============================================================================
// {{FEATURE_NAME}}.osm — CATIA CAA Mechanical Form Feature StartUp Definition
// Catalog: {{CATALOG_NAME}}.CATfct
// Target:  CATIA V5 R28 (MechMod.feat)
// ==============================================================================
document `{{CATALOG_NAME}}.CATfct` {
  container `RootCont` #root {
    feature `{{FEATURE_NAME}}` MechanicalFormFeature#65@`MechMod.feat` #startup #backup_startup(`FeatureBackUpGeoElem3D`#110@`MechMod.feat`) {
      // ------------------------------------------------------------------------
      // Geometric / Functional Parameters (#in)
      // ------------------------------------------------------------------------
{{OSM_ATTRIBUTES}}
    }
  }
}
