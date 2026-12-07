//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}ObserveCmd.h
// Read-only observer for the package. It counts A and B in the current
// Part and writes C2_observe.json, then ends.
//
// It creates nothing, mounts nothing, saves nothing, closes nothing, and
// deletes nothing. Save / close / reopen belong to the macro and must
// happen outside this command. The macro therefore decides whether the
// observation describes a reopened document or a restarted process; this
// command only reports what the tree contains.
//===================================================================

#ifndef {{PKG}}ObserveCmd_H
#define {{PKG}}ObserveCmd_H

#include "CATStateCommand.h"
#include "CATBoolean.h"
#include "CATISpecObject.h"
#include "CATIContainer.h"
#include "CATUnicodeString.h"

class {{PKG}}ObserveCmd : public CATStateCommand
{
    CATDeclareClass;

public:
    {{PKG}}ObserveCmd();
    virtual ~{{PKG}}ObserveCmd();
    virtual void BuildGraph();

private:
    {{PKG}}ObserveCmd(const {{PKG}}ObserveCmd&);
    {{PKG}}ObserveCmd& operator=(const {{PKG}}ObserveCmd&);

    // Reads the current editor's document. Returns the Part container
    // (QueryInterface'd as CATIContainer, AddRef'd), the Part object, and the
    // document's storage name. The caller releases piPrtContainer.
    // This is the only place the command touches the document, and it is
    // read-only.
    HRESULT AcquirePart(CATIContainer*& piPrtContainer,
                        CATISpecObject_var& spPart,
                        CATUnicodeString& oStorageName);

    // Counts A and B and writes C2_observe.json. Never writes a verdict:
    // status is OBSERVED when the Part was read, NOT_EVALUATED otherwise.
    void WriteObservation(const CATISpecObject_var& spPart,
                          const CATUnicodeString& iStorageName);
};

#endif
