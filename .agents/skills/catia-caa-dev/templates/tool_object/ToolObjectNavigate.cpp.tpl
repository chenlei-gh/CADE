// ==============================================================================
// {{TOOL_NAME}}Navigate.cpp — CATINavigateObject Implementation
// Target: CATIA V5 R28 (ObjectSpecsModeler / SpecTree Navigation)
// ==============================================================================
#include "{{TOOL_NAME}}Navigate.h"
#include "CATINavigateObject.h"
#include "CATIAlias.h"
#include "CATIDescendants.h"
#include "CATLISTV_CATISpecObject.h"
#include "CATISpecObject.h"
#include "CATUnicodeString.h"

CATImplementClass({{TOOL_NAME}}Navigate,
                  DataExtension,
                  CATBaseUnknown,
                  {{TOOL_NAME}});

#include "TIE_CATINavigateObject.h"
TIE_CATINavigateObject({{TOOL_NAME}}Navigate);

{{TOOL_NAME}}Navigate::{{TOOL_NAME}}Navigate()
{
}

{{TOOL_NAME}}Navigate::~{{TOOL_NAME}}Navigate()
{
}

CATListOfCATUnicodeString* {{TOOL_NAME}}Navigate::GetIdentificators()
{
  CATListOfCATUnicodeString* pList = new CATListOfCATUnicodeString();
  CATIAlias* pAlias = NULL;
  HRESULT rc = QueryInterface(IID_CATIAlias, (void**)&pAlias);
  if (SUCCEEDED(rc) && pAlias)
  {
    pList->Append(pAlias->GetAlias());
    pAlias->Release();
    pAlias = NULL;
  }
  else
  {
    pList->Append(CATUnicodeString("{{TOOL_NAME}}"));
  }
  return pList;
}

CATListValCATBaseUnknown_var* {{TOOL_NAME}}Navigate::GetChildren()
{
  CATListValCATBaseUnknown_var* pChildrenList = new CATListValCATBaseUnknown_var();

  CATIDescendants* pDescendants = NULL;
  HRESULT rc = QueryInterface(IID_CATIDescendants, (void**)&pDescendants);
  if (SUCCEEDED(rc) && pDescendants)
  {
    CATListValCATISpecObject_var specChildren;
    CATClassId classId = "CATISpecObject";
    pDescendants->GetDirectChildren(classId, specChildren);
    for (int i = 1; i <= specChildren.Size(); ++i)
    {
      CATBaseUnknown_var spChild = specChildren[i];
      if (spChild != NULL_var)
      {
        pChildrenList->Append(spChild);
      }
    }
    pDescendants->Release();
    pDescendants = NULL;
  }

  return pChildrenList;
}
