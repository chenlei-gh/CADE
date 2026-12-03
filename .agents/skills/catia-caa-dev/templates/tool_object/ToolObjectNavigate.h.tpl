// ==============================================================================
// {{TOOL_NAME}}Navigate.h — CATINavigateObject Implementation
// Controls Specification Tree presentation for Part-Root Tool Objects
// ==============================================================================
#ifndef {{TOOL_NAME}}Navigate_H
#define {{TOOL_NAME}}Navigate_H

#include "CATBaseUnknown.h"
#include "CATListValCATBaseUnknown.h"
#include "CATListOfCATUnicodeString.h"

class {{TOOL_NAME}}Navigate : public CATBaseUnknown
{
  CATDeclareClass;

public:
  {{TOOL_NAME}}Navigate();
  virtual ~{{TOOL_NAME}}Navigate();

  // CATINavigateObject
  virtual CATListOfCATUnicodeString* GetIdentificators();
  virtual CATListValCATBaseUnknown_var* GetChildren();

private:
  {{TOOL_NAME}}Navigate(const {{TOOL_NAME}}Navigate&);
  {{TOOL_NAME}}Navigate& operator=(const {{TOOL_NAME}}Navigate&);
};

#endif // {{TOOL_NAME}}Navigate_H
