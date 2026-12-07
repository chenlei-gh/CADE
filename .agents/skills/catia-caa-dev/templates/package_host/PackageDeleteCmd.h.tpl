//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}DeleteCmd.h
// Removes exactly one object, then re-counts the tree.
//
// The target is selected by the environment variable CADE_C3_DELETE_TARGET,
// which the driver sets to "A" or "B". Each value is used against its own
// copy of the saved CATPart, so deleting one object can never be observed
// in a document the other deletion already changed.
//
// The command removes the target through CATIDescendants::RemoveChild on the
// object's father, then counts A and B again from the tree. The evidence is
// the recount, not the return of the removal call: a removal that reports
// success but leaves the object in place is a failure, and only the recount
// can show that.
//
// The command does not save and does not decide a verdict. It writes
// C3_delete.json with the counts before and after the removal.
//===================================================================

#ifndef {{PKG}}DeleteCmd_H
#define {{PKG}}DeleteCmd_H

#include "CATStateCommand.h"
#include "CATBoolean.h"
#include "CATISpecObject.h"
#include "CATIContainer.h"
#include "CATUnicodeString.h"

class {{PKG}}DeleteCmd : public CATStateCommand
{
    CATDeclareClass;

public:
    {{PKG}}DeleteCmd();
    virtual ~{{PKG}}DeleteCmd();
    virtual void BuildGraph();

private:
    {{PKG}}DeleteCmd(const {{PKG}}DeleteCmd&);
    {{PKG}}DeleteCmd& operator=(const {{PKG}}DeleteCmd&);

    HRESULT AcquirePart(CATIContainer*& piPrtContainer,
                        CATISpecObject_var& spPart,
                        CATUnicodeString& oStorageName);

    // Removes the target and writes C3_delete.json with the recount.
    // Never writes a verdict.
    void WriteDeletion(const CATISpecObject_var& spPart,
                       const CATUnicodeString& iStorageName,
                       const char* target);
};

#endif
