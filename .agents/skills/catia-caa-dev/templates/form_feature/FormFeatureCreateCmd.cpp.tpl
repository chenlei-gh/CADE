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
#include "CATIPrtContainer.h"
#include "CATIPrtProceduralView.h"
#include "CATIPrtPart.h"

// CATIA UI & Document Frameworks
#include "CATFrmEditor.h"
#include "CATDocument.h"
#include "CATInit.h"
#include "CATUnicodeString.h"
#include "CATDialogAgent.h"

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

  CATIPrtContainer* pPrtCont = (CATIPrtContainer*)pInit->GetInit("CATIPrtContainer");
  pInit->Release();
  pInit = NULL;
  if (!pPrtCont) return spFeature;

  CATISpecObject_var spPart = pPrtCont->GetPart();
  pPrtCont->Release();
  pPrtCont = NULL;
  if (spPart == NULL_var) return spFeature;

  CATIPrtPart* pPrtPart = NULL;
  rc = spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart);
  if (FAILED(rc) || !pPrtPart) return spFeature;

  CATISpecObject_var spCurrentBody = pPrtPart->GetCurrentBody();
  pPrtPart->Release();
  pPrtPart = NULL;
  if (spCurrentBody == NULL_var) return spFeature;

  // ----------------------------------------------------------------------------
  // Instantiate StartUp via CATOsmSUHandler
  // ----------------------------------------------------------------------------
  CATUnicodeString catalogName("{{CATALOG_NAME}}.CATfct");
  CATUnicodeString startupType("{{FEATURE_NAME}}");
  CATUnicodeString clientId("{{CLIENT_ID}}");

  CATOsmSUHandler suHandler(catalogName, startupType, clientId);
  rc = suHandler.Instanciate(spCurrentBody, spFeature);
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
  rc = spCurrentBody->QueryInterface(IID_CATIPrtProceduralView, (void**)&pPrtProcView);
  if (SUCCEEDED(rc) && pPrtProcView)
  {
    pPrtProcView->InsertInProceduralView(spFeature, spCurrentBody);
    pPrtProcView->Release();
    pPrtProcView = NULL;
  }

  // Update Part
  spPart->Update();

  return spFeature;
}
