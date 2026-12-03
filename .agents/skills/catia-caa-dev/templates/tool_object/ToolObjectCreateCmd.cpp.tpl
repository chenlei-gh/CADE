// ==============================================================================
// {{TOOL_NAME}}CreateCmd.cpp — Creation & Part-Root Mount Command
// Target: CATIA V5 R28 (CATOsmSUHandler + CATIDescendants::Append pattern)
// ==============================================================================
#include "{{TOOL_NAME}}CreateCmd.h"

// CATIA Modeler & Spec Frameworks
#include "CATOsmSUHandler.h"
#include "CATISpecObject.h"
#include "CATISpecAttrAccess.h"
#include "CATISpecAttrKey.h"
#include "CATIDescendants.h"
#include "CATIContainer.h"
#include "CATIPrtContainer.h"
#include "CATIPrtPart.h"
#include "LifeCycleObject.h"

// CATIA UI & Document Frameworks
#include "CATCreateExternalObject.h"
#include "CATFrmEditor.h"
#include "CATDocument.h"
#include "CATInit.h"
#include "CATUnicodeString.h"
#include "CATDialogAgent.h"

CATCreateClass({{TOOL_NAME}}CreateCmd);

{{TOOL_NAME}}CreateCmd::{{TOOL_NAME}}CreateCmd()
  : CATStateCommand("{{TOOL_NAME}}CreateCmd")
{
}

{{TOOL_NAME}}CreateCmd::~{{TOOL_NAME}}CreateCmd()
{
}

void {{TOOL_NAME}}CreateCmd::BuildGraph()
{
  CATDialogAgent* pAgent = new CATDialogAgent("CreateToolAgent");
  CATDialogState* pInitialState = GetInitialState("InitialState");
  if (pInitialState && pAgent)
  {
    pInitialState->AddDialogAgent(pAgent);
    AddTransition(
      pInitialState,
      NULL,
      IsOutputSetCondition(pAgent),
      Action((ActionMethod)&{{TOOL_NAME}}CreateCmd::ActionCreate)
    );
  }
}

CATBoolean {{TOOL_NAME}}CreateCmd::ActionCreate(void* iData)
{
  CATISpecObject_var spTool = InstantiateAndMountUnderPartRoot();
  return (spTool != NULL_var) ? TRUE : FALSE;
}

CATISpecObject_var {{TOOL_NAME}}CreateCmd::InstantiateAndMountUnderPartRoot()
{
  CATISpecObject_var spTool;

  CATFrmEditor* pEditor = CATFrmEditor::GetCurrentEditor();
  if (!pEditor) return spTool;

  CATDocument* pDoc = pEditor->GetDocument();
  if (!pDoc) return spTool;

  CATInit* pInit = NULL;
  HRESULT rc = pDoc->QueryInterface(IID_CATInit, (void**)&pInit);
  if (FAILED(rc) || !pInit) return spTool;

  CATIPrtContainer* pPrtCont = (CATIPrtContainer*)pInit->GetRootContainer("CATIPrtContainer");
  pInit->Release();
  pInit = NULL;
  if (!pPrtCont) return spTool;

  CATISpecObject_var spPart = pPrtCont->GetPart();
  CATIContainer* piPrtContainer = NULL;
  rc = pPrtCont->QueryInterface(IID_CATIContainer, (void**)&piPrtContainer);
  pPrtCont->Release();
  pPrtCont = NULL;
  if (spPart == NULL_var || FAILED(rc) || !piPrtContainer)
  {
    if (piPrtContainer) { piPrtContainer->Release(); piPrtContainer = NULL; }
    return spTool;
  }

  // ----------------------------------------------------------------------------
  // Instantiate B-Class StartUp via CATOsmSUHandler (startupType, clientId, catalogName)
  // ----------------------------------------------------------------------------
  CATUnicodeString catalogName("{{CATALOG_NAME}}.CATfct");
  CATUnicodeString startupType("{{TOOL_NAME}}");
  CATUnicodeString clientId("{{CLIENT_ID}}");

  CATOsmSUHandler suHandler(startupType, clientId, catalogName);
  rc = suHandler.Instanciate(spTool, piPrtContainer);
  piPrtContainer->Release();
  piPrtContainer = NULL;
  if (FAILED(rc) || spTool == NULL_var)
  {
    return spTool;
  }

  // ----------------------------------------------------------------------------
  // Set default parameters
  // ----------------------------------------------------------------------------
  CATISpecAttrAccess* piAttrAccess = NULL;
  rc = spTool->QueryInterface(IID_CATISpecAttrAccess, (void**)&piAttrAccess);
  if (SUCCEEDED(rc) && piAttrAccess)
  {
{{CMD_INIT_TOOL_ATTRS}}
    piAttrAccess->Release();
    piAttrAccess = NULL;
  }

  // ----------------------------------------------------------------------------
  // Mount at Part Root via CATIDescendants::Append
  // ----------------------------------------------------------------------------
  CATIDescendants* pPartDescendants = NULL;
  rc = spPart->QueryInterface(IID_CATIDescendants, (void**)&pPartDescendants);
  if (SUCCEEDED(rc) && pPartDescendants)
  {
    pPartDescendants->Append(spTool);
    pPartDescendants->Release();
    pPartDescendants = NULL;
  }
  else
  {
    // Append failed: Roll back instance using LifeCycleObject::remove()
    LifeCycleObject_var spLifeCycle = spTool;
    if (spLifeCycle != NULL_var)
    {
      spLifeCycle->remove();
    }
    spTool = NULL_var;
  }

  return spTool;
}
