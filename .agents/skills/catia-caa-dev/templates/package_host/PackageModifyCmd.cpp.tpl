//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}ModifyCmd.cpp
// Target: CATIA V5 R28
//
// Reads one attribute, writes a different value, and reads it back. The
// target is chosen by CADE_C3_MODIFY_TARGET ("A" or "B"); one run touches
// exactly one object.
//
// A uses its Length attribute (tk_specobject CATICkeParm when panel_visible
// is true, or native tk_double when panel_visible is false). B uses its
// ToolEnabled attribute (tk_integer, default 1). Both are the first default
// attribute of the StartUp the package renders, so this command needs no
// attribute the templates do not already declare.
//
// The written value is the value read plus a fixed offset. A correct
// round trip therefore has three properties the evaluator checks: a value
// was readable before the write, the read-back equals the written value,
// and the read-back differs from the value read before the write. This
// command records the three numbers and never decides which check passed.
//===================================================================

#include "{{PKG}}ModifyCmd.h"
#include "{{PKG}}Evidence.h"

#include "CATCreateExternalObject.h"
#include "CATISpecObject.h"
#include "CATISpecAttrAccess.h"
#include "CATISpecAttrKey.h"
#include "CATIDescendants.h"
#include "CATIContainer.h"
#include "CATIPrtContainer.h"
#include "CATIPrtPart.h"
#include "CATIBasicTool.h"
#include "CATLISTV_CATISpecObject.h"
#include "CATICkeParm.h"
#include "CATICkeInst.h"
#include "CATICkeParmFactory.h"

#include "CATFrmEditor.h"
#include "CATDocument.h"
#include "CATInit.h"
#include "CATError.h"
#include "CATErrorMacros.h"

#include <stdlib.h>

CATCreateClass({{PKG}}ModifyCmd);
CATImplementClass({{PKG}}ModifyCmd, Implementation, CATStateCommand, CATNull);

static const char* const kA_StartUp = "{{A_STARTUP}}";
static const char* const kB_StartUp = "{{B_STARTUP}}";

// The attribute each target exposes. These names are the defaults the A and
// B generators emit when no parameter list is supplied.
static const char* const kA_Attr = "Length";
static const char* const kB_Attr = "ToolEnabled";

// Added to the value read before the write, so the written value is never
// equal to the original unless the read itself failed.
static const double kA_Delta = 7.5;
static const int    kB_Delta = 3;

static const char* const kEvidenceFile = "C3_modify.json";
static const char* const kTargetEnv = "CADE_C3_MODIFY_TARGET";

namespace
{
    struct ModifyRecord
    {
        bool evaluated;
        bool target_found;
        bool readable_before;
        bool write_ok;
        bool readable_after;

        // "double" for A, "int" for B. The evaluator reads the matching trio.
        CATUnicodeString value_kind;
        double before_double;
        double written_double;
        double after_double;
        int before_int;
        int written_int;
        int after_int;

        ModifyRecord()
          : evaluated(false), target_found(false), readable_before(false),
            write_ok(false), readable_after(false),
            before_double(0.0), written_double(0.0), after_double(0.0),
            before_int(0), written_int(0), after_int(0)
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

    void WriteDouble(FILE* fp, const char* name, double value, bool last)
    {
        fprintf(fp, "    \"%s\": %.6f%s\n", name, value, last ? "" : ",");
    }

    void WriteModifyFile(const ModifyRecord& m, const char* target,
                         const CATUnicodeString& iStorageName)
    {
        char path[1024];
        {{PKG}}Evidence::BuildEvidencePath(path, sizeof(path), kEvidenceFile);

        FILE* fp = fopen(path, "w");
        if (!fp) return;

        fprintf(fp, "{\n");
        fprintf(fp, "  \"schema_version\": \"2.0\",\n");
        fprintf(fp, "  \"schema_kind\": \"ab_coexistence_modify\",\n");
        fprintf(fp, "  \"status\": \"%s\",\n", m.evaluated ? "OBSERVED" : "NOT_EVALUATED");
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

        fprintf(fp, "  \"attribute\": ");
        {{PKG}}Evidence::WriteJsonString(fp, (target && target[0] == 'B') ? kB_Attr : kA_Attr);
        fprintf(fp, ",\n  \"value_kind\": ");
        {
            CATUnicodeString kind(m.value_kind);
            {{PKG}}Evidence::WriteJsonString(fp, kind.ConvertToChar());
        }
        fprintf(fp, ",\n");

        fprintf(fp, "  \"result\": {\n");
        {{PKG}}Evidence::WriteBoolField(fp, "target_found", m.target_found, false);
        {{PKG}}Evidence::WriteBoolField(fp, "readable_before", m.readable_before, false);
        {{PKG}}Evidence::WriteBoolField(fp, "write_ok", m.write_ok, false);
        {{PKG}}Evidence::WriteBoolField(fp, "readable_after", m.readable_after, false);
        WriteDouble(fp, "before_double", m.before_double, false);
        WriteDouble(fp, "written_double", m.written_double, false);
        WriteDouble(fp, "after_double", m.after_double, false);
        {{PKG}}Evidence::WriteIntField(fp, "before_int", m.before_int, false);
        {{PKG}}Evidence::WriteIntField(fp, "written_int", m.written_int, false);
        {{PKG}}Evidence::WriteIntField(fp, "after_int", m.after_int, true);
        fprintf(fp, "  }\n");
        fprintf(fp, "}\n");
        fclose(fp);
    }

    // Reads, changes, and re-reads one double-valued attribute. Supports both
    // native tk_double attributes (panel_visible=False) and tk_specobject
    // CATICkeParm Length attributes (panel_visible=True default). The key is
    // released on every path.
    void ModifyDouble(const CATISpecObject_var& spObject, const char* attr,
                      double delta, ModifyRecord& m)
    {
        m.value_kind = CATUnicodeString("double");

        CATISpecAttrAccess* pAccess = NULL;
        HRESULT rc = spObject->QueryInterface(IID_CATISpecAttrAccess, (void**)&pAccess);
        if (FAILED(rc) || !pAccess) return;

        CATISpecAttrKey* pKey = pAccess->GetAttrKey(attr);
        if (!pKey)
        {
            pAccess->Release();
            return;
        }

        const CATAttrKind attrKind = pKey->GetType();
        if (attrKind == tk_double)
        {
            m.before_double = pAccess->GetDouble(pKey);
            m.readable_before = true;
            m.written_double = m.before_double + delta;

            rc = pAccess->SetDouble(pKey, m.written_double);
            m.write_ok = SUCCEEDED(rc);

            if (m.write_ok)
            {
                m.after_double = pAccess->GetDouble(pKey);
                m.readable_after = true;
            }
        }
        else if (attrKind == tk_specobject)
        {
            CATISpecObject_var spSpec = pAccess->GetSpecObject(pKey);
            CATICkeParm_var spParm = spSpec;
            if (NULL_var == spParm)
            {
                // PackageCreateCmd instantiates A directly via CATOsmSUHandler
                // without running A's CreateCmd, so a panel-visible Length
                // specobject may initially be NULL_var. Create and attach it on
                // the owning container (0.0 m matches an unset prior value).
                CATIContainer_var spFeatCont = spObject->GetFeatContainer();
                CATICkeParmFactory_var spParmFactory = spFeatCont;
                if (NULL_var != spParmFactory)
                {
                    spParm = spParmFactory->CreateLength(CATUnicodeString(attr), 0.0);
                    if (NULL_var != spParm)
                    {
                        CATTry
                        {
                            pAccess->SetSpecObject(pKey, CATISpecObject_var(spParm));
                        }
                        CATCatch(CATError, err)
                        {
                            if (err) ::Flush(err);
                            spParm = NULL_var;
                        }
                        CATEndTry
                    }
                }
            }

            if (NULL_var != spParm)
            {
                CATICkeInst_var spValBefore = spParm->Value();
                if (NULL_var != spValBefore)
                {
                    m.before_double = spValBefore->AsReal() * 1000.0;
                    m.readable_before = true;
                    m.written_double = m.before_double + delta;

                    CATTry
                    {
                        spParm->Valuate(m.written_double / 1000.0);
                        m.write_ok = true;
                    }
                    CATCatch(CATError, err)
                    {
                        if (err) ::Flush(err);
                        m.write_ok = false;
                    }
                    CATEndTry

                    if (m.write_ok)
                    {
                        CATICkeInst_var spValAfter = spParm->Value();
                        if (NULL_var != spValAfter)
                        {
                            m.after_double = spValAfter->AsReal() * 1000.0;
                            m.readable_after = true;
                        }
                    }
                }
            }
        }

        pKey->Release();
        pAccess->Release();
    }

    void ModifyInteger(const CATISpecObject_var& spObject, const char* attr,
                       int delta, ModifyRecord& m)
    {
        m.value_kind = CATUnicodeString("int");

        CATISpecAttrAccess* pAccess = NULL;
        HRESULT rc = spObject->QueryInterface(IID_CATISpecAttrAccess, (void**)&pAccess);
        if (FAILED(rc) || !pAccess) return;

        CATISpecAttrKey* pKey = pAccess->GetAttrKey(attr);
        if (!pKey)
        {
            pAccess->Release();
            return;
        }

        m.before_int = pAccess->GetInteger(pKey);
        m.readable_before = true;
        m.written_int = m.before_int + delta;

        rc = pAccess->SetInteger(pKey, m.written_int);
        m.write_ok = SUCCEEDED(rc);

        if (m.write_ok)
        {
            m.after_int = pAccess->GetInteger(pKey);
            m.readable_after = true;
        }

        pKey->Release();
        pAccess->Release();
    }
}

{{PKG}}ModifyCmd::{{PKG}}ModifyCmd()
  : CATStateCommand("{{PKG}}ModifyCmd")
{
}

{{PKG}}ModifyCmd::~{{PKG}}ModifyCmd()
{
}

void {{PKG}}ModifyCmd::BuildGraph()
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
        WriteModification(spPart, storageName, target);
    }
    else
    {
        ModifyRecord none;
        WriteModifyFile(none, target ? target : "", storageName);
    }

    GetInitialState("{{PKG}}ModifyCmdIdle");
    RequestDelayedDestruction();
}

HRESULT {{PKG}}ModifyCmd::AcquirePart(CATIContainer*& piPrtContainer,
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

void {{PKG}}ModifyCmd::WriteModification(const CATISpecObject_var& spPart,
                                        const CATUnicodeString& iStorageName,
                                        const char* target)
{
    ModifyRecord m;
    m.evaluated = true;

    const bool wantB = (target != NULL && target[0] == 'B');

    CATISpecObject_var spTarget;
/*CADE:SET*/
    if (wantB)
    {
        spTarget = FindDirectChildByType(spPart, kB_StartUp);
        if (spTarget != NULL_var && {{PKG}}Evidence::FatherIs(spTarget, spPart))
        {
            m.target_found = true;
            ModifyInteger(spTarget, kB_Attr, kB_Delta, m);
        }
    }
/*CADE:ELEMENT*/
    if (wantB)
    {
        CATISpecObject_var spBody;
        CATIPrtPart* pPrtPart = NULL;
        if (SUCCEEDED(spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart)) && pPrtPart)
        {
            CATIBasicTool_var spCurrentTool = pPrtPart->GetCurrentTool();
            spBody = spCurrentTool;
            pPrtPart->Release();
            pPrtPart = NULL;
        }
        spTarget = {{PKG}}Evidence::FindInPartSubtree(spPart, kB_StartUp, spBody);
        if (spTarget != NULL_var
            && {{PKG}}Evidence::ReachesPartWithoutBody(spTarget, spPart, spBody))
        {
            m.target_found = true;
            ModifyInteger(spTarget, kB_Attr, kB_Delta, m);
        }
    }
/*CADE:END*/
    else
    {
        CATISpecObject_var spBody;
        CATIPrtPart* pPrtPart = NULL;
        if (SUCCEEDED(spPart->QueryInterface(IID_CATIPrtPart, (void**)&pPrtPart)) && pPrtPart)
        {
            CATIBasicTool_var spCurrentTool = pPrtPart->GetCurrentTool();
            spBody = spCurrentTool;
            pPrtPart->Release();
            pPrtPart = NULL;
        }
        spTarget = FindDirectChildByType(spBody, kA_StartUp);
        if (spTarget != NULL_var && {{PKG}}Evidence::FatherIs(spTarget, spBody))
        {
            m.target_found = true;
            ModifyDouble(spTarget, kA_Attr, kA_Delta, m);
        }
    }

    WriteModifyFile(m, target, iStorageName);
}
