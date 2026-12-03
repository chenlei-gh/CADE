// ==============================================================================
// {{FEATURE_NAME}}Properties.h — CATIShapeFeatureProperties Implementation
// Derived from CATMmrShapeFeaturePropertiesAdapter
// ==============================================================================
#ifndef {{FEATURE_NAME}}Properties_H
#define {{FEATURE_NAME}}Properties_H

#include "CATMmrShapeFeaturePropertiesAdapter.h"

class {{FEATURE_NAME}}Properties : public CATMmrShapeFeaturePropertiesAdapter
{
  CATDeclareClass;

public:
  {{FEATURE_NAME}}Properties();
  virtual ~{{FEATURE_NAME}}Properties();

  // CATIShapeFeatureProperties
  virtual int GetCanonicShapeStatus() const;
  virtual CATUnicodeString GetShapeType() const;
  virtual CATBoolean IsAContextualFeature() const;

private:
  {{FEATURE_NAME}}Properties(const {{FEATURE_NAME}}Properties&);
  {{FEATURE_NAME}}Properties& operator=(const {{FEATURE_NAME}}Properties&);
};

#endif // {{FEATURE_NAME}}Properties_H
