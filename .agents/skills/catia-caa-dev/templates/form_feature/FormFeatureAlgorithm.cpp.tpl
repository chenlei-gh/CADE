// ==============================================================================
// {{FEATURE_NAME}}Algorithm.cpp — Pure Geometry & Topology Calculation
// ==============================================================================
#include "{{FEATURE_NAME}}Algorithm.h"

// CATIA CGM & Geometry Frameworks
#include "CATGeoFactory.h"
#include "CATTopData.h"
#include "CATBody.h"
#include "CATMathPlane.h"
#include "CATMathDirection.h"
#include "CATMathPoint.h"

// Topological Operators
#include "CATTopPrism.h"
#include "CATCreateTopPrism.h"
#include "CATMfErrUpdate.h"
#include "CATUnicodeString.h"

CATBody* {{FEATURE_NAME}}Algorithm::Compute(
  CATGeoFactory*                iFactory,
  CATTopData*                   iTopData,
  const {{FEATURE_NAME}}Params& iParams
)
{
  if (!iFactory || !iTopData)
  {
    CATMfErrUpdate *pError = new CATMfErrUpdate();
    pError->SetDiagnostic(1, CATUnicodeString("Invalid factory or top data in algorithm"));
    CATThrow(pError);
  }

  CATBody *pResultBody = NULL;

  // ----------------------------------------------------------------------------
  // Algorithm Implementation
  // Construct local geometry (Topo C) via CGM Topological Operators.
  // ----------------------------------------------------------------------------
{{ALGORITHM_BODY_IMPLEMENTATION}}

  return pResultBody;
}
