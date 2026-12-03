// ==============================================================================
// {{TOOL_NAME}}CreateCmd.h — Creation & Part-Root Mount Command
// Target: CATIA V5 R28 (CATStateCommand + CATIDescendants::Append)
// ==============================================================================
#ifndef {{TOOL_NAME}}CreateCmd_H
#define {{TOOL_NAME}}CreateCmd_H

#include "CATStateCommand.h"
#include "CATBoolean.h"
#include "CATISpecObject.h"

class {{TOOL_NAME}}CreateCmd : public CATStateCommand
{
  CmdDeclareResource({{TOOL_NAME}}CreateCmd, CATStateCommand);

public:
  {{TOOL_NAME}}CreateCmd();
  virtual ~{{TOOL_NAME}}CreateCmd();

  virtual void BuildGraph();
  virtual CATBoolean ActionCreate(void* iData);

private:
  {{TOOL_NAME}}CreateCmd(const {{TOOL_NAME}}CreateCmd&);
  {{TOOL_NAME}}CreateCmd& operator=(const {{TOOL_NAME}}CreateCmd&);

  // Instantiates StartUp from catalog and appends to Part root node
  CATISpecObject_var InstantiateAndMountUnderPartRoot();
};

#endif // {{TOOL_NAME}}CreateCmd_H
