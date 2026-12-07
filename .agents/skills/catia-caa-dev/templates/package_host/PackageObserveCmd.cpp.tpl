//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}ObserveCmd.cpp
// Target: CATIA V5 R28
//
// Read-only observer. It counts A and B in the current Part and writes
// C2_observe.json. It never creates, mounts, saves, closes, updates, or
// deletes anything.
//
// Why the verdict is not written here: whether the counts describe a
// reopened document (C2_document_restore) or a restarted process
// (C2_process_restart) depends on what the macro did before this command
// ran. This command cannot know that, so it records only what the tree
// contains. status is OBSERVED when the Part was read and NOT_EVALUATED
// otherwise; PASS and FAIL are produced by the evidence evaluator, which
// sees the macro trace as well.
//===================================================================

#include "{{PKG}}ObserveCmd.h"
#include "{{PKG}}Evidence.h"

// Modeler & Spec Frameworks
#include "CATCreateExternalObject.h"
#include "CATISpecObject.h"
#include "CATIDescendants.h"
#include "CATIContainer.h"
#include "CATIPrtContainer.h"
#include "CATIPrtPart.h"
#include "CATIBasicTool.h"
#include "CATLISTV_CATISpecObject.h"

// UI & Document Frameworks
#include "CATFrmEditor.h"
#include "CATDocument.h"
#include "CATInit.h"
#include "CATError.h"

CATCreateClass({{PKG}}ObserveCmd);
CATImplementClass({{PKG}}ObserveCmd, Implementation, CATStateCommand, CATNull);

// StartUp identity. Mirrors the A and B modules' own catalogs.
static const char* const kA_StartUp = "{{A_STARTUP}}";
static const char* const kB_StartUp = "{{B_STARTUP}}";

static const char* const kEvidenceFile = "C2_observe.json";

namespace
{
    struct Observation
    {
        bool evaluated;
        int  feature_in_body;
        bool feature_in_named_partbody;
        int  tool_under_part;
        bool tool_under_part_root;
        bool tool_inside_partbody;
        bool feature_at_part_root;

        // Diagnostic only. Never used to decide a verdict; it makes a FAIL
        // readable when the in-work body after reopen is not what C1 saw.
        CATUnicodeString bodyType;
        CATUnicodeString featureFatherType;

        Observation()
          : evaluated(false), feature_in_body(0), feature_in_named_partbody(false),
            tool_under_part(0), tool_under_part_root(false),
            tool_inside_partbody(false), feature_at_part_root(false)
        {
        }
    };

    void WriteDiagnosticString(FILE* fp, const char* name,
                               const CATUnicodeString& value, bool last)
    {
        fprintf(fp, "    \"%s\": ", name);
        CATUnicodeString copy(value);
        {{PKG}}Evidence::WriteJsonString(fp, copy.ConvertToChar());
        fprintf(fp, "%s\n", last ? "" : ",");
    }

    // Distinct from the member function below on purpose: unqualified lookup
    // inside a member body finds the class member first and would try to
    // match this three-argument call against the two-argument member.
    void WriteObservedFile(const Observation& o,
                           const CATUnicodeString& iStorageName)
    {
        char path[1024];
        {{PKG}}Evidence::BuildEvidencePath(path, sizeof(path), kEvidenceFile);

        FILE* fp = fopen(path, "w");
        if (!fp) return;

        fprintf(fp, "{\n");
        fprintf(fp, "  \"schema_version\": \"2.0\",\n");
        fprintf(fp, "  \"schema_kind\": \"ab_coexistence_observe\",\n");
        fprintf(fp, "  \"check_id\": \"C2_observe\",\n");
        fprintf(fp, "  \"status\": \"%s\",\n", o.evaluated ? "OBSERVED" : "NOT_EVALUATED");
        fprintf(fp, "  \"session_id\": ");
        {{PKG}}Evidence::WriteJsonString(fp, {{PKG}}SessionId());
        fprintf(fp, ",\n  \"process_id\": %lu,\n", {{PKG}}ProcessId());
        fprintf(fp, "  \"document_path\": ");
        {
            CATUnicodeString storage(iStorageName);
            {{PKG}}Evidence::WriteJsonString(fp, storage.ConvertToChar());
        }
        fprintf(fp, ",\n");
        fprintf(fp, "  \"observed\": {\n");
        {{PKG}}Evidence::WriteIntField(fp, "partbody_feature_count", o.feature_in_body, false);
        {{PKG}}Evidence::WriteIntField(fp, "part_root_tool_count", o.tool_under_part, false);
        {{PKG}}Evidence::WriteBoolField(fp, "feature_in_named_partbody", o.feature_in_named_partbody, false);
        {{PKG}}Evidence::WriteBoolField(fp, "tool_under_part_root", o.tool_under_part_root, false);
        {{PKG}}Evidence::WriteBoolField(fp, "tool_inside_partbody", o.tool_inside_partbody, false);
        {{PKG}}Evidence::WriteBoolField(fp, "feature_at_part_root", o.feature_at_part_root, true);
        fprintf(fp, "  },\n");
        fprintf(fp, "  \"diagnostics\": {\n");
        WriteDiagnosticString(fp, "body_type", o.bodyType, false);
        WriteDiagnosticString(fp, "feature_father_type", o.featureFatherType, true);
        fprintf(fp, "  }\n");
        fprintf(fp, "}\n");
        fclose(fp);
    }
}

{{PKG}}ObserveCmd::{{PKG}}ObserveCmd()
  : CATStateCommand("{{PKG}}ObserveCmd")
{
}

{{PKG}}ObserveCmd::~{{PKG}}ObserveCmd()
{
}

void {{PKG}}ObserveCmd::BuildGraph()
{
    CATIContainer* piPrtContainer = NULL;
    CATISpecObject_var spPart;
    CATUnicodeString storageName;

    const HRESULT hrPart = AcquirePart(piPrtContainer, spPart, storageName);
    if (piPrtContainer != NULL)
    {
        piPrtContainer->Release();
        piPrtContainer = NULL;
    }

    if (SUCCEEDED(hrPart) && spPart != NULL_var)
    {
        WriteObservation(spPart, storageName);
    }
    else
    {
        Observation none;
        WriteObservedFile(none, storageName);
    }

    GetInitialState("{{PKG}}ObserveCmdIdle");
    RequestDelayedDestruction();
}

HRESULT {{PKG}}ObserveCmd::AcquirePart(CATIContainer*& piPrtContainer,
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

    // Read-only: StorageName() is a plain accessor on CATDocument.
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

void {{PKG}}ObserveCmd::WriteObservation(const CATISpecObject_var& spPart,
                                        const CATUnicodeString& iStorageName)
{
    Observation observed;
    observed.evaluated = (spPart != NULL_var);

    if (!observed.evaluated)
    {
        WriteObservedFile(observed, iStorageName);
        return;
    }

    // Counted from the tree only. Nothing is taken from a creation result,
    // because this command never creates anything.
    CATISpecObject_var spBody;
    CATIPrtPart* pPrtPart = NULL;
    if (SUCCEEDED(spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart)) && pPrtPart)
    {
        CATIBasicTool_var spCurrentTool = pPrtPart->GetCurrentTool();
        spBody = spCurrentTool;
        pPrtPart->Release();
        pPrtPart = NULL;
    }
    if (spBody != NULL_var)
    {
        observed.bodyType = spBody->GetType();
    }

    observed.feature_in_body = (spBody != NULL_var)
        ? {{PKG}}Evidence::CountDirectChildrenByType(spBody, kA_StartUp) : 0;

    // The named PartBody is the in-work body; A's father must be that object.
    CATListValCATISpecObject_var bodyChildren;
    if (spBody != NULL_var && {{PKG}}Evidence::GetDirectChildren(spBody, bodyChildren))
    {
        const CATUnicodeString aType(kA_StartUp);
        for (int i = 1; i <= bodyChildren.Size(); ++i)
        {
            CATISpecObject_var child = bodyChildren[i];
            if (child != NULL_var && child->GetType() == aType
                && {{PKG}}Evidence::FatherIs(child, spBody))
            {
                observed.feature_in_named_partbody = true;
                observed.featureFatherType = {{PKG}}Evidence::FatherTypeOf(child);
            }
        }
    }

/*CADE:SET*/
    observed.tool_under_part = {{PKG}}Evidence::CountDirectChildrenByType(spPart, kB_StartUp);

    if (observed.tool_under_part > 0)
    {
        CATListValCATISpecObject_var partChildren;
        if ({{PKG}}Evidence::GetDirectChildren(spPart, partChildren))
        {
            const CATUnicodeString bType(kB_StartUp);
            for (int i = 1; i <= partChildren.Size(); ++i)
            {
                CATISpecObject_var child = partChildren[i];
                if (child != NULL_var && child->GetType() == bType
                    && {{PKG}}Evidence::FatherIs(child, spPart))
                {
                    observed.tool_under_part_root = true;
                }
            }
        }
    }
/*CADE:ELEMENT*/
    observed.tool_under_part =
        {{PKG}}Evidence::CountInPartSubtree(spPart, kB_StartUp, spBody);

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
        ? ({{PKG}}Evidence::CountDirectChildrenByType(spBody, kB_StartUp) > 0) : false;
    observed.feature_at_part_root =
        ({{PKG}}Evidence::CountDirectChildrenByType(spPart, kA_StartUp) > 0);

    WriteObservedFile(observed, iStorageName);
}
