//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}InspectCmd.h
// Read-only identification and path inspection for the package.
//
// It locates the single A feature and the single B tool object in the
// current Part, records each one's late type, and builds a CATPathElement
// from the Part down to the object. It then writes one C3_inspect.json.
//
// It creates nothing, mounts nothing, modifies nothing, and deletes
// nothing. The verdict for each of the four checks (identify A, identify B,
// path A, path B) is produced by the evidence evaluator, which sees the
// macro trace as well. This command only reports what the tree contains.
//===================================================================

#ifndef {{PKG}}InspectCmd_H
#define {{PKG}}InspectCmd_H

#include "CATStateCommand.h"
#include "CATBoolean.h"
#include "CATISpecObject.h"
#include "CATIContainer.h"
#include "CATUnicodeString.h"

class {{PKG}}InspectCmd : public CATStateCommand
{
    CATDeclareClass;

public:
    {{PKG}}InspectCmd();
    virtual ~{{PKG}}InspectCmd();
    virtual void BuildGraph();

private:
    {{PKG}}InspectCmd(const {{PKG}}InspectCmd&);
    {{PKG}}InspectCmd& operator=(const {{PKG}}InspectCmd&);

    // Reads the current editor's document. Returns the Part container
    // (AddRef'd), the Part object, and the document's storage name. The
    // caller releases piPrtContainer. Read-only.
    HRESULT AcquirePart(CATIContainer*& piPrtContainer,
                        CATISpecObject_var& spPart,
                        CATUnicodeString& oStorageName);

    // Locates A and B, builds a path to each, and writes C3_inspect.json.
    // Never writes a verdict: status is OBSERVED when the Part was read,
    // NOT_EVALUATED otherwise.
    void WriteInspection(const CATISpecObject_var& spPart,
                         const CATUnicodeString& iStorageName);
};

#endif
