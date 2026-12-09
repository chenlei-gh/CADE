// ==============================================================================
// {{FEATURE_NAME}}Edit.h — CATIEdit Implementation
// Target: CATIA V5 R28 (ApplicationFrame / CATIEdit)
// ==============================================================================
// Provides the double-click edit behaviour of the feature in the
// specification tree.
//
// Design decision: double-click opens the creation/editing command, NOT an
// embedded property panel. GetPanelItem / GetInPanelEditor therefore return
// NULL. This matches the reference implementation and avoids inventing a
// panel layout the feature does not have.
// ==============================================================================
#ifndef {{FEATURE_NAME}}Edit_H
#define {{FEATURE_NAME}}Edit_H

#include "CATBaseUnknown.h"

class CATCommand;
class CATPathElement;
class CATDlgFrame;
class CATDialog;
class CATString;

class {{FEATURE_NAME}}Edit : public CATBaseUnknown
{
  CATDeclareClass;

public:
  {{FEATURE_NAME}}Edit();
  virtual ~{{FEATURE_NAME}}Edit();

  // CATIEdit
  virtual CATCommand *Activate(CATPathElement *iPathElement);
  virtual CATDlgFrame *GetInPanelEditor();
  virtual CATDlgFrame *GetPanelItem(CATDialog *iParent, const CATString &iTitle);

private:
  {{FEATURE_NAME}}Edit(const {{FEATURE_NAME}}Edit&);
  {{FEATURE_NAME}}Edit& operator=(const {{FEATURE_NAME}}Edit&);
};

#endif // {{FEATURE_NAME}}Edit_H
