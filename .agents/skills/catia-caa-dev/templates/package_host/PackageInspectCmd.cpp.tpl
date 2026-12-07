//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}InspectCmd.cpp
// Target: CATIA V5 R28
//
// Read-only identification and path inspection. It finds the single A
// feature and the single B tool object, records each one's late type, and
// builds a CATPathElement from the Part down to the object. It writes one
// C3_inspect.json covering four checks.
//
// The path proves a specification path only. CATPathElement::CurrentElement
// does not AddRef its result (CATPathElement.h). It also does not return the
// same interface pointer as CATISpecObject_var's operator CATBaseUnknown*:
// R28 stores another interface of the same implementation, so raw pointer
// equality is false even when the path ends on the identified object.
// FindElement(const CATBaseUnknown*) compares implementations (CATPathElement.h,
// returns 1 when found) and is the identity test used here. CurrentElement is
// still read, so the cursor is the endpoint, and it is never released.
// Nothing in this command is a user-interface selection.
//
// The command never writes a verdict. PASS and FAIL come from the evaluator,
// which also sees the macro trace.
//===================================================================

#include "{{PKG}}InspectCmd.h"
#include "{{PKG}}Evidence.h"

#include "CATCreateExternalObject.h"
#include "CATISpecObject.h"
#include "CATIDescendants.h"
#include "CATIContainer.h"
#include "CATIPrtContainer.h"
#include "CATIPrtPart.h"
#include "CATIBasicTool.h"
#include "CATLISTV_CATISpecObject.h"

#include "CATPathElement.h"

#include "CATFrmEditor.h"
#include "CATDocument.h"
#include "CATInit.h"
#include "CATError.h"

CATCreateClass({{PKG}}InspectCmd);
CATImplementClass({{PKG}}InspectCmd, Implementation, CATStateCommand, CATNull);

static const char* const kA_StartUp = "{{A_STARTUP}}";
static const char* const kB_StartUp = "{{B_STARTUP}}";

static const char* const kEvidenceFile = "C3_inspect.json";

namespace
{
    struct Inspection
    {
        bool evaluated;

        bool found_a;
        bool found_b;
        CATUnicodeString type_a;
        CATUnicodeString type_b;

        // The path reached the same object the identification found.
        bool path_a_reaches;
        bool path_b_reaches;
        int  path_a_depth;
        int  path_b_depth;

        Inspection()
          : evaluated(false), found_a(false), found_b(false),
            path_a_reaches(false), path_b_reaches(false),
            path_a_depth(0), path_b_depth(0)
        {
        }
    };

    void WriteTypeField(FILE* fp, const char* name,
                        const CATUnicodeString& value, bool last)
    {
        fprintf(fp, "    \"%s\": ", name);
        CATUnicodeString copy(value);
        {{PKG}}Evidence::WriteJsonString(fp, copy.ConvertToChar());
        fprintf(fp, "%s\n", last ? "" : ",");
    }

    // First direct child of spParent whose late type equals type, or NULL_var.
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
            if (child != NULL_var && child->GetType() == wanted)
            {
                return child;
            }
        }
        return found;
    }

    // Builds Part -> father -> object and reports whether that object is in
    // the path. FindElement compares implementations, not interface pointers.
    // CurrentElement does not AddRef; it is read so the endpoint is visited
    // and is never released.
    void CheckPath(const CATISpecObject_var& spPart,
                   const CATISpecObject_var& spFather,
                   const CATISpecObject_var& spObject,
                   bool& oReaches, int& oDepth)
    {
        oReaches = false;
        oDepth = 0;
        if (spPart == NULL_var || spObject == NULL_var) return;

        CATPathElement path(spPart);
        if (spFather != NULL_var && !(spFather == spPart))
        {
            path.AddChildElement(spFather, spPart);
        }
        path.AddChildElement(spObject, (spFather != NULL_var) ? (CATBaseUnknown*)spFather
                                                              : (CATBaseUnknown*)spPart);

        CATBaseUnknown* pEnd = path.CurrentElement();
        CATBaseUnknown* pObject = (CATBaseUnknown*)spObject;
        oReaches = (pEnd != NULL
                    && pObject != NULL
                    && path.FindElement(pObject) == 1);
        oDepth = path.GetSize();
    }

    void WriteInspectFile(const Inspection& in,
                          const CATUnicodeString& iStorageName)
    {
        char path[1024];
        {{PKG}}Evidence::BuildEvidencePath(path, sizeof(path), kEvidenceFile);

        FILE* fp = fopen(path, "w");
        if (!fp) return;

        fprintf(fp, "{\n");
        fprintf(fp, "  \"schema_version\": \"2.0\",\n");
        fprintf(fp, "  \"schema_kind\": \"ab_coexistence_inspect\",\n");
        fprintf(fp, "  \"status\": \"%s\",\n", in.evaluated ? "OBSERVED" : "NOT_EVALUATED");
        fprintf(fp, "  \"session_id\": ");
        {{PKG}}Evidence::WriteJsonString(fp, {{PKG}}SessionId());
        fprintf(fp, ",\n  \"process_id\": %lu,\n", {{PKG}}ProcessId());
        fprintf(fp, "  \"document_path\": ");
        {
            CATUnicodeString storage(iStorageName);
            {{PKG}}Evidence::WriteJsonString(fp, storage.ConvertToChar());
        }
        fprintf(fp, ",\n");

        fprintf(fp, "  \"identify\": {\n");
        {{PKG}}Evidence::WriteBoolField(fp, "found_a", in.found_a, false);
        {{PKG}}Evidence::WriteBoolField(fp, "found_b", in.found_b, false);
        WriteTypeField(fp, "type_a", in.type_a, false);
        WriteTypeField(fp, "type_b", in.type_b, true);
        fprintf(fp, "  },\n");

        fprintf(fp, "  \"path\": {\n");
        {{PKG}}Evidence::WriteBoolField(fp, "path_a_reaches_object", in.path_a_reaches, false);
        {{PKG}}Evidence::WriteBoolField(fp, "path_b_reaches_object", in.path_b_reaches, false);
        {{PKG}}Evidence::WriteIntField(fp, "path_a_depth", in.path_a_depth, false);
        {{PKG}}Evidence::WriteIntField(fp, "path_b_depth", in.path_b_depth, true);
        fprintf(fp, "  }\n");
        fprintf(fp, "}\n");
        fclose(fp);
    }
}

{{PKG}}InspectCmd::{{PKG}}InspectCmd()
  : CATStateCommand("{{PKG}}InspectCmd")
{
}

{{PKG}}InspectCmd::~{{PKG}}InspectCmd()
{
}

void {{PKG}}InspectCmd::BuildGraph()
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
        WriteInspection(spPart, storageName);
    }
    else
    {
        Inspection none;
        WriteInspectFile(none, storageName);
    }

    GetInitialState("{{PKG}}InspectCmdIdle");
    RequestDelayedDestruction();
}

HRESULT {{PKG}}InspectCmd::AcquirePart(CATIContainer*& piPrtContainer,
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

void {{PKG}}InspectCmd::WriteInspection(const CATISpecObject_var& spPart,
                                       const CATUnicodeString& iStorageName)
{
    Inspection in;
    in.evaluated = (spPart != NULL_var);
    if (!in.evaluated)
    {
        WriteInspectFile(in, iStorageName);
        return;
    }

    // The in-work body is where A was mounted.
    CATISpecObject_var spBody;
    CATIPrtPart* pPrtPart = NULL;
    if (SUCCEEDED(spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart)) && pPrtPart)
    {
        CATIBasicTool_var spCurrentTool = pPrtPart->GetCurrentTool();
        spBody = spCurrentTool;
        pPrtPart->Release();
        pPrtPart = NULL;
    }

    CATISpecObject_var spA = FindDirectChildByType(spBody, kA_StartUp);
    if (spA != NULL_var && {{PKG}}Evidence::FatherIs(spA, spBody))
    {
        in.found_a = true;
        in.type_a = spA->GetType();
        CheckPath(spPart, spBody, spA, in.path_a_reaches, in.path_a_depth);
    }

/*CADE:SET*/
    // B hangs directly off the Part.
    CATISpecObject_var spB = FindDirectChildByType(spPart, kB_StartUp);
    if (spB != NULL_var && {{PKG}}Evidence::FatherIs(spB, spPart))
    {
        in.found_b = true;
        in.type_b = spB->GetType();
        CheckPath(spPart, spPart, spB, in.path_b_reaches, in.path_b_depth);
    }
/*CADE:ELEMENT*/
    // B sits under its own MechanicalSet container, one level below the Part.
    CATISpecObject_var spB =
        {{PKG}}Evidence::FindInPartSubtree(spPart, kB_StartUp, spBody);
    if (spB != NULL_var
        && {{PKG}}Evidence::ReachesPartWithoutBody(spB, spPart, spBody))
    {
        in.found_b = true;
        in.type_b = spB->GetType();
        // B's real father is the container, so the path is Part -> container -> B.
        CheckPath(spPart, {{PKG}}Evidence::FatherOf(spB), spB,
                  in.path_b_reaches, in.path_b_depth);
    }
/*CADE:END*/

    WriteInspectFile(in, iStorageName);
}
