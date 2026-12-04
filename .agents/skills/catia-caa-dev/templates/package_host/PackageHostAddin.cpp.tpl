//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}HostAddin.cpp
// Header identifier: "{{PKG}}HostMod.{{PKG}}CreateCmd"
// The macro must pass exactly this string to CATIA.StartCommand.
//===================================================================

#include "{{PKG}}HostAddin.h"
#include "CATIAfrGeneralWksAddin.h"
#include "CATCreateWorkshop.h"
#include "CATCommandHeader.h"

MacDeclareHeader({{PKG}}CreateCmdHdr);

CATImplementClass({{PKG}}HostAddin, DataExtension, CATBaseUnknown, {{PKG}}HostAddin);

#include <TIE_CATIAfrGeneralWksAddin.h>
TIE_CATIAfrGeneralWksAddin({{PKG}}HostAddin);

{{PKG}}HostAddin::{{PKG}}HostAddin() : CATBaseUnknown()
{
}

{{PKG}}HostAddin::~{{PKG}}HostAddin()
{
}

void {{PKG}}HostAddin::CreateCommands()
{
    new {{PKG}}CreateCmdHdr(
        "{{PKG}}HostMod.{{PKG}}CreateCmd",
        "{{PKG}}HostMod",
        "{{PKG}}CreateCmd",
        (void*)NULL);
}

CATCmdContainer* {{PKG}}HostAddin::CreateToolbars()
{
    // No Starter: the evidence command is started by macro, not by a button.
    NewAccess(CATCmdContainer, pToolbar, {{PKG}}HostTlb);
    AddToolbarView(pToolbar, 1, Right);
    return pToolbar;
}
