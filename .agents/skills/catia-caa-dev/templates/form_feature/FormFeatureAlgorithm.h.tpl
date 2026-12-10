// ==============================================================================
// {{FEATURE_NAME}}Algorithm.h — Pure Geometry & Topology Calculation
// Decoupled from CATIA Feature Spec Model (Clean Architecture)
// ==============================================================================
#ifndef {{FEATURE_NAME}}Algorithm_H
#define {{FEATURE_NAME}}Algorithm_H

#include "CATBaseUnknown.h"
#include "CATBoolean.h"
// Required by a `string` parameter: the generated Params struct declares it as
// a CATUnicodeString member, and a forward declaration is not enough here.
#include "CATUnicodeString.h"

class CATGeoFactory;
class CATTopData;
class CATBody;

struct {{FEATURE_NAME}}Params
{
{{ALGORITHM_PARAM_MEMBERS}}
};

class {{FEATURE_NAME}}Algorithm
{
public:
  // Computes the local topological body (Topo C) for this feature.
  // Returns NULL on failure; throws CATMfErrUpdate on fatal geometric error.
  static CATBody* Compute(
    CATGeoFactory*                iFactory,
    CATTopData*                   iTopData,
    const {{FEATURE_NAME}}Params& iParams
  );

private:
  {{FEATURE_NAME}}Algorithm();
  ~{{FEATURE_NAME}}Algorithm();
};

#endif // {{FEATURE_NAME}}Algorithm_H
