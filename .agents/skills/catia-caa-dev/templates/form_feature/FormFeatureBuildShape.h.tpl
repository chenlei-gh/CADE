// ==============================================================================
// {{FEATURE_NAME}}BuildShape.h — CATIBuildShape Implementation
// Builds local topological shape (Topo C)
// ==============================================================================
#ifndef {{FEATURE_NAME}}BuildShape_H
#define {{FEATURE_NAME}}BuildShape_H

#include "CATBaseUnknown.h"

class {{FEATURE_NAME}}BuildShape : public CATBaseUnknown
{
  CATDeclareClass;

public:
  {{FEATURE_NAME}}BuildShape();
  virtual ~{{FEATURE_NAME}}BuildShape();

  // CATIBuildShape
  // Returns: 1 on success, 0 on failure
  virtual int BuildShape();

private:
  {{FEATURE_NAME}}BuildShape(const {{FEATURE_NAME}}BuildShape&);
  {{FEATURE_NAME}}BuildShape& operator=(const {{FEATURE_NAME}}BuildShape&);
};

#endif // {{FEATURE_NAME}}BuildShape_H
