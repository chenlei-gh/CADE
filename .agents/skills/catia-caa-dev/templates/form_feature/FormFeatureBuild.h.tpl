// ==============================================================================
// {{FEATURE_NAME}}Build.h — CATIBuild Implementation
// Integrates local shape (Topo C) into PartBody solid history (Topo B)
// ==============================================================================
#ifndef {{FEATURE_NAME}}Build_H
#define {{FEATURE_NAME}}Build_H

#include "CATBaseUnknown.h"

class {{FEATURE_NAME}}Build : public CATBaseUnknown
{
  CATDeclareClass;

public:
  {{FEATURE_NAME}}Build();
  virtual ~{{FEATURE_NAME}}Build();

  // CATIBuild
  // Returns: S_OK on success, E_FAIL on error
  virtual HRESULT Build();

private:
  {{FEATURE_NAME}}Build(const {{FEATURE_NAME}}Build&);
  {{FEATURE_NAME}}Build& operator=(const {{FEATURE_NAME}}Build&);
};

#endif // {{FEATURE_NAME}}Build_H
