// ==============================================================================
// {{FEATURE_NAME}}BuildShape.cpp — CATIBuildShape Implementation
// Target: CATIA V5 R28 (MecModInterfaces / CAAPriEBuildShape pattern)
// ==============================================================================
#include "{{FEATURE_NAME}}BuildShape.h"
#include "{{FEATURE_NAME}}Algorithm.h"

// CATIA MecMod & Spec Frameworks
#include "CATIBuildShape.h"
#include "CATISpecObject.h"
#include "CATISpecAttrAccess.h"
#include "CATISpecAttrKey.h"
// Required to read panel-visible (specobject) attributes, whose value is a
// CATICkeParm: GetSpecObject -> CATICkeParm -> Value() -> CATICkeInst.
#include "CATICkeParm.h"
#include "CATICkeInst.h"
#include "CATIUpdateError.h"
#include "CATIGeometricalElement.h"
#include "CATIMfProcReport.h"
#include "CATMfBRepDefs.h"
#include "CATMfErrUpdate.h"

// CATIA ObjectModeler & Geometry Frameworks
#include "CATILinkableObject.h"
#include "CATDocument.h"
#include "CATIContainerOfDocument.h"
#include "CATIContainer.h"
#include "CATGeoFactory.h"
#include "CATTopData.h"
#include "CATSoftwareConfiguration.h"
#include "CATCGMJournalList.h"
#include "CATBody.h"
#include "CATLISTV_CATBaseUnknown.h"
#include "CATListOfCATUnicodeString.h"
#include "CATUnicodeString.h"
#include "CATErrorMacros.h"

CATImplementClass({{FEATURE_NAME}}BuildShape,
                  DataExtension,
                  CATBaseUnknown,
                  {{FEATURE_NAME}});

#include "TIE_CATIBuildShape.h"
TIE_CATIBuildShape({{FEATURE_NAME}}BuildShape);

{{FEATURE_NAME}}BuildShape::{{FEATURE_NAME}}BuildShape()
{
}

{{FEATURE_NAME}}BuildShape::~{{FEATURE_NAME}}BuildShape()
{
}

int {{FEATURE_NAME}}BuildShape::BuildShape()
{
  int rcode = 1; // 1 = OK, 0 = FAIL
  HRESULT rc = S_OK;

  // Declare all pointers before CATTry to ensure safe cleanup in CATCatch
  CATIUpdateError*          piUpdateErrorOnThis        = NULL;
  CATIGeometricalElement*   pIGeometricalElementOnThis = NULL;
  CATISpecObject*           pSpecObjectOnThis          = NULL;
  CATISpecAttrAccess*       piSpecAttrAccessOnThis     = NULL;
  CATIMfProcReport*         piProcReport               = NULL;
  CATILinkableObject*       piLinkableObjectOnThis     = NULL;
  CATIContainerOfDocument*  pIContainerOfDoc           = NULL;
  CATIContainer*            pGeomContainer             = NULL;
  CATGeoFactory*            piGeomFactory              = NULL;
  CATSoftwareConfiguration* pSoftConfig                = NULL;
  CATBody*                  pResultBody                = NULL;

  CATTry
  {
    // --------------------------------------------------------------------------
    // Step 1: Clear previous update error & delete previous scope
    // --------------------------------------------------------------------------
    rc = QueryInterface(IID_CATIUpdateError, (void**)&piUpdateErrorOnThis);
    if (SUCCEEDED(rc) && piUpdateErrorOnThis)
    {
      piUpdateErrorOnThis->UnsetUpdateError();
    }

    rc = QueryInterface(IID_CATIGeometricalElement, (void**)&pIGeometricalElementOnThis);
    if (SUCCEEDED(rc) && pIGeometricalElementOnThis)
    {
      pIGeometricalElementOnThis->DeleteScope();
      pIGeometricalElementOnThis->Release();
      pIGeometricalElementOnThis = NULL;
    }

    // --------------------------------------------------------------------------
    // Step 2: Read feature input parameters
    // --------------------------------------------------------------------------
    rc = QueryInterface(IID_CATISpecObject, (void**)&pSpecObjectOnThis);
    if (FAILED(rc) || !pSpecObjectOnThis)
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("Failed to query CATISpecObject"));
      CATThrow(pErr);
    }

    rc = pSpecObjectOnThis->QueryInterface(IID_CATISpecAttrAccess, (void**)&piSpecAttrAccessOnThis);
    pSpecObjectOnThis->Release();
    pSpecObjectOnThis = NULL;
    if (FAILED(rc) || !piSpecAttrAccessOnThis)
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("Failed to query CATISpecAttrAccess"));
      CATThrow(pErr);
    }

    {{FEATURE_NAME}}Params params;
{{READ_FEATURE_PARAMS}}

    // --------------------------------------------------------------------------
    // Step 3: Create procedural report (BoolOper = 0 for local Shape)
    // --------------------------------------------------------------------------
    CATLISTV(CATBaseUnknown_var) listSpec;
    CATListOfCATUnicodeString    listKeys;
{{SETUP_PROC_REPORT_INPUTS}}

    rc = QueryInterface(IID_CATIMfProcReport, (void**)&piProcReport);
    if (FAILED(rc) || !piProcReport)
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("Failed to query CATIMfProcReport"));
      CATThrow(pErr);
    }

    int boolOper = 0; // 0 = scope belongs to feature itself
    piProcReport->CreateProcReport(listSpec, listKeys, boolOper);

    // --------------------------------------------------------------------------
    // Step 4: Acquire CATGeoFactory & set up CATTopData
    // --------------------------------------------------------------------------
    rc = QueryInterface(IID_CATILinkableObject, (void**)&piLinkableObjectOnThis);
    if (SUCCEEDED(rc) && piLinkableObjectOnThis)
    {
      CATDocument* pDoc = piLinkableObjectOnThis->GetDocument(); // Do not release pDoc
      if (pDoc)
      {
        rc = pDoc->QueryInterface(IID_CATIContainerOfDocument, (void**)&pIContainerOfDoc);
        if (SUCCEEDED(rc) && pIContainerOfDoc)
        {
          rc = pIContainerOfDoc->GetResultContainer(pGeomContainer);
          if (SUCCEEDED(rc) && pGeomContainer)
          {
            rc = pGeomContainer->QueryInterface(IID_CATGeoFactory, (void**)&piGeomFactory);
            pGeomContainer->Release();
            pGeomContainer = NULL;
          }
          pIContainerOfDoc->Release();
          pIContainerOfDoc = NULL;
        }
      }
      piLinkableObjectOnThis->Release();
      piLinkableObjectOnThis = NULL;
    }

    if (!piGeomFactory)
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("Failed to obtain CATGeoFactory"));
      CATThrow(pErr);
    }

    CATTopData topData;
    CATCGMJournalList* pJournal = piProcReport->GetCGMJournalList(); // Do not release pJournal
    topData.SetJournal(pJournal);

    pSoftConfig = new CATSoftwareConfiguration();
    topData.SetSoftwareConfiguration(pSoftConfig);

    // --------------------------------------------------------------------------
    // Step 5: Compute local body (Topo C) via decoupled algorithm
    // --------------------------------------------------------------------------
    pResultBody = {{FEATURE_NAME}}Algorithm::Compute(piGeomFactory, &topData, params);

    // --------------------------------------------------------------------------
    // Step 6: Store procedural report (NoCopy, BoolOper = 0)
    // --------------------------------------------------------------------------
    if (pResultBody)
    {
      piProcReport->StoreProcReport(pResultBody, NoCopy, 0);
    }
    else
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("BuildShape algorithm produced null body"));
      CATThrow(pErr);
    }
  }
  CATCatch(CATMfErrUpdate, pError)
  {
    rcode = 0;
    if (piUpdateErrorOnThis)
    {
      piUpdateErrorOnThis->SetUpdateError(pError);
    }
    else
    {
      ::Flush(pError);
    }
  }
  CATCatchOthers
  {
    rcode = 0;
  }
  CATEndTry;

  // Safe pointer cleanup in reverse order
  if (pSoftConfig)            { pSoftConfig->Release(); pSoftConfig = NULL; }
  if (piGeomFactory)          { piGeomFactory->Release(); piGeomFactory = NULL; }
  if (piProcReport)           { piProcReport->Release(); piProcReport = NULL; }
  if (piSpecAttrAccessOnThis) { piSpecAttrAccessOnThis->Release(); piSpecAttrAccessOnThis = NULL; }
  if (pSpecObjectOnThis)      { pSpecObjectOnThis->Release(); pSpecObjectOnThis = NULL; }
  if (pIGeometricalElementOnThis) { pIGeometricalElementOnThis->Release(); pIGeometricalElementOnThis = NULL; }
  if (piUpdateErrorOnThis)    { piUpdateErrorOnThis->Release(); piUpdateErrorOnThis = NULL; }

  return rcode;
}
