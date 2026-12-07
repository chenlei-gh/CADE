//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}CreateCmd.cpp
// Target: CATIA V5 R28
//
// Mode A: CATOsmSUHandler::Instanciate + CATIPrtProceduralView::InsertInProceduralView
// Mode B: CATOsmSUHandler::Instanciate + CATIDescendants::Append
//
// The Host links neither the A nor the B implementation library. Their
// interface implementations are located at run time through the merged
// dictionary. Whether two StartUps instantiate back to back in one process
// is NOT_EVALUATED until the generated package runs on R28.
//
// This command does not call CATIPrtPart::Update. C1 records whether both
// objects exist on the tree together; driving A's Build is A's own concern
// and is not part of the C1 check.
//===================================================================

/*CADE:SET*/
#include "{{PKG}}CreateCmd.h"
/*CADE:ELEMENT*/
#include "{{PKG}}CreateCmd.h"
// Subtree helpers shared with the other four commands.
#include "{{PKG}}Evidence.h"
/*CADE:END*/

// Modeler & Spec Frameworks
#include "CATCreateExternalObject.h"
#include "CATOsmSUHandler.h"
#include "CATISpecObject.h"
#include "CATIDescendants.h"
#include "CATIContainer.h"
#include "CATIPrtContainer.h"
#include "CATIPrtPart.h"
#include "CATIPrtProceduralView.h"
#include "CATIBasicTool.h"
#include "LifeCycleObject.h"
#include "CATLISTV_CATISpecObject.h"

// UI & Document Frameworks
#include "CATFrmEditor.h"
#include "CATDocument.h"
#include "CATInit.h"
#include "CATUnicodeString.h"
#include "CATError.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

CATCreateClass({{PKG}}CreateCmd);
CATImplementClass({{PKG}}CreateCmd, Implementation, CATStateCommand, CATNull);

// StartUp identity. Mirrors the A and B modules' own catalogs.
static const char* const kA_StartUp  = "{{A_STARTUP}}";
static const char* const kA_ClientId = "{{A_CLIENT_ID}}";
static const char* const kB_StartUp  = "{{B_STARTUP}}";
static const char* const kB_ClientId = "{{B_CLIENT_ID}}";

// Environment variable naming the directory that receives C1_coexist.json.
// Falls back to the current working directory.
static const char* const kEvidenceDirEnv = "CADE_EVIDENCE_DIR";
static const char* const kEvidenceFile   = "C1_coexist.json";

namespace
{
    // Writes a JSON string literal. Control characters become \u escapes so
    // an unexpected value cannot break the evidence file.
    void WriteJsonString(FILE* fp, const char* text)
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

    // Collects the direct children of spParent. Returns false when the
    // CATIDescendants interface is unavailable or the call throws.
    // R28: GetDirectChildren returns void (CATIDescendants.h L97), so success
    // cannot be read from a return value; CATInternalError is the only
    // failure signal and the list is the only success evidence.
    bool GetDirectChildren(const CATISpecObject_var& spParent, CATListValCATISpecObject_var& children)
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
    int CountDirectChildrenByType(const CATISpecObject_var& spParent, const char* type)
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
    bool FatherIs(const CATISpecObject_var& spChild, const CATISpecObject_var& spExpectedFather)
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

    struct C1Observation
    {
        bool evaluated;
        int  feature_in_body;
        bool feature_in_named_partbody;
        int  tool_under_part;
        bool tool_under_part_root;
        bool tool_inside_partbody;
        bool feature_at_part_root;

        bool MatchesExpectation() const
        {
            return feature_in_body == 1
                && feature_in_named_partbody
                && tool_under_part == 1
                && tool_under_part_root
                && !tool_inside_partbody
                && !feature_at_part_root;
        }
    };

    void WriteIntField(FILE* fp, const char* name, int value, bool last)
    {
        fprintf(fp, "    \"%s\": %d%s\n", name, value, last ? "" : ",");
    }

    void WriteBoolField(FILE* fp, const char* name, bool value, bool last)
    {
        fprintf(fp, "    \"%s\": %s%s\n", name, value ? "true" : "false", last ? "" : ",");
    }

    // Writes the C1 file. There is no summary field. status is PASS or FAIL
    // only when the Part was read; otherwise it is NOT_EVALUATED.
    void WriteEvidence(const C1Observation& observed)
    {
        const char* dir = getenv(kEvidenceDirEnv);
        char path[1024];
        if (dir != NULL && dir[0] != '\0')
        {
            strncpy(path, dir, sizeof(path) - 1);
            path[sizeof(path) - 1] = '\0';
            const size_t len = strlen(path);
            if (len > 0 && len < sizeof(path) - 2 && path[len - 1] != '\\' && path[len - 1] != '/')
            {
                path[len] = '\\';
                path[len + 1] = '\0';
            }
            strncat(path, kEvidenceFile, sizeof(path) - strlen(path) - 1);
        }
        else
        {
            strncpy(path, kEvidenceFile, sizeof(path) - 1);
            path[sizeof(path) - 1] = '\0';
        }

        FILE* fp = fopen(path, "w");
        if (!fp) return;

        // One session id per process. Time makes separate runs distinguishable.
        static char sessionId[64] = "";
        if (sessionId[0] == '\0')
        {
            sprintf(sessionId, "session-%ld", (long)time(NULL));
        }

        const char* status = "NOT_EVALUATED";
        if (observed.evaluated)
        {
            status = observed.MatchesExpectation() ? "PASS" : "FAIL";
        }

        fprintf(fp, "{\n");
        fprintf(fp, "  \"schema_version\": \"2.0\",\n");
        fprintf(fp, "  \"schema_kind\": \"ab_coexistence_check\",\n");
        fprintf(fp, "  \"check_id\": \"C1_coexist\",\n");
        fprintf(fp, "  \"status\": \"%s\",\n", status);
        fprintf(fp, "  \"required_for_framework_e5\": true,\n");
        fprintf(fp, "  \"session_id\": ");
        WriteJsonString(fp, sessionId);
        fprintf(fp, ",\n  \"process_id\": null,\n");
        fprintf(fp, "  \"document_copy\": null,\n");
        fprintf(fp, "  \"expected\": {\n");
        WriteIntField(fp, "document_count", 1, false);
        WriteIntField(fp, "partbody_feature_count", 1, false);
        WriteIntField(fp, "part_root_tool_count", 1, false);
        WriteBoolField(fp, "feature_in_named_partbody", true, false);
        WriteBoolField(fp, "tool_under_part_root", true, false);
        WriteBoolField(fp, "tool_inside_partbody", false, false);
        WriteBoolField(fp, "feature_at_part_root", false, true);
        fprintf(fp, "  },\n");
        fprintf(fp, "  \"observed\": {\n");
        WriteIntField(fp, "document_count", observed.evaluated ? 1 : 0, false);
        WriteIntField(fp, "partbody_feature_count", observed.feature_in_body, false);
        WriteIntField(fp, "part_root_tool_count", observed.tool_under_part, false);
        WriteBoolField(fp, "feature_in_named_partbody", observed.feature_in_named_partbody, false);
        WriteBoolField(fp, "tool_under_part_root", observed.tool_under_part_root, false);
        WriteBoolField(fp, "tool_inside_partbody", observed.tool_inside_partbody, false);
        WriteBoolField(fp, "feature_at_part_root", observed.feature_at_part_root, true);
        fprintf(fp, "  },\n");
        fprintf(fp, "  \"evidence_files\": []\n");
        fprintf(fp, "}\n");
        fclose(fp);
    }
}

{{PKG}}CreateCmd::{{PKG}}CreateCmd()
  : CATStateCommand("{{PKG}}CreateCmd")
{
}

{{PKG}}CreateCmd::~{{PKG}}CreateCmd()
{
}

void {{PKG}}CreateCmd::BuildGraph()
{
    // BuildGraph is not a synchronous batch step. This command does its work
    // here, records evidence, and asks to be destroyed. Save, close, and
    // process exit are left to the macro and happen after destruction.
    CATIContainer* piPrtContainer = NULL;
    CATISpecObject_var spPart;
    const HRESULT hrPart = AcquirePart(piPrtContainer, spPart);

    if (SUCCEEDED(hrPart) && piPrtContainer != NULL)
    {
        CATISpecObject_var spFeature = InstantiateA(piPrtContainer);
        if (spFeature != NULL_var)
        {
            MountA(spFeature, spPart);
        }

        CATISpecObject_var spTool = InstantiateB(piPrtContainer);
        if (spTool != NULL_var)
        {
/*CADE:SET*/
            MountB(spTool, spPart);
/*CADE:ELEMENT*/
            // R28 refuses a MechanicalElement StartUp at the Part root, so B
            // hangs under a MechanicalSet container the Host creates first.
            CATISpecObject_var spBContainer = InstantiateBContainer(piPrtContainer);
            MountB(spTool, spPart, spBContainer);
/*CADE:END*/
        }

        piPrtContainer->Release();
        piPrtContainer = NULL;
    }

    WriteC1Evidence(spPart);

    GetInitialState("{{PKG}}CreateCmdIdle");
    RequestDelayedDestruction();
}

HRESULT {{PKG}}CreateCmd::AcquirePart(CATIContainer*& piPrtContainer, CATISpecObject_var& spPart)
{
    piPrtContainer = NULL;
    spPart = NULL_var;

    CATFrmEditor* pEditor = CATFrmEditor::GetCurrentEditor();
    if (!pEditor) return E_FAIL;

    CATDocument* pDoc = pEditor->GetDocument();
    if (!pDoc) return E_FAIL;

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

CATISpecObject_var {{PKG}}CreateCmd::InstantiateA(CATIContainer* piPrtContainer)
{
    CATISpecObject_var spFeature;
    if (!piPrtContainer) return spFeature;

    // Same three-argument form as the A module's own creation command.
    // The catalog file name is a string literal: the catalog compiler reads
    // the client id back from this call site.
    CATUnicodeString startupType(kA_StartUp);
    CATUnicodeString clientId(kA_ClientId);
    CATUnicodeString catalogName("{{A_CATALOG}}.CATfct");

    // R28: Instanciate throws CATError when the catalog is missing.
    HRESULT rc = E_FAIL;
    CATTry
    {
        CATOsmSUHandler suHandler(startupType, clientId, catalogName);
        rc = suHandler.Instanciate(spFeature, piPrtContainer, NULL);
    }
    CATCatch(CATError, err)
    {
        if (err) ::Flush(err);
        rc = E_FAIL;
    }
    CATEndTry
    if (FAILED(rc) || spFeature == NULL_var) return CATISpecObject_var();
    return spFeature;
}

CATISpecObject_var {{PKG}}CreateCmd::InstantiateB(CATIContainer* piPrtContainer)
{
    CATISpecObject_var spTool;
    if (!piPrtContainer) return spTool;

    // Same two-argument form as the B module's own creation command.
    CATUnicodeString startupType(kB_StartUp);
    CATUnicodeString clientId(kB_ClientId);
    CATUnicodeString catalogName("{{B_CATALOG}}.CATfct");

    // B's own command does not guard Instanciate. The Host does, because one
    // failed instantiation must not prevent the other object's evidence.
    HRESULT rc = E_FAIL;
    CATTry
    {
        CATOsmSUHandler suHandler(startupType, clientId, catalogName);
        rc = suHandler.Instanciate(spTool, piPrtContainer);
    }
    CATCatch(CATError, err)
    {
        if (err) ::Flush(err);
        rc = E_FAIL;
    }
    CATEndTry
    if (FAILED(rc) || spTool == NULL_var) return CATISpecObject_var();
    return spTool;
}

HRESULT {{PKG}}CreateCmd::MountA(const CATISpecObject_var& spFeature, const CATISpecObject_var& spPart)
{
    if (spFeature == NULL_var || spPart == NULL_var) return E_INVALIDARG;

    // The destination is the in-work object (the active PartBody).
    CATIPrtPart* pPrtPart = NULL;
    HRESULT rc = spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart);
    if (FAILED(rc) || !pPrtPart) return E_FAIL;

    CATIBasicTool_var spCurrentTool = pPrtPart->GetCurrentTool();
    pPrtPart->Release();
    pPrtPart = NULL;

    CATISpecObject_var spCurrentBody = spCurrentTool;
    if (spCurrentBody == NULL_var) return E_FAIL;

    CATIPrtProceduralView* pPrtProcView = NULL;
    rc = spFeature->QueryInterface(IID_CATIPrtProceduralView, (void**)&pPrtProcView);
    if (FAILED(rc) || !pPrtProcView) return E_NOINTERFACE;

    // R28: an invalid destination throws CATInternalError.
    HRESULT hrMount = S_OK;
    CATTry
    {
        pPrtProcView->InsertInProceduralView(spCurrentBody);
    }
    CATCatch(CATError, err)
    {
        if (err) ::Flush(err);
        hrMount = E_FAIL;
    }
    CATEndTry
    pPrtProcView->Release();
    pPrtProcView = NULL;
    return hrMount;
}

/*CADE:SET*/
HRESULT {{PKG}}CreateCmd::MountB(const CATISpecObject_var& spTool, const CATISpecObject_var& spPart)
{
    if (spTool == NULL_var || spPart == NULL_var) return E_INVALIDARG;

    CATIDescendants* pPartDescendants = NULL;
    HRESULT rc = spPart->QueryInterface(IID_CATIDescendants, (void**)&pPartDescendants);
    if (FAILED(rc) || !pPartDescendants) return E_NOINTERFACE;

    // Same rollback as the B module: an object that could not be appended
    // is removed so the Part does not keep an unmounted instance.
    HRESULT hrMount = S_OK;
    CATTry
    {
        pPartDescendants->Append(spTool);
    }
    CATCatch(CATError, err)
    {
        if (err) ::Flush(err);
        hrMount = E_FAIL;
    }
    CATEndTry
    pPartDescendants->Release();
    pPartDescendants = NULL;

    if (FAILED(hrMount))
    {
        LifeCycleObject_var spLifeCycle = spTool;
        if (spLifeCycle != NULL_var) spLifeCycle->remove();
    }
    return hrMount;
}
/*CADE:ELEMENT*/
CATISpecObject_var {{PKG}}CreateCmd::InstantiateBContainer(CATIContainer* piPrtContainer)
{
    CATISpecObject_var spContainer;
    if (!piPrtContainer) return spContainer;

    // Same catalog and same client id as B. The container is declared in that
    // catalog after the element feature line.
    CATUnicodeString containerType("{{B_CONTAINER_STARTUP}}");
    CATUnicodeString clientId("{{B_CLIENT_ID}}");
    CATUnicodeString catalogName("{{B_CATALOG}}.CATfct");

    HRESULT rc = E_FAIL;
    CATTry
    {
        CATOsmSUHandler containerHandler(containerType, clientId, catalogName);
        rc = containerHandler.Instanciate(spContainer, piPrtContainer);
    }
    CATCatch(CATError, err)
    {
        if (err) ::Flush(err);
        rc = E_FAIL;
    }
    CATEndTry
    if (FAILED(rc) || spContainer == NULL_var) return CATISpecObject_var();
    return spContainer;
}

HRESULT {{PKG}}CreateCmd::MountB(const CATISpecObject_var& spTool,
                                const CATISpecObject_var& spPart,
                                const CATISpecObject_var& spContainer)
{
    if (spTool == NULL_var || spPart == NULL_var || spContainer == NULL_var)
    {
        return E_INVALIDARG;
    }

    HRESULT hrMount = S_OK;

    // Step 1: the container hangs off the Part root. A MechanicalSet does
    // mount there in R28.
    CATIDescendants* pPartDescendants = NULL;
    HRESULT rc = spPart->QueryInterface(IID_CATIDescendants, (void**)&pPartDescendants);
    if (FAILED(rc) || !pPartDescendants) return E_NOINTERFACE;

    CATTry
    {
        pPartDescendants->Append(spContainer);
    }
    CATCatch(CATError, err)
    {
        if (err) ::Flush(err);
        hrMount = E_FAIL;
    }
    CATEndTry
    pPartDescendants->Release();
    pPartDescendants = NULL;

    // Step 2: B hangs under the container, one level below the Part.
    if (SUCCEEDED(hrMount))
    {
        CATIDescendants* pContainerDescendants = NULL;
        rc = spContainer->QueryInterface(IID_CATIDescendants, (void**)&pContainerDescendants);
        if (FAILED(rc) || !pContainerDescendants)
        {
            hrMount = E_NOINTERFACE;
        }
        else
        {
            CATTry
            {
                pContainerDescendants->Append(spTool);
            }
            CATCatch(CATError, err)
            {
                if (err) ::Flush(err);
                hrMount = E_FAIL;
            }
            CATEndTry
            pContainerDescendants->Release();
            pContainerDescendants = NULL;
        }
    }

    if (FAILED(hrMount))
    {
        // Roll back both so the Part never keeps a half-mounted pair.
        LifeCycleObject_var spToolLife = spTool;
        if (spToolLife != NULL_var) spToolLife->remove();
        LifeCycleObject_var spContainerLife = spContainer;
        if (spContainerLife != NULL_var) spContainerLife->remove();
    }
    return hrMount;
}
/*CADE:END*/

void {{PKG}}CreateCmd::WriteC1Evidence(const CATISpecObject_var& spPart)
{
    C1Observation observed;
    observed.evaluated = (spPart != NULL_var);

    if (!observed.evaluated)
    {
        observed.feature_in_body = 0;
        observed.feature_in_named_partbody = false;
        observed.tool_under_part = 0;
        observed.tool_under_part_root = false;
        observed.tool_inside_partbody = false;
        observed.feature_at_part_root = false;
        WriteEvidence(observed);
        return;
    }

    // Every observed value below is counted from the tree after creation.
    // Nothing is copied from the mount results.
    CATISpecObject_var spBody;
    CATIPrtPart* pPrtPart = NULL;
    if (SUCCEEDED(spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart)) && pPrtPart)
    {
        spBody = pPrtPart->GetCurrentTool();
        pPrtPart->Release();
        pPrtPart = NULL;
    }

    observed.feature_in_body = (spBody != NULL_var)
        ? CountDirectChildrenByType(spBody, kA_StartUp) : 0;

    // The named PartBody is the in-work body; A's father must be that object.
    CATListValCATISpecObject_var bodyChildren;
    observed.feature_in_named_partbody = false;
    if (spBody != NULL_var && GetDirectChildren(spBody, bodyChildren))
    {
        const CATUnicodeString aType(kA_StartUp);
        for (int i = 1; i <= bodyChildren.Size(); ++i)
        {
            CATISpecObject_var child = bodyChildren[i];
            if (child != NULL_var && child->GetType() == aType && FatherIs(child, spBody))
            {
                observed.feature_in_named_partbody = true;
            }
        }
    }

/*CADE:SET*/
    observed.tool_under_part = CountDirectChildrenByType(spPart, kB_StartUp);

    // B's father must be the Part object itself, and it must be a direct
    // child of the Part.
    observed.tool_under_part_root = false;
    if (observed.tool_under_part > 0)
    {
        CATListValCATISpecObject_var partChildren;
        if (GetDirectChildren(spPart, partChildren))
        {
            const CATUnicodeString bType(kB_StartUp);
            for (int i = 1; i <= partChildren.Size(); ++i)
            {
                CATISpecObject_var child = partChildren[i];
                if (child != NULL_var && child->GetType() == bType && FatherIs(child, spPart))
                {
                    observed.tool_under_part_root = true;
                }
            }
        }
    }
/*CADE:ELEMENT*/
    observed.tool_under_part =
        {{PKG}}Evidence::CountInPartSubtree(spPart, kB_StartUp, spBody);

    // B sits one level down, inside its own MechanicalSet container, because
    // R28 refuses a MechanicalElement StartUp at the Part root. The father
    // chain must still reach the Part without crossing the in-work body.
    observed.tool_under_part_root = false;
    if (observed.tool_under_part > 0)
    {
        CATISpecObject_var spB =
            {{PKG}}Evidence::FindInPartSubtree(spPart, kB_StartUp, spBody);
        if (spB != NULL_var
            && {{PKG}}Evidence::ReachesPartWithoutBody(spB, spPart, spBody))
        {
            observed.tool_under_part_root = true;
        }
    }
/*CADE:END*/

    // Leakage checks: neither object may appear at the other's location.
    observed.tool_inside_partbody = (spBody != NULL_var)
        ? (CountDirectChildrenByType(spBody, kB_StartUp) > 0) : false;
    observed.feature_at_part_root = (CountDirectChildrenByType(spPart, kA_StartUp) > 0);

    WriteEvidence(observed);
}
