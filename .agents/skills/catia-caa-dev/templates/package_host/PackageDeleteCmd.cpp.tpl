//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}DeleteCmd.cpp
// Target: CATIA V5 R28
//
// Removes exactly one object and re-counts the tree. The target is chosen
// by CADE_C3_DELETE_TARGET ("A" or "B"). The driver runs each value against
// its own copy of the saved CATPart, so the two deletions never share a
// document.
//
// Removal goes through CATIDescendants::RemoveChild on the object's father
// (CATIDescendants.h: "Removes a given component from this feature"). The
// evidence is the recount that follows, not the call itself: RemoveChild
// returns void, and a removal that leaves the object in place must still
// fail the check. The command records the counts before and after and never
// decides the verdict.
//===================================================================

#include "{{PKG}}DeleteCmd.h"
#include "{{PKG}}Evidence.h"

#include "CATCreateExternalObject.h"
#include "CATISpecObject.h"
#include "CATIDescendants.h"
#include "CATIContainer.h"
#include "CATIPrtContainer.h"
#include "CATIPrtPart.h"
#include "CATIBasicTool.h"
#include "CATLISTV_CATISpecObject.h"

#include "CATFrmEditor.h"
#include "CATDocument.h"
#include "CATInit.h"
#include "CATError.h"
#include "CATErrorMacros.h"

#include <stdlib.h>

CATCreateClass({{PKG}}DeleteCmd);
CATImplementClass({{PKG}}DeleteCmd, Implementation, CATStateCommand, CATNull);

static const char* const kA_StartUp = "{{A_STARTUP}}";
static const char* const kB_StartUp = "{{B_STARTUP}}";

static const char* const kEvidenceFile = "C3_delete.json";
static const char* const kTargetEnv = "CADE_C3_DELETE_TARGET";

namespace
{
    struct Deletion
    {
        bool evaluated;
        bool target_found;
        bool remove_called;

        int before_a;
        int before_b;
        int after_a;
        int after_b;

        Deletion()
          : evaluated(false), target_found(false), remove_called(false),
            before_a(0), before_b(0), after_a(0), after_b(0)
        {
        }
    };

    CATISpecObject_var FindDirectChildByType(const CATISpecObject_var& spParent,
                                             const char* type)
    {
        CATISpecObject_var found = NULL_var;
        if (spParent == NULL_var || type == NULL) return found;

        CATListValCATISpecObject_var children;
        if (!{{PKG}}Evidence::GetDirectChildren(spParent, children)) return found;

        const CATUnicodeString wanted(type);
        for (int i = 1; i <= children.Size(); ++i)
        {
            CATISpecObject_var child = children[i];
            if (child != NULL_var && child->GetType() == wanted) return child;
        }
        return found;
    }

    // Removes spChild from spFather. CATIDescendants::RemoveChild returns void,
    // so the only failure signal is a thrown CATError; success is "no throw".
    // Whether the object is actually gone is decided by the recount, not here.
    bool RemoveFromFather(const CATISpecObject_var& spFather,
                          const CATISpecObject_var& spChild)
    {
        if (spFather == NULL_var || spChild == NULL_var) return false;

        CATIDescendants* pDescendants = NULL;
        HRESULT rc = spFather->QueryInterface(IID_CATIDescendants, (void**)&pDescendants);
        if (FAILED(rc) || !pDescendants) return false;

        bool ok = true;
        CATTry
        {
            pDescendants->RemoveChild(spChild);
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

    void WriteDeleteFile(const Deletion& d, const char* target,
                         const CATUnicodeString& iStorageName)
    {
        char path[1024];
        {{PKG}}Evidence::BuildEvidencePath(path, sizeof(path), kEvidenceFile);

        FILE* fp = fopen(path, "w");
        if (!fp) return;

        fprintf(fp, "{\n");
        fprintf(fp, "  \"schema_version\": \"2.0\",\n");
        fprintf(fp, "  \"schema_kind\": \"ab_coexistence_delete\",\n");
        fprintf(fp, "  \"status\": \"%s\",\n", d.evaluated ? "OBSERVED" : "NOT_EVALUATED");
        fprintf(fp, "  \"target\": ");
        {{PKG}}Evidence::WriteJsonString(fp, target);
        fprintf(fp, ",\n  \"session_id\": ");
        {{PKG}}Evidence::WriteJsonString(fp, {{PKG}}SessionId());
        fprintf(fp, ",\n  \"process_id\": %lu,\n", {{PKG}}ProcessId());
        fprintf(fp, "  \"document_path\": ");
        {
            CATUnicodeString storage(iStorageName);
            {{PKG}}Evidence::WriteJsonString(fp, storage.ConvertToChar());
        }
        fprintf(fp, ",\n");

        fprintf(fp, "  \"result\": {\n");
        {{PKG}}Evidence::WriteBoolField(fp, "target_found", d.target_found, false);
        {{PKG}}Evidence::WriteBoolField(fp, "remove_called", d.remove_called, false);
        {{PKG}}Evidence::WriteIntField(fp, "before_a", d.before_a, false);
        {{PKG}}Evidence::WriteIntField(fp, "before_b", d.before_b, false);
        {{PKG}}Evidence::WriteIntField(fp, "after_a", d.after_a, false);
        {{PKG}}Evidence::WriteIntField(fp, "after_b", d.after_b, true);
        fprintf(fp, "  }\n");
        fprintf(fp, "}\n");
        fclose(fp);
    }
}

{{PKG}}DeleteCmd::{{PKG}}DeleteCmd()
  : CATStateCommand("{{PKG}}DeleteCmd")
{
}

{{PKG}}DeleteCmd::~{{PKG}}DeleteCmd()
{
}

void {{PKG}}DeleteCmd::BuildGraph()
{
    const char* target = getenv(kTargetEnv);

    CATIContainer* piPrtContainer = NULL;
    CATISpecObject_var spPart;
    CATUnicodeString storageName;

    const HRESULT hrPart = AcquirePart(piPrtContainer, spPart, storageName);
    if (piPrtContainer != NULL)
    {
        piPrtContainer->Release();
        piPrtContainer = NULL;
    }

    if (SUCCEEDED(hrPart) && spPart != NULL_var && target != NULL)
    {
        WriteDeletion(spPart, storageName, target);
    }
    else
    {
        Deletion none;
        WriteDeleteFile(none, target ? target : "", storageName);
    }

    GetInitialState("{{PKG}}DeleteCmdIdle");
    RequestDelayedDestruction();
}

HRESULT {{PKG}}DeleteCmd::AcquirePart(CATIContainer*& piPrtContainer,
                                     CATISpecObject_var& spPart,
                                     CATUnicodeString& oStorageName)
{
    piPrtContainer = NULL;
    spPart = NULL_var;
    oStorageName = CATUnicodeString("");

    CATFrmEditor* pEditor = CATFrmEditor::GetCurrentEditor();
    if (!pEditor) return E_FAIL;

    CATDocument* pDoc = pEditor->GetDocument();
    if (!pDoc) return E_FAIL;

    oStorageName = pDoc->StorageName();

    CATInit* pInit = NULL;
    HRESULT rc = pDoc->QueryInterface(IID_CATInit, (void**)&pInit);
    if (FAILED(rc) || !pInit) return E_FAIL;

    CATIPrtContainer* pPrtCont = (CATIPrtContainer*)pInit->GetRootContainer("CATIPrtContainer");
    pInit->Release();
    pInit = NULL;
    if (!pPrtCont) return E_FAIL;

    spPart = pPrtCont->GetPart();
    rc = pPrtCont->QueryInterface(IID_CATIContainer, (void**)&piPrtContainer);
    pPrtCont->Release();
    pPrtCont = NULL;
    if (spPart == NULL_var || FAILED(rc) || !piPrtContainer)
    {
        if (piPrtContainer) { piPrtContainer->Release(); piPrtContainer = NULL; }
        return E_FAIL;
    }
    return S_OK;
}

void {{PKG}}DeleteCmd::WriteDeletion(const CATISpecObject_var& spPart,
                                    const CATUnicodeString& iStorageName,
                                    const char* target)
{
    Deletion d;
    d.evaluated = true;

    const bool wantB = (target != NULL && target[0] == 'B');

    // The in-work body, needed both to find A and to count it.
    CATISpecObject_var spBody;
    CATIPrtPart* pPrtPart = NULL;
    if (SUCCEEDED(spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart)) && pPrtPart)
    {
        CATIBasicTool_var spCurrentTool = pPrtPart->GetCurrentTool();
        spBody = spCurrentTool;
        pPrtPart->Release();
        pPrtPart = NULL;
    }

    d.before_a = (spBody != NULL_var)
        ? {{PKG}}Evidence::CountDirectChildrenByType(spBody, kA_StartUp) : 0;
/*CADE:SET*/
    d.before_b = {{PKG}}Evidence::CountDirectChildrenByType(spPart, kB_StartUp);
/*CADE:ELEMENT*/
    d.before_b = {{PKG}}Evidence::CountInPartSubtree(spPart, kB_StartUp, spBody);
/*CADE:END*/

/*CADE:SET*/
    if (wantB)
    {
        CATISpecObject_var spB = FindDirectChildByType(spPart, kB_StartUp);
        if (spB != NULL_var && {{PKG}}Evidence::FatherIs(spB, spPart))
        {
            d.target_found = true;
            d.remove_called = RemoveFromFather(spPart, spB);
        }
    }
/*CADE:ELEMENT*/
    if (wantB)
    {
        CATISpecObject_var spB =
            {{PKG}}Evidence::FindInPartSubtree(spPart, kB_StartUp, spBody);
        if (spB != NULL_var
            && {{PKG}}Evidence::ReachesPartWithoutBody(spB, spPart, spBody))
        {
            d.target_found = true;
            // RemoveChild must run on B's real father, which is the container.
            d.remove_called = RemoveFromFather({{PKG}}Evidence::FatherOf(spB), spB);
        }
    }
/*CADE:END*/
    else
    {
        CATISpecObject_var spA = FindDirectChildByType(spBody, kA_StartUp);
        if (spA != NULL_var && {{PKG}}Evidence::FatherIs(spA, spBody))
        {
            d.target_found = true;
            d.remove_called = RemoveFromFather(spBody, spA);
        }
    }

    // Recount from the tree. This, not remove_called, is the evidence.
    d.after_a = (spBody != NULL_var)
        ? {{PKG}}Evidence::CountDirectChildrenByType(spBody, kA_StartUp) : 0;
/*CADE:SET*/
    d.after_b = {{PKG}}Evidence::CountDirectChildrenByType(spPart, kB_StartUp);
/*CADE:ELEMENT*/
    d.after_b = {{PKG}}Evidence::CountInPartSubtree(spPart, kB_StartUp, spBody);
/*CADE:END*/

    WriteDeleteFile(d, target, iStorageName);
}
