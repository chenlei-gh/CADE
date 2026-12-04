// ==============================================================================
// {{FEATURE_NAME}}CreateCmd.cpp — Creation & Insertion State Command
// Target: CATIA V5 R28 (CATOsmSUHandler + CATIPrtProceduralView pattern)
// ==============================================================================
#include "{{FEATURE_NAME}}CreateCmd.h"

// CATIA Modeler & Spec Frameworks
#include "CATOsmSUHandler.h"
#include "CATISpecObject.h"
#include "CATISpecAttrAccess.h"
#include "CATISpecAttrKey.h"
#include "CATIContainer.h"
#include "CATIPrtContainer.h"
#include "CATIPrtProceduralView.h"
#include "CATIPrtPart.h"
#include "CATIBasicTool.h"

// CATIA UI & Document Frameworks
#include "CATCreateExternalObject.h"
#include "CATFrmEditor.h"
#include "CATDocument.h"
#include "CATInit.h"
#include "CATUnicodeString.h"
#include "CATDialogAgent.h"
#include "CATError.h"

CATCreateClass({{FEATURE_NAME}}CreateCmd);

{{FEATURE_NAME}}CreateCmd::{{FEATURE_NAME}}CreateCmd()
  : CATStateCommand("{{FEATURE_NAME}}CreateCmd")
{
}

{{FEATURE_NAME}}CreateCmd::~{{FEATURE_NAME}}CreateCmd()
{
}

void {{FEATURE_NAME}}CreateCmd::BuildGraph()
{
  CATDialogAgent* pAgent = new CATDialogAgent("CreateAgent");
  CATDialogState* pInitialState = GetInitialState("InitialState");
  if (pInitialState && pAgent)
  {
    pInitialState->AddDialogAgent(pAgent);
    AddTransition(
      pInitialState,
      NULL,
      IsOutputSetCondition(pAgent),
      Action((ActionMethod)&{{FEATURE_NAME}}CreateCmd::ActionCreate)
    );
  }
}

CATBoolean {{FEATURE_NAME}}CreateCmd::ActionCreate(void* iData)
{
  CATISpecObject_var spFeature = InstantiateAndMountInPartBody();
  return (spFeature != NULL_var) ? TRUE : FALSE;
}

CATISpecObject_var {{FEATURE_NAME}}CreateCmd::InstantiateAndMountInPartBody()
{
  CATISpecObject_var spFeature;

  CATFrmEditor* pEditor = CATFrmEditor::GetCurrentEditor();
  if (!pEditor) return spFeature;

  CATDocument* pDoc = pEditor->GetDocument();
  if (!pDoc) return spFeature;

  CATInit* pInit = NULL;
  HRESULT rc = pDoc->QueryInterface(IID_CATInit, (void**)&pInit);
  if (FAILED(rc) || !pInit) return spFeature;

  CATIPrtContainer* pPrtCont = (CATIPrtContainer*)pInit->GetRootContainer("CATIPrtContainer");
  pInit->Release();
  pInit = NULL;
  if (!pPrtCont) return spFeature;

  CATISpecObject_var spPart = pPrtCont->GetPart();
  CATIContainer* piPrtContainer = NULL;
  rc = pPrtCont->QueryInterface(IID_CATIContainer, (void**)&piPrtContainer);
  pPrtCont->Release();
  pPrtCont = NULL;
  if (spPart == NULL_var || FAILED(rc) || !piPrtContainer)
  {
    if (piPrtContainer) { piPrtContainer->Release(); piPrtContainer = NULL; }
    return spFeature;
  }

  CATIPrtPart* pPrtPart = NULL;
  rc = spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart);
  if (FAILED(rc) || !pPrtPart)
  {
    piPrtContainer->Release();
    piPrtContainer = NULL;
    return spFeature;
  }

  CATIBasicTool_var spCurrentTool = pPrtPart->GetCurrentTool();
  pPrtPart->Release();
  pPrtPart = NULL;
  CATISpecObject_var spCurrentBody = spCurrentTool;
  if (spCurrentBody == NULL_var)
  {
    piPrtContainer->Release();
    piPrtContainer = NULL;
    return spFeature;
  }

  // ----------------------------------------------------------------------------
  // Instantiate StartUp via CATOsmSUHandler (startupType, clientId, catalogName)
  // ----------------------------------------------------------------------------
  CATUnicodeString catalogName("{{CATALOG_NAME}}.CATfct");
  CATUnicodeString startupType("{{FEATURE_NAME}}");
  CATUnicodeString clientId("{{CLIENT_ID}}");

  // R28 E5: Instanciate throws CATError when the catalog is missing.
  // The container argument is the Part container (CATIPrtContainer as CATIContainer).
  CATTry
  {
    CATOsmSUHandler suHandler(startupType, clientId, catalogName);
    rc = suHandler.Instanciate(spFeature, piPrtContainer, NULL);
  }
  CATCatch(CATError, err)
  {
    if (err) ::Flush(err);
    rc = E_FAIL;
  }
  CATEndTry
  piPrtContainer->Release();
  piPrtContainer = NULL;
  if (FAILED(rc) || spFeature == NULL_var)
  {
    return spFeature;
  }

  // ----------------------------------------------------------------------------
  // Set default parameters
  // ----------------------------------------------------------------------------
  CATISpecAttrAccess* piAttrAccess = NULL;
  rc = spFeature->QueryInterface(IID_CATISpecAttrAccess, (void**)&piAttrAccess);
  if (SUCCEEDED(rc) && piAttrAccess)
  {
{{CMD_INIT_FEATURE_ATTRS}}
    piAttrAccess->Release();
    piAttrAccess = NULL;
  }

  // ----------------------------------------------------------------------------
  // Mount in PartBody solid procedural view
  // ----------------------------------------------------------------------------
  CATIPrtProceduralView* pPrtProcView = NULL;
  rc = spFeature->QueryInterface(IID_CATIPrtProceduralView, (void**)&pPrtProcView);
  if (SUCCEEDED(rc) && pPrtProcView)
  {
    // R28 E5: an invalid destination throws CATInternalError.
    CATTry
    {
      pPrtProcView->InsertInProceduralView(spCurrentBody);
    }
    CATCatch(CATError, err)
    {
      if (err) ::Flush(err);
    }
    CATEndTry
    pPrtProcView->Release();
    pPrtProcView = NULL;
  }

  // Update Part
  spPart->Update();

  return spFeature;
}
