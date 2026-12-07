//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}ModifyCmd.h
// Changes one attribute of exactly one object, then reads it back.
//
// The command is started twice, once per target. The target is selected by
// the environment variable CADE_C3_MODIFY_TARGET, which the driver sets to
// "A" or "B" before the macro runs. The command reads the variable itself;
// the macro never passes the target, so one header serves both checks.
//
// A and B are never touched in the same run. The attribute written is the
// first default attribute of the target's StartUp (A: Length, a double; B:
// ToolEnabled, an int). The value written is the value read plus a fixed
// offset, so a read-back that equals the written value and differs from the
// value read before the write is evidence the attribute really changed.
//
// The command does not save and does not decide a verdict. It writes
// C3_modify.json with the before, written, and read-back values. The
// evaluator decides PASS or FAIL from those three numbers together with the
// macro trace.
//===================================================================

#ifndef {{PKG}}ModifyCmd_H
#define {{PKG}}ModifyCmd_H

#include "CATStateCommand.h"
#include "CATBoolean.h"
#include "CATISpecObject.h"
#include "CATIContainer.h"
#include "CATUnicodeString.h"

class {{PKG}}ModifyCmd : public CATStateCommand
{
    CATDeclareClass;

public:
    {{PKG}}ModifyCmd();
    virtual ~{{PKG}}ModifyCmd();
    virtual void BuildGraph();

private:
    {{PKG}}ModifyCmd(const {{PKG}}ModifyCmd&);
    {{PKG}}ModifyCmd& operator=(const {{PKG}}ModifyCmd&);

    HRESULT AcquirePart(CATIContainer*& piPrtContainer,
                        CATISpecObject_var& spPart,
                        CATUnicodeString& oStorageName);

    // Reads the target, writes one attribute, reads it back, and records all
    // three values. Never writes a verdict.
    void WriteModification(const CATISpecObject_var& spPart,
                           const CATUnicodeString& iStorageName,
                           const char* target);
};

#endif
