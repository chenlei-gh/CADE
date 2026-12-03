// ==============================================================================
// {{FEATURE_NAME}}CreateCmd.h — Creation & Insertion State Command
// Target: CATIA V5 R28 (CATStateCommand + CATIPrtProceduralView)
// ==============================================================================
#ifndef {{FEATURE_NAME}}CreateCmd_H
#define {{FEATURE_NAME}}CreateCmd_H

#include "CATStateCommand.h"
#include "CATBoolean.h"
#include "CATISpecObject.h"

class {{FEATURE_NAME}}CreateCmd : public CATStateCommand
{
  CmdDeclareResource({{FEATURE_NAME}}CreateCmd, CATStateCommand);

public:
  {{FEATURE_NAME}}CreateCmd();
  virtual ~{{FEATURE_NAME}}CreateCmd();

  virtual void BuildGraph();
  virtual CATBoolean ActionCreate(void* iData);

private:
  {{FEATURE_NAME}}CreateCmd(const {{FEATURE_NAME}}CreateCmd&);
  {{FEATURE_NAME}}CreateCmd& operator=(const {{FEATURE_NAME}}CreateCmd&);

  // Instantiates StartUp from catalog and inserts into active PartBody
  CATISpecObject_var InstantiateAndMountInPartBody();
};

#endif // {{FEATURE_NAME}}CreateCmd_H
