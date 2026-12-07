//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}Evidence.h
// Shared read-only tree inspection helpers for the package Host module.
// Nothing here creates, mounts, saves, closes, or deletes anything. Every
// value is read from the specification tree after the macro has done its
// file operations.
//===================================================================

#ifndef {{PKG}}Evidence_H
#define {{PKG}}Evidence_H

#include "CATISpecObject.h"
#include "CATIDescendants.h"
#include "CATError.h"
// CATTry/CATCatch/CATEndTry live in CATErrorMacros.h; CATError.h only
// declares the error types. Including it here keeps this header independent
// of whatever another header happens to pull in first.
#include "CATErrorMacros.h"
#include "CATUnicodeString.h"
#include "CATLISTV_CATISpecObject.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

namespace {{PKG}}Evidence
{
    // Writes a JSON string literal. Control characters become \u escapes so
    // an unexpected value cannot break the evidence file.
    inline void WriteJsonString(FILE* fp, const char* text)
    {
        fputc('"', fp);
        if (text != NULL)
        {
            for (const char* p = text; *p != '\0'; ++p)
            {
                unsigned char c = (unsigned char)*p;
                if (c == '"' || c == '\\')
                {
                    fputc('\\', fp);
                    fputc(c, fp);
                }
                else if (c < 0x20)
                {
                    fprintf(fp, "\\u%04x", (unsigned int)c);
                }
                else
                {
                    fputc(c, fp);
                }
            }
        }
        fputc('"', fp);
    }

    inline void WriteIntField(FILE* fp, const char* name, int value, bool last)
    {
        fprintf(fp, "    \"%s\": %d%s\n", name, value, last ? "" : ",");
    }

    inline void WriteBoolField(FILE* fp, const char* name, bool value, bool last)
    {
        fprintf(fp, "    \"%s\": %s%s\n", name, value ? "true" : "false", last ? "" : ",");
    }

    // Collects the direct children of spParent. Returns false when the
    // CATIDescendants interface is unavailable or the call throws.
    // R28: GetDirectChildren returns void (CATIDescendants.h L97), so success
    // cannot be read from a return value; CATInternalError is the only
    // failure signal and the list is the only success evidence.
    inline bool GetDirectChildren(const CATISpecObject_var& spParent,
                                  CATListValCATISpecObject_var& children)
    {
        if (spParent == NULL_var) return false;

        CATIDescendants* pDescendants = NULL;
        HRESULT rc = spParent->QueryInterface(IID_CATIDescendants, (void**)&pDescendants);
        if (FAILED(rc) || !pDescendants) return false;

        bool ok = true;
        CATClassId classId = "CATISpecObject";
        CATTry
        {
            pDescendants->GetDirectChildren(classId, children);
        }
        CATCatch(CATError, err)
        {
            if (err) ::Flush(err);
            ok = false;
        }
        CATEndTry
        pDescendants->Release();
        pDescendants = NULL;
        return ok;
    }

    // Counts direct children of spParent whose late type equals type.
    inline int CountDirectChildrenByType(const CATISpecObject_var& spParent, const char* type)
    {
        CATListValCATISpecObject_var children;
        if (type == NULL || !GetDirectChildren(spParent, children)) return 0;

        const CATUnicodeString wanted(type);
        int count = 0;
        for (int i = 1; i <= children.Size(); ++i)
        {
            CATISpecObject_var child = children[i];
            if (child != NULL_var && child->GetType() == wanted) ++count;
        }
        return count;
    }

    // Returns true when spChild's father is spExpectedFather (identity test).
    // R28: GetFather() returns an AddRef'd raw pointer. Take ownership, then Release.
    inline bool FatherIs(const CATISpecObject_var& spChild,
                         const CATISpecObject_var& spExpectedFather)
    {
        if (spChild == NULL_var || spExpectedFather == NULL_var) return false;

        CATISpecObject_var spChildRef = spChild;
        CATISpecObject* pFather = spChildRef->GetFather();
        CATISpecObject_var spFather;
        if (pFather)
        {
            spFather = pFather;
            pFather->Release();
            pFather = NULL;
        }
        return (spFather != NULL_var && spFather == spExpectedFather);
    }

    // Returns the late type of spChild's father, or an empty string.
    // Diagnostics only. Uses the same ownership rule as FatherIs: R28
    // GetFather() returns an AddRef'd raw pointer that the caller releases.
    inline CATUnicodeString FatherTypeOf(const CATISpecObject_var& spChild)
    {
        if (spChild == NULL_var) return CATUnicodeString("");

        CATISpecObject_var spChildRef = spChild;
        CATISpecObject* pFather = spChildRef->GetFather();
        if (!pFather) return CATUnicodeString("");

        CATISpecObject_var spFather = pFather;
        pFather->Release();
        pFather = NULL;
        if (spFather == NULL_var) return CATUnicodeString("");
        return spFather->GetType();
    }
/*CADE:SET*/

/*CADE:ELEMENT*/
    // -------------------------------------------------------------------
    // tool_type="element" only.
    //
    // R28 refuses a MechanicalElement StartUp at the Part root, so B hangs
    // under a MechanicalSet container one level down. These helpers define
    // "B is mounted at the Part level" for that shape: B must sit somewhere in
    // the Part subtree and its father chain must reach the Part without ever
    // passing through the in-work PartBody. Nothing here creates, mounts,
    // appends, or removes anything.
    // -------------------------------------------------------------------

    // Returns spChild's real father, or NULL_var.
    // R28: GetFather() returns an AddRef'd raw pointer. Take ownership, then
    // Release, exactly as FatherIs and FatherTypeOf do.
    inline CATISpecObject_var FatherOf(const CATISpecObject_var& spChild)
    {
        if (spChild == NULL_var) return CATISpecObject_var();

        CATISpecObject_var spChildRef = spChild;
        CATISpecObject* pFather = spChildRef->GetFather();
        if (!pFather) return CATISpecObject_var();

        CATISpecObject_var spFather = pFather;
        pFather->Release();
        pFather = NULL;
        return spFather;
    }

    // True when spChild hangs somewhere under spPart without the chain passing
    // through spBody.
    inline bool ReachesPartWithoutBody(const CATISpecObject_var& spChild,
                                       const CATISpecObject_var& spPart,
                                       const CATISpecObject_var& spBody)
    {
        if (spChild == NULL_var || spPart == NULL_var) return false;

        CATISpecObject_var spCurrent = spChild;
        // A father chain is short; the bound only stops a malformed cycle.
        for (int depth = 0; depth < 64; ++depth)
        {
            if (spCurrent == NULL_var) return false;
            if (spBody != NULL_var && spCurrent == spBody) return false;

            CATISpecObject_var spFather = FatherOf(spCurrent);
            if (spFather == NULL_var) return false;
            if (spFather == spPart) return true;
            spCurrent = spFather;
        }
        return false;
    }

    // Collects every descendant of spRoot whose late type equals type, without
    // descending into spExclude. Iterative, so a deep tree cannot overflow the
    // stack. A node already expanded is never queued twice.
    inline void CollectInSubtree(const CATISpecObject_var& spRoot, const char* type,
                                const CATISpecObject_var& spExclude,
                                CATListValCATISpecObject_var& ioFound)
    {
        if (spRoot == NULL_var || type == NULL) return;

        const CATUnicodeString wanted(type);
        CATListValCATISpecObject_var pending;
        CATListValCATISpecObject_var visited;
        pending.Append(spRoot);

        while (pending.Size() > 0)
        {
            const int last = pending.Size();
            CATISpecObject_var spNode = pending[last];
            pending.RemovePosition(last);
            if (spNode == NULL_var) continue;

            // Never descend into the excluded subtree.
            if (spExclude != NULL_var && spNode == spExclude) continue;

            bool seen = false;
            for (int i = 1; i <= visited.Size(); ++i)
            {
                if (visited[i] == spNode) { seen = true; break; }
            }
            if (seen) continue;
            visited.Append(spNode);

            CATListValCATISpecObject_var children;
            if (!GetDirectChildren(spNode, children)) continue;

            for (int i = 1; i <= children.Size(); ++i)
            {
                CATISpecObject_var child = children[i];
                if (child == NULL_var) continue;
                if (spExclude != NULL_var && child == spExclude) continue;
                if (child->GetType() == wanted) ioFound.Append(child);
                pending.Append(child);
            }
        }
    }

    // First descendant of spRoot of the given late type, outside spExclude.
    inline CATISpecObject_var FindInPartSubtree(const CATISpecObject_var& spRoot,
                                                const char* type,
                                                const CATISpecObject_var& spExclude)
    {
        CATListValCATISpecObject_var found;
        CollectInSubtree(spRoot, type, spExclude, found);
        if (found.Size() < 1) return CATISpecObject_var();
        return found[1];
    }

    // How many descendants of spRoot have that late type, outside spExclude.
    inline int CountInPartSubtree(const CATISpecObject_var& spRoot, const char* type,
                                  const CATISpecObject_var& spExclude)
    {
        CATListValCATISpecObject_var found;
        CollectInSubtree(spRoot, type, spExclude, found);
        return found.Size();
    }

/*CADE:END*/
    // Resolves <CADE_EVIDENCE_DIR>/<fileName>, or <fileName> in the CWD when
    // the directory variable is unset or empty.
    inline void BuildEvidencePath(char* path, size_t size, const char* fileName)
    {
        if (path == NULL || size == 0) return;
        path[0] = '\0';
        if (fileName == NULL) return;

        const char* dir = getenv("CADE_EVIDENCE_DIR");
        if (dir != NULL && dir[0] != '\0')
        {
            strncpy(path, dir, size - 1);
            path[size - 1] = '\0';
            const size_t len = strlen(path);
            if (len > 0 && len < size - 2 && path[len - 1] != '\\' && path[len - 1] != '/')
            {
                path[len] = '\\';
                path[len + 1] = '\0';
            }
            strncat(path, fileName, size - strlen(path) - 1);
        }
        else
        {
            strncpy(path, fileName, size - 1);
            path[size - 1] = '\0';
        }
    }
}

// Defined once in {{PKG}}Evidence.cpp. Do not make these inline: a header
// inline would give each translation unit its own static, so two commands in
// one process would report different identities.

// OS process id. This is the identity used to decide whether an observation
// came from the process that created the document or from a new one.
unsigned long {{PKG}}ProcessId();

// Human-readable tag combining the process id and the start time.
// Convenience for logs only; it is not a decision input.
const char* {{PKG}}SessionId();

#endif
