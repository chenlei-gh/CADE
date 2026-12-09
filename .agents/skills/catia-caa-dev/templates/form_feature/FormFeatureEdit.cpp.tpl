// ==============================================================================
// {{FEATURE_NAME}}Edit.cpp — CATIEdit Implementation
// Target: CATIA V5 R28 (ApplicationFrame / CATIEdit)
// ==============================================================================
// Double-click and "Definition .." both reach Activate(). The command returned
// here owns the whole editing session, so the feature does not need an embedded
// property panel.
//
// CATIEdit.h states for GetInPanelEditor: "Please implement GetPanelItem
// instead. Must return NULL." Both panel accessors therefore return NULL.
// ==============================================================================
#include "{{FEATURE_NAME}}Edit.h"
#include "TIE_CATIEdit.h"
#include "{{FEATURE_NAME}}CreateCmd.h"
#include "CATPathElement.h"
#include "CATISpecObject.h"

TIE_CATIEdit({{FEATURE_NAME}}Edit);

CATImplementClass({{FEATURE_NAME}}Edit, CodeExtension, CATBaseUnknown, {{FEATURE_NAME}});

{{FEATURE_NAME}}Edit::{{FEATURE_NAME}}Edit()
{
}

{{FEATURE_NAME}}Edit::~{{FEATURE_NAME}}Edit()
{
}

CATCommand *{{FEATURE_NAME}}Edit::Activate(CATPathElement *ipPath)
{
  if (ipPath == NULL) return NULL;

  CATBaseUnknown *pObj = ipPath->SearchObject(CATISpecObject::ClassName());
  if (pObj == NULL) return NULL;

  CATISpecObject *pFeature = NULL;
  HRESULT hr = pObj->QueryInterface(IID_CATISpecObject, (void**)&pFeature);
  pObj->Release();
  if (FAILED(hr) || pFeature == NULL) return NULL;

  // Ownership of pFeature is handed to the command; it releases it in its
  // destructor.
  CATCommand *pCmd = new {{FEATURE_NAME}}CreateCmd(pFeature);
  pFeature->Release();

  return pCmd;
}

CATDlgFrame *{{FEATURE_NAME}}Edit::GetInPanelEditor()
{
  // CATIEdit.h: "Must return NULL."
  return NULL;
}

CATDlgFrame *{{FEATURE_NAME}}Edit::GetPanelItem(CATDialog *iParent, const CATString &iTitle)
{
  // No embedded panel: editing happens through the command returned by Activate.
  return NULL;
}
