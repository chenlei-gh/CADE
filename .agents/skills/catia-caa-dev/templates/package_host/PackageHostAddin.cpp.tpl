//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}HostAddin.cpp
// Header identifiers:
//   "{{PKG}}HostMod.{{PKG}}CreateCmd"   creates A and B, writes C1 evidence
//   "{{PKG}}HostMod.{{PKG}}ObserveCmd"  reads the tree, writes C2 evidence
//   "{{PKG}}HostMod.{{PKG}}InspectCmd"  identifies A and B, writes C3 evidence
//   "{{PKG}}HostMod.{{PKG}}ModifyCmd"   changes one attribute, writes C3 evidence
//   "{{PKG}}HostMod.{{PKG}}DeleteCmd"   removes one object, writes C3 evidence
// The macro must pass these strings to CATIA.StartCommand.
//
// Two headers, one Addin: both commands are started by macro, neither is
// bound to a toolbar Starter. Adding a header does not add a dictionary
// record, because a command header is not a CAA implementation object.
//===================================================================

#include "{{PKG}}HostAddin.h"
#include "CATIAfrGeneralWksAddin.h"
#include "CATCreateWorkshop.h"
#include "CATCommandHeader.h"

MacDeclareHeader({{PKG}}CreateCmdHdr);
MacDeclareHeader({{PKG}}ObserveCmdHdr);
MacDeclareHeader({{PKG}}InspectCmdHdr);
MacDeclareHeader({{PKG}}ModifyCmdHdr);
MacDeclareHeader({{PKG}}DeleteCmdHdr);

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

    new {{PKG}}ObserveCmdHdr(
        "{{PKG}}HostMod.{{PKG}}ObserveCmd",
        "{{PKG}}HostMod",
        "{{PKG}}ObserveCmd",
        (void*)NULL);

    new {{PKG}}InspectCmdHdr(
        "{{PKG}}HostMod.{{PKG}}InspectCmd",
        "{{PKG}}HostMod",
        "{{PKG}}InspectCmd",
        (void*)NULL);

    new {{PKG}}ModifyCmdHdr(
        "{{PKG}}HostMod.{{PKG}}ModifyCmd",
        "{{PKG}}HostMod",
        "{{PKG}}ModifyCmd",
        (void*)NULL);

    new {{PKG}}DeleteCmdHdr(
        "{{PKG}}HostMod.{{PKG}}DeleteCmd",
        "{{PKG}}HostMod",
        "{{PKG}}DeleteCmd",
        (void*)NULL);
}

CATCmdContainer* {{PKG}}HostAddin::CreateToolbars()
{
    // No Starter: both evidence commands are started by macro, not a button.
    NewAccess(CATCmdContainer, pToolbar, {{PKG}}HostTlb);
    AddToolbarView(pToolbar, 1, Right);
    return pToolbar;
}
