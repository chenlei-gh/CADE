//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}HostAddin.h
// Package Host Addin. Registers one command header.
// The Host orchestrates creation through public CAA APIs only.
// It does not call, include, or link the A or B implementation modules.
//===================================================================

#ifndef {{PKG}}HostAddin_H
#define {{PKG}}HostAddin_H

#include "CATBaseUnknown.h"
#include "CATCmdContainer.h"

class {{PKG}}HostAddin : public CATBaseUnknown
{
    CATDeclareClass;

public:
    {{PKG}}HostAddin();
    virtual ~{{PKG}}HostAddin();

    void CreateCommands();
    CATCmdContainer* CreateToolbars();

private:
    {{PKG}}HostAddin({{PKG}}HostAddin &);
    {{PKG}}HostAddin& operator=({{PKG}}HostAddin &);
};

#endif
