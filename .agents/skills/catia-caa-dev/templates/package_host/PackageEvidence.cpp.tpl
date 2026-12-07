//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}Evidence.cpp
// Single definition point for the process identity used by the package
// evidence files. Kept in one translation unit so every command in the Host
// module reports the same value.
//===================================================================

#include "{{PKG}}Evidence.h"

#ifdef _WIN32
#include <windows.h>
#else
#include <unistd.h>
#endif

unsigned long {{PKG}}ProcessId()
{
#ifdef _WIN32
    return (unsigned long)GetCurrentProcessId();
#else
    return (unsigned long)getpid();
#endif
}

const char* {{PKG}}SessionId()
{
    static char sessionId[64] = "";
    if (sessionId[0] == '\0')
    {
        sprintf(sessionId, "proc-%lu-%ld",
                {{PKG}}ProcessId(), (long)time(NULL));
    }
    return sessionId;
}
