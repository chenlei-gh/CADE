// ==============================================================================
// {{FEATURE_NAME}}Properties.cpp — CATIShapeFeatureProperties Implementation
// Target: CATIA V5 R28 (MechanicalModeler / CAAPriECCPProp BOA pattern)
// ==============================================================================
#include "{{FEATURE_NAME}}Properties.h"
#include "CATIShapeFeatureProperties.h"
#include "CATUnicodeString.h"

CATImplementClass({{FEATURE_NAME}}Properties,
                  DataExtension,
                  CATIShapeFeatureProperties,
                  {{FEATURE_NAME}});

CATImplementBOA(CATIShapeFeatureProperties, {{FEATURE_NAME}}Properties);

{{FEATURE_NAME}}Properties::{{FEATURE_NAME}}Properties()
  : CATMmrShapeFeaturePropertiesAdapter()
{
}

{{FEATURE_NAME}}Properties::~{{FEATURE_NAME}}Properties()
{
}

CATUnicodeString {{FEATURE_NAME}}Properties::GetPolarity() const
{
  return CATUnicodeString("{{POLARITY}}");
}

int {{FEATURE_NAME}}Properties::IsAContextualFeature() const
{
  return 0; // Form features are NOT contextual features
}

int {{FEATURE_NAME}}Properties::IsAFreeFormFeature() const
{
  return 1; // Form feature has an independent footprint (Topo C)
}
