// ==============================================================================
// {{FEATURE_NAME}}.osm — CATIA CAA Mechanical Form Feature StartUp Definition
// Catalog: {{CATALOG_NAME}}.CATfct
// Target:  CATIA V5 R28 (MechMod.feat)
// ==============================================================================
document `{{CATALOG_NAME}}.CATfct` {
  container `RootCont` #root {
    feature `{{FEATURE_NAME}}` MechanicalFormFeature#65@`MechMod.feat` #startup #backup_startup(`FeatureBackUpGeoElem3D`#110@`MechMod.feat`) {
      // ------------------------------------------------------------------------
      // Required by CATParmPublisherAdapter.
      // The adapter stores user-appended parameters / relations in an attribute
      // of kind tk_list(tk_component). Without this declaration Append and
      // RemoveChild silently do nothing and the adapter reports no children.
      // ------------------------------------------------------------------------
      component `components` #list
      // ------------------------------------------------------------------------
      // Geometric / Functional Parameters (#in)
      //
      // #in / #out controls update propagation only, NOT parameter-panel
      // visibility. Keep these #in: a value change must mark the host feature
      // for update so that CATIBuild::Build is dispatched. With #out, changing
      // a value does not mark the feature and no Build is called.
      // Panel visibility is decided by the CATIParmPublisher implementation.
      // ------------------------------------------------------------------------
{{OSM_ATTRIBUTES}}
    }
  }
}
