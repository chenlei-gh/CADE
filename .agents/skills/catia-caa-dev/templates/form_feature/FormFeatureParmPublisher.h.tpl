// ==============================================================================
// {{FEATURE_NAME}}ParmPublisher.h — CATIParmPublisher Implementation
// Target: CATIA V5 R28 (KnowledgeInterfaces / CATParmPublisherAdapter)
// ==============================================================================
// Exposes this feature's own attributes to the CATIA parameter panel and F(x).
//
// Contract (see {{FEATURE_NAME}}ParmPublisher.cpp for the full rationale):
//   - The catalog MUST declare `component `components` #list`.
//     CATParmPublisherAdapter stores user-appended objects in that attribute;
//     without it Append/RemoveChild silently do nothing.
//   - Panel visibility is decided here, NOT by the #in/#out keyword in the
//     catalog. #in/#out only controls update propagation.
// ==============================================================================
#ifndef {{FEATURE_NAME}}ParmPublisher_H
#define {{FEATURE_NAME}}ParmPublisher_H

#include "CATParmPublisherAdapter.h"
#include "CATLISTV_CATISpecObject.h"
#include "CATIContainer.h"

class CATIVisitor;

class {{FEATURE_NAME}}ParmPublisher : public CATParmPublisherAdapter
{
  CATDeclareClass;

public:
  {{FEATURE_NAME}}ParmPublisher();
  virtual ~{{FEATURE_NAME}}ParmPublisher();

  // CATIParmPublisher
  virtual void Append(const CATISpecObject_var &iKBwareObject);
  virtual void RemoveChild(const CATISpecObject_var &iKBwareObject);
  virtual void GetDirectChildren(CATClassId iIntfName, CATListValCATISpecObject_var &oList);
  virtual void GetAllChildren(CATClassId iIntfName, CATListValCATISpecObject_var &oListFound);
  virtual void VisitChildren(CATIVisitor *iVisitor, const int iRecursively = 0);
  virtual boolean AllowUserAppend() const;
  virtual CATIContainer_var GetContainer();

private:
  // Appends every own attribute whose value implements iIntfName.
  // Shared by GetDirectChildren and VisitChildren.
  void AddOwnAttributes(CATClassId iIntfName, CATListValCATISpecObject_var &oLst);

  {{FEATURE_NAME}}ParmPublisher(const {{FEATURE_NAME}}ParmPublisher&);
  {{FEATURE_NAME}}ParmPublisher& operator=(const {{FEATURE_NAME}}ParmPublisher&);
};

#endif // {{FEATURE_NAME}}ParmPublisher_H
