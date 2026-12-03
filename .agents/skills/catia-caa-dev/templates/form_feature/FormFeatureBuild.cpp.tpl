// ==============================================================================
// {{FEATURE_NAME}}Build.cpp — CATIBuild Implementation
// Target: CATIA V5 R28 (ObjectSpecsLegacy / CAAPriEBuild pattern)
// ==============================================================================
#include "{{FEATURE_NAME}}Build.h"

// CATIA MecMod & Spec Interfaces
#include "CATIBuild.h"
#include "CATIBuildShape.h"
#include "CATIShapeFeatureBody.h"
#include "CATISpecObject.h"
#include "CATISpecAttribute.h"
#include "CATIUpdateError.h"
#include "CATIGeometricalElement.h"
#include "CATIMfProcReport.h"
#include "CATMfBRepDefs.h"
#include "CATMfErrUpdate.h"

// CATIA CGM & Geometry Frameworks
#include "CATILinkableObject.h"
#include "CATDocument.h"
#include "CATIContainerOfDocument.h"
#include "CATIContainer.h"
#include "CATGeoFactory.h"
#include "CATTopData.h"
#include "CATSoftwareConfiguration.h"
#include "CATCGMJournalList.h"
#include "CATBody.h"
#include "CATDomain.h"
#include "CATDynBoolean.h"
#include "CATDynOperatorDef.h"
#include "CATLISTV_CATBaseUnknown.h"
#include "CATLISTV_CATISpecAttribute.h"
#include "CATListOfCATUnicodeString.h"
#include "CATUnicodeString.h"
#include "CATErrorMacros.h"

CATImplementClass({{FEATURE_NAME}}Build,
                  DataExtension,
                  CATBaseUnknown,
                  {{FEATURE_NAME}});

#include "TIE_CATIBuild.h"
TIE_CATIBuild({{FEATURE_NAME}}Build);

{{FEATURE_NAME}}Build::{{FEATURE_NAME}}Build()
{
}

{{FEATURE_NAME}}Build::~{{FEATURE_NAME}}Build()
{
}

HRESULT {{FEATURE_NAME}}Build::Build()
{
  HRESULT rc = S_OK;

  // Declare all pointers before CATTry to ensure safe cleanup in CATCatch
  CATIBuildShape*          piBuildShape               = NULL;
  CATIUpdateError*         piUpdateErrorOnThis        = NULL;
  CATIShapeFeatureBody*    pIShapeFeatureBodyOnThis   = NULL;
  CATIGeometricalElement*  pIGeomElemOnResultOUT      = NULL;
  CATIMfProcReport*        piProcReport               = NULL;
  CATILinkableObject*      piLinkableObjectOnThis     = NULL;
  CATIContainerOfDocument* pIContainerOfDoc           = NULL;
  CATIContainer*           pGeomContainer             = NULL;
  CATGeoFactory*           piGeomFactory              = NULL;
  CATSoftwareConfiguration* pSoftConfig               = NULL;
  CATDynBoolean*           pOperatorBool              = NULL;
  CATBody*                 pResultBody                = NULL;

  CATTry
  {
    // --------------------------------------------------------------------------
    // Step 0: Trigger local geometry computation via CATIBuildShape
    // --------------------------------------------------------------------------
    rc = QueryInterface(IID_CATIBuildShape, (void**)&piBuildShape);
    if (SUCCEEDED(rc) && piBuildShape)
    {
      int shapeOk = piBuildShape->BuildShape();
      piBuildShape->Release();
      piBuildShape = NULL;
      if (shapeOk == 0)
      {
        CATMfErrUpdate *pErr = new CATMfErrUpdate();
        pErr->SetDiagnostic(CATUnicodeString("BuildShape returned failure (0)"));
        CATThrow(pErr);
      }
    }
    else
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("Failed to query CATIBuildShape on feature"));
      CATThrow(pErr);
    }

    // --------------------------------------------------------------------------
    // Step 1: Clear update error & delete previous scope on ResultOUT
    // --------------------------------------------------------------------------
    rc = QueryInterface(IID_CATIUpdateError, (void**)&piUpdateErrorOnThis);
    if (SUCCEEDED(rc) && piUpdateErrorOnThis)
    {
      piUpdateErrorOnThis->UnsetUpdateError();
    }

    rc = QueryInterface(IID_CATIShapeFeatureBody, (void**)&pIShapeFeatureBodyOnThis);
    if (FAILED(rc) || !pIShapeFeatureBodyOnThis)
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("Failed to query CATIShapeFeatureBody"));
      CATThrow(pErr);
    }

    CATListValCATBaseUnknown_var *pCheckBodyIn = pIShapeFeatureBodyOnThis->GetBodyIN("CATBody");
    CATISpecObject_var spSpecOnResultOUT = pIShapeFeatureBodyOnThis->GetResultOUT();

    if (pCheckBodyIn != NULL)
    {
      delete pCheckBodyIn;
      pCheckBodyIn = NULL;

      if (spSpecOnResultOUT != NULL_var)
      {
        rc = spSpecOnResultOUT->QueryInterface(IID_CATIGeometricalElement, (void**)&pIGeomElemOnResultOUT);
        if (SUCCEEDED(rc) && pIGeomElemOnResultOUT)
        {
          pIGeomElemOnResultOUT->DeleteScope();
          pIGeomElemOnResultOUT->Release();
          pIGeomElemOnResultOUT = NULL;
        }
      }
    }

    // --------------------------------------------------------------------------
    // Step 2: Retrieve ResultIN feature, Topo A (spBodyIn) and Topo C (spBodyThis)
    // --------------------------------------------------------------------------
    CATISpecObject_var spResultIn;
    CATListValCATISpecAttribute_var *pListSpecAttr = pIShapeFeatureBodyOnThis->GetBodyINAttributes();
    if (pListSpecAttr != NULL)
    {
      if (pListSpecAttr->Size() >= 1)
      {
        CATISpecAttribute_var spSpecAttr = (*pListSpecAttr)[1];
        if (spSpecAttr != NULL_var)
        {
          spResultIn = spSpecAttr->GetSpecObject();
        }
      }
      delete pListSpecAttr;
      pListSpecAttr = NULL;
    }

    CATBody_var spCATBodyOnResultIn;
    CATListValCATBaseUnknown_var *pListBodyIn = pIShapeFeatureBodyOnThis->GetBodyIN("CATBody");
    if (pListBodyIn != NULL)
    {
      if (pListBodyIn->Size() >= 1)
      {
        spCATBodyOnResultIn = (*pListBodyIn)[1];
      }
      delete pListBodyIn;
      pListBodyIn = NULL;
    }

    CATBody_var spCATBodyOnThis;
    CATListValCATBaseUnknown_var *pListShape = pIShapeFeatureBodyOnThis->GetShape("CATBody");
    if (pListShape != NULL)
    {
      if (pListShape->Size() >= 1)
      {
        spCATBodyOnThis = (*pListShape)[1];
      }
      delete pListShape;
      pListShape = NULL;
    }

    pIShapeFeatureBodyOnThis->Release();
    pIShapeFeatureBodyOnThis = NULL;

    if (spCATBodyOnThis == NULL_var)
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("The feature has no shape (Topo C is null)."));
      CATThrow(pErr);
    }

    // --------------------------------------------------------------------------
    // Step 3: Create procedural report (BoolOper = 1 for ResultOUT)
    // --------------------------------------------------------------------------
    CATLISTV(CATBaseUnknown_var) listSpec;
    CATListOfCATUnicodeString    listKeys;

    listSpec.Append(this);
    listKeys.Append(MfKeyNone);

    if (spCATBodyOnResultIn != NULL_var && spResultIn != NULL_var)
    {
      listSpec.Append(spResultIn);
      listKeys.Append(MfKeyNone);
    }

    rc = QueryInterface(IID_CATIMfProcReport, (void**)&piProcReport);
    if (FAILED(rc) || !piProcReport)
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("Failed to query CATIMfProcReport"));
      CATThrow(pErr);
    }

    int boolOper = 1; // 1 = scope belongs to ResultOUT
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
    // Step 5: Core Branch — First Feature vs Subsequent Feature
    // --------------------------------------------------------------------------
    if (spCATBodyOnResultIn != NULL_var)
    {
      // ===== Subsequent Feature: Perform Boolean Operation =====
      CATDynBooleanType opType = {{BOOLEAN_TYPE}}; // CATBoolUnion, CATBoolRemoval, CATBoolIntersection
      pOperatorBool = CATCreateDynBoolean(
        piGeomFactory,
        &topData,
        opType,
        spCATBodyOnResultIn, // iPart = Topo A
        spCATBodyOnThis       // iTool = Topo C
      );

      if (pOperatorBool)
      {
        pOperatorBool->Run();
        pResultBody = pOperatorBool->GetResult();
        delete pOperatorBool;
        pOperatorBool = NULL;
      }
    }
    else
    {
      // ===== First Feature: Create New Body & Copy Domains =====
      pResultBody = piGeomFactory->CreateBody();
      if (pResultBody)
      {
        int nbDomains = spCATBodyOnThis->GetNbDomains();
        for (int i = 1; i <= nbDomains; ++i)
        {
          CATDomain* pDomain = spCATBodyOnThis->GetDomain(i);
          if (pDomain)
          {
            pResultBody->AddDomain(pDomain);
          }
        }
      }
    }

    // --------------------------------------------------------------------------
    // Step 6: Store procedural report (Copy, BoolOper = 1)
    // --------------------------------------------------------------------------
    if (pResultBody)
    {
      piProcReport->StoreProcReport(pResultBody, Copy, 1);
    }
    else
    {
      CATMfErrUpdate *pErr = new CATMfErrUpdate();
      pErr->SetDiagnostic(CATUnicodeString("Solid Build produced null result body"));
      CATThrow(pErr);
    }
  }
  CATCatch(CATMfErrUpdate, pError)
  {
    rc = E_FAIL;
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
    rc = E_FAIL;
  }
  CATEndTry;

  // Safe pointer cleanup in reverse order
  if (pOperatorBool)            { delete pOperatorBool; pOperatorBool = NULL; }
  if (pSoftConfig)              { pSoftConfig->Release(); pSoftConfig = NULL; }
  if (piGeomFactory)            { piGeomFactory->Release(); piGeomFactory = NULL; }
  if (piProcReport)             { piProcReport->Release(); piProcReport = NULL; }
  if (pIShapeFeatureBodyOnThis) { pIShapeFeatureBodyOnThis->Release(); pIShapeFeatureBodyOnThis = NULL; }
  if (pIGeomElemOnResultOUT)    { pIGeomElemOnResultOUT->Release(); pIGeomElemOnResultOUT = NULL; }
  if (piUpdateErrorOnThis)      { piUpdateErrorOnThis->Release(); piUpdateErrorOnThis = NULL; }
  if (piBuildShape)             { piBuildShape->Release(); piBuildShape = NULL; }

  return rc;
}
