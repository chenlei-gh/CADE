//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}CreateCmd.h
// Creates one A (PartBody feature) and one B (Part-root tool object) in the
// current Part, writes C1_coexist.json, then ends.
// It does not save, close, update, or delete anything. Saving and quitting
// belong to the macro and must happen after this command is destroyed.
//===================================================================

#ifndef {{PKG}}CreateCmd_H
#define {{PKG}}CreateCmd_H

#include "CATStateCommand.h"
#include "CATBoolean.h"
#include "CATISpecObject.h"
#include "CATIContainer.h"

class {{PKG}}CreateCmd : public CATStateCommand
{
    CATDeclareClass;

public:
    {{PKG}}CreateCmd();
    virtual ~{{PKG}}CreateCmd();
    virtual void BuildGraph();

private:
    {{PKG}}CreateCmd(const {{PKG}}CreateCmd&);
    {{PKG}}CreateCmd& operator=(const {{PKG}}CreateCmd&);

    // Reads the current editor's document and returns its Part container
    // (QueryInterface'd as CATIContainer, AddRef'd) and the Part object.
    // The caller releases piPrtContainer.
    HRESULT AcquirePart(CATIContainer*& piPrtContainer, CATISpecObject_var& spPart);

    // Public-API instantiation. No A/B function is called.
    CATISpecObject_var InstantiateA(CATIContainer* piPrtContainer);
    CATISpecObject_var InstantiateB(CATIContainer* piPrtContainer);

    // Mount steps.
    HRESULT MountA(const CATISpecObject_var& spFeature, const CATISpecObject_var& spPart);
/*CADE:SET*/
    HRESULT MountB(const CATISpecObject_var& spTool, const CATISpecObject_var& spPart);
/*CADE:ELEMENT*/
    // R28 cannot append a MechanicalElement StartUp to the Part root, so B
    // hangs under a MechanicalSet container the Host creates first.
    CATISpecObject_var InstantiateBContainer(CATIContainer* piPrtContainer);
    HRESULT MountB(const CATISpecObject_var& spTool, const CATISpecObject_var& spPart,
                   const CATISpecObject_var& spContainer);
/*CADE:END*/

    // Counts A and B in the tree after creation and writes C1_coexist.json.
    void WriteC1Evidence(const CATISpecObject_var& spPart);
};

#endif
