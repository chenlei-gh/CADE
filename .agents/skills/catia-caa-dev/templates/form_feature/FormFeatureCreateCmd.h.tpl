// ==============================================================================
// {{FEATURE_NAME}}CreateCmd.h — Creation & Insertion State Command
// Target: CATIA V5 R28 (CATStateCommand + CATIPrtProceduralView)
// ==============================================================================
#ifndef {{FEATURE_NAME}}CreateCmd_H
#define {{FEATURE_NAME}}CreateCmd_H

#include "CATStateCommand.h"
#include "CATBoolean.h"
#include "CATISpecObject.h"
#include "CATUnicodeString.h"

class {{FEATURE_NAME}}CreateCmd : public CATStateCommand
{
  CmdDeclareResource({{FEATURE_NAME}}CreateCmd, CATStateCommand);

public:
  // Creation mode: instantiates a new feature from the catalog.
  {{FEATURE_NAME}}CreateCmd();
  // Edit mode: driven by {{FEATURE_NAME}}Edit::Activate on double-click.
  // The feature is AddRef'd and released in the destructor.
  {{FEATURE_NAME}}CreateCmd(CATISpecObject *iFeatureToEdit);
  virtual ~{{FEATURE_NAME}}CreateCmd();

  virtual void BuildGraph();
  virtual CATBoolean ActionCreate(void* iData);

private:
  {{FEATURE_NAME}}CreateCmd(const {{FEATURE_NAME}}CreateCmd&);
  {{FEATURE_NAME}}CreateCmd& operator=(const {{FEATURE_NAME}}CreateCmd&);

  // Instantiates StartUp from catalog and inserts into active PartBody
  CATISpecObject_var InstantiateAndMountInPartBody();

  // Edit mode: reads the current parameter values of _pEditedFeature into the
  // m_<name> working copies. Called by the edit constructor.
  void LoadEditedValues();

  // Edit mode: writes the m_<name> working copies back and triggers Update.
  // Returns TRUE on success.
  CATBoolean ApplyEditToFeature();

  // Non-NULL when this command was started through CATIEdit.
  CATISpecObject *_pEditedFeature;

  // Edit-mode working copies of the parameters, in the units the Algorithm
  // uses (millimetres for lengths). Loaded from the feature when the command
  // starts in edit mode and written back on OK. An editing UI would modify
  // these before calling ActionCreate; without a UI they simply round-trip the
  // current values, so a double-click never resets a user-modified parameter.
{{CMD_EDIT_PARAM_MEMBERS}}
};

#endif // {{FEATURE_NAME}}CreateCmd_H
