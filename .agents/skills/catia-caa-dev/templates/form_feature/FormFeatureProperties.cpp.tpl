// ==============================================================================
// {{FEATURE_NAME}}Properties.cpp — CATIShapeFeatureProperties Implementation
// Target: CATIA V5 R28 (MechanicalModeler / CAAPriShapeFeatureProperties pattern)
// ==============================================================================
#include "{{FEATURE_NAME}}Properties.h"
#include "CATIShapeFeatureProperties.h"
#include "CATUnicodeString.h"

CATImplementClass({{FEATURE_NAME}}Properties,
                  DataExtension,
                  CATBaseUnknown,
                  {{FEATURE_NAME}});

#include "TIE_CATIShapeFeatureProperties.h"
TIE_CATIShapeFeatureProperties({{FEATURE_NAME}}Properties);

{{FEATURE_NAME}}Properties::{{FEATURE_NAME}}Properties()
{
}

{{FEATURE_NAME}}Properties::~{{FEATURE_NAME}}Properties()
{
}

int {{FEATURE_NAME}}Properties::GetCanonicShapeStatus() const
{
  return 0; // 0 = non-canonic custom shape
}

CATUnicodeString {{FEATURE_NAME}}Properties::GetShapeType() const
{
  return CATUnicodeString("{{FEATURE_NAME}}");
}

CATBoolean {{FEATURE_NAME}}Properties::IsAContextualFeature() const
{
  return FALSE; // Form features are NOT contextual features
}
