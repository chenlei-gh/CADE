// ==============================================================================
// {{FEATURE_NAME}}ParmPublisher.cpp — CATIParmPublisher Implementation
// Target: CATIA V5 R28 (KnowledgeInterfaces / CATParmPublisherAdapter)
// ==============================================================================
// Why this class is required:
//   Without a CATIParmPublisher implementation, the CATIA parameter panel and
//   F(x) show nothing for this feature, even when every attribute is correctly
//   declared in the catalog and holds a valid CATICkeParm.
//
// Official references (B28 CAADoc, both shipped and usable):
//   1. CAALiteralFeatures.edu/CAALifBasis.m/src/CAALifMyPublisher.cpp
//      - Append / RemoveChild operate on the "components" attribute
//      - GetDirectChildren uses TestAttributeValue + GetListSize + ListSpecObjects
//      - GetAllChildren recurses into components implementing CATIParmPublisher
//      - VisitChildren calls iVisitor->Visit(...) on each child
//   2. CAAMechanicalModeler.edu/CAAMmrCCDataExtension.m/src/
//      CAAEMmrCCDataExtensionParmPublisher.cpp
//      - GetDirectChildren / GetAllChildren MUST first call
//        CATParmPublisherAdapter::GetXxx, so that Knowledge-managed parameters
//        and relations are not lost, then append own parameters.
//
// CATParmPublisherAdapter.h (L32-35) states:
//   "This default implementation uses an attribute of kind tk_list(tk_component)
//    to store relations and user parameters. You should override method returning
//    the attribute key where those objects will be stored and appended."
//   => the catalog MUST declare `component `components` #list`.
//
// Update-propagation note: keep own attributes as `#in` in the catalog.
//   In : a modification of the attribute value affects the update status of the feature
//   Out: any modification affects other attributes linked to this one
//   (absent) : neutral, ignored by the update engine
// `#out` must NOT be used for panel-editable parameters: changing such a value
// does not mark the host feature for update, so no CATIBuild::Build is dispatched.
// ==============================================================================
#include "{{FEATURE_NAME}}ParmPublisher.h"
#include "TIE_CATIParmPublisher.h"
#include "CATISpecAttrAccess.h"
#include "CATISpecAttrKey.h"
#include "CATISpecObject.h"
#include "CATIParmPublisher.h"
#include "CATIVisitor.h"
#include "CATLISTV_CATBaseUnknown.h"
// CATListValCATInterfaceObject_var is declared through CATLISTV_CATBaseUnknown.h
#include "CATLISTV_CATISpecObject.h"

TIE_CATIParmPublisher({{FEATURE_NAME}}ParmPublisher);

CATImplementClass({{FEATURE_NAME}}ParmPublisher, CodeExtension, CATBaseUnknown, {{FEATURE_NAME}});

// ------------------------------------------------------------------------------
// Own parameter attributes, one entry per `specobject` attribute declared in the
// catalog. Values are created by {{FEATURE_NAME}}CreateCmd through
// CATICkeParmFactory and assigned with SetSpecObject, so they implement
// CATICkeParm / CATICkeInst and are recognised as editable parameters.
//
// Generated from the `parameters` list; entries without a catalog declaration
// are skipped at runtime, so catalog evolution stays tolerated.
// ------------------------------------------------------------------------------
static const char *const {{FEATURE_NAME}}ParmAttrs[] = {
{{PARM_ATTR_ENTRIES}}
    NULL
};

{{FEATURE_NAME}}ParmPublisher::{{FEATURE_NAME}}ParmPublisher()
{
}

{{FEATURE_NAME}}ParmPublisher::~{{FEATURE_NAME}}ParmPublisher()
{
}

// ------------------------------------------------------------------------------
// Append: stores the user parameter / relation in the "components" attribute.
// ------------------------------------------------------------------------------
void {{FEATURE_NAME}}ParmPublisher::Append(const CATISpecObject_var &iKBwareObject)
{
  CATISpecAttrAccess_var spSak(this);
  if (NULL_var == spSak) return;

  CATISpecAttrKey *pKey = spSak->GetAttrKey("components");
  if (pKey != NULL)
  {
    spSak->SetSpecObject(pKey, iKBwareObject);
    pKey->Release();
  }
}

// ------------------------------------------------------------------------------
// RemoveChild: detaches the object from the "components" attribute.
// ------------------------------------------------------------------------------
void {{FEATURE_NAME}}ParmPublisher::RemoveChild(const CATISpecObject_var &iKBwareObject)
{
  CATISpecAttrAccess_var spSak(this);
  if (NULL_var == spSak) return;

  CATISpecAttrKey *pKey = spSak->GetAttrKey("components");
  if (pKey != NULL)
  {
    spSak->RemoveSpecObject(pKey, iKBwareObject);
    pKey->Release();
  }
}

// ------------------------------------------------------------------------------
// AddOwnAttributes: appends every own attribute whose value implements iIntfName.
// ------------------------------------------------------------------------------
void {{FEATURE_NAME}}ParmPublisher::AddOwnAttributes(CATClassId iIntfName,
                                                    CATListValCATISpecObject_var &oLst)
{
  CATISpecAttrAccess_var spSpecAccess(this);
  if (NULL_var == spSpecAccess) return;

  for (int i = 0; {{FEATURE_NAME}}ParmAttrs[i] != NULL; ++i)
  {
    CATISpecAttrKey *pKey = spSpecAccess->GetAttrKey({{FEATURE_NAME}}ParmAttrs[i]);
    if (pKey == NULL) continue;   // attribute not declared in the catalog

    CATISpecObject *pObj = spSpecAccess->GetSpecObject(pKey);
    pKey->Release();
    if (pObj == NULL) continue;   // declared but not yet valuated

    CATISpecObject_var spParam(pObj);
    pObj->Release();
    if (NULL_var == spParam) continue;

    CATBaseUnknown *pAsked = spParam->QueryInterface(iIntfName);
    if (pAsked != NULL)
    {
      pAsked->Release();
      oLst.Append(spParam);
    }
  }
}

// ------------------------------------------------------------------------------
// GetDirectChildren:
//   1. adapter first — required, otherwise Knowledge-managed parameters vanish
//   2. own attributes
//   3. objects appended by the user into "components"
// ------------------------------------------------------------------------------
void {{FEATURE_NAME}}ParmPublisher::GetDirectChildren(CATClassId iIntfName,
                                                     CATListValCATISpecObject_var &oLst)
{
  // 1. Knowledge-managed parameters and relations
  CATParmPublisherAdapter::GetDirectChildren(iIntfName, oLst);

  // 2. Own attribute parameters
  AddOwnAttributes(iIntfName, oLst);

  // 3. Objects appended into "components"
  CATISpecAttrAccess_var spSpecAccess(this);
  if (NULL_var == spSpecAccess) return;

  CATISpecAttrKey *pKey = spSpecAccess->GetAttrKey("components");
  if (pKey == NULL) return;

  if (spSpecAccess->TestAttributeValue(pKey) && spSpecAccess->GetListSize(pKey) != 0)
  {
    CATListValCATInterfaceObject_var *pLis =
        spSpecAccess->ListSpecObjects(pKey, CATIParmPublisher::ClassName());
    if (pLis != NULL)
    {
      int size = pLis->Size();
      for (int i = 1; i <= size; ++i)
      {
        oLst.Append((*pLis)[i]);
      }
      delete pLis;
    }
  }
  pKey->Release();
}

// ------------------------------------------------------------------------------
// GetAllChildren: direct children plus recursion into components that
// themselves implement CATIParmPublisher.
// ------------------------------------------------------------------------------
void {{FEATURE_NAME}}ParmPublisher::GetAllChildren(CATClassId iIntfName,
                                                  CATListValCATISpecObject_var &oLst)
{
  GetDirectChildren(iIntfName, oLst);

  CATISpecAttrAccess_var spSpecAccess(this);
  if (NULL_var == spSpecAccess) return;

  CATISpecAttrKey *pKey = spSpecAccess->GetAttrKey("components");
  if (pKey == NULL) return;

  if (spSpecAccess->TestAttributeValue(pKey) && spSpecAccess->GetListSize(pKey) != 0)
  {
    CATListValCATInterfaceObject_var *pLis =
        spSpecAccess->ListSpecObjects(pKey, CATIParmPublisher::ClassName());
    if (pLis != NULL)
    {
      int size = pLis->Size();
      for (int i = 1; i <= size; ++i)
      {
        CATIParmPublisher_var spDes = (*pLis)[i];
        if (!!spDes) spDes->GetAllChildren(iIntfName, oLst);
      }
      delete pLis;
    }
  }
  pKey->Release();
}

// ------------------------------------------------------------------------------
// VisitChildren: the recommended entry point. Visits adapter-managed children,
// own attributes and "components" entries; stops as soon as a Visit fails.
// ------------------------------------------------------------------------------
void {{FEATURE_NAME}}ParmPublisher::VisitChildren(CATIVisitor *iVisitor, const int iRecursively)
{
  if (iVisitor == NULL) return;

  CATLISTV(CATISpecObject_var) liste;
  CATLISTV(CATISpecObject_var) tmp;

  // 1. Knowledge-managed parameters and relations
  CATParmPublisherAdapter::GetDirectChildren("CATISpecObject", tmp);
  for (int i = 1; i <= tmp.Size(); ++i) liste.Append(tmp[i]);

  // 2. Own attribute parameters
  AddOwnAttributes("CATBaseUnknown", liste);

  // 3. Objects appended into "components"
  CATISpecAttrAccess_var spSpecAccess(this);
  if (NULL_var != spSpecAccess)
  {
    CATISpecAttrKey *pKey = spSpecAccess->GetAttrKey("components");
    if (pKey != NULL)
    {
      if (spSpecAccess->TestAttributeValue(pKey) && spSpecAccess->GetListSize(pKey) != 0)
      {
        CATListValCATInterfaceObject_var *pLis =
            spSpecAccess->ListSpecObjects(pKey, CATISpecObject::ClassName());
        if (pLis != NULL)
        {
          for (int i = 1; i <= pLis->Size(); ++i) liste.Append((*pLis)[i]);
          delete pLis;
        }
      }
      pKey->Release();
    }
  }

  for (int i = 1; i <= liste.Size(); ++i)
  {
    CATBaseUnknown_var elem = liste[i];
    if (!!elem)
    {
      HRESULT hr = iVisitor->Visit(elem);
      if (!SUCCEEDED(hr)) return;   // official contract: a failed Visit ends the scan
    }
  }

  if (iRecursively && NULL_var != spSpecAccess)
  {
    CATISpecAttrKey *pKey = spSpecAccess->GetAttrKey("components");
    if (pKey != NULL)
    {
      if (spSpecAccess->TestAttributeValue(pKey) && spSpecAccess->GetListSize(pKey) != 0)
      {
        CATListValCATInterfaceObject_var *pLis =
            spSpecAccess->ListSpecObjects(pKey, CATIParmPublisher::ClassName());
        if (pLis != NULL)
        {
          for (int i = 1; i <= pLis->Size(); ++i)
          {
            CATIParmPublisher_var spPublisher = (*pLis)[i];
            if (spPublisher != NULL_var)
            {
              spPublisher->VisitChildren(iVisitor, iRecursively);
            }
          }
          delete pLis;
        }
      }
      pKey->Release();
    }
  }
}

boolean {{FEATURE_NAME}}ParmPublisher::AllowUserAppend() const
{
  return FALSE;
}

CATIContainer_var {{FEATURE_NAME}}ParmPublisher::GetContainer()
{
  CATIContainer_var spContainer;
  CATISpecObject_var spSpec(this);
  if (spSpec != NULL_var)
  {
    spContainer = spSpec->GetFeatContainer();
  }
  return spContainer;
}
