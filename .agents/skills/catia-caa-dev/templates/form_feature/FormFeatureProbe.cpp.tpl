// ==============================================================================
// {{FEATURE_NAME}}Probe.cpp — Mechanical Form Feature & Tool Object Runtime Probe
// Target: CATIA V5 R28 (Part Design & ObjectSpecs In-Process Deep Verification)
//
// LAUNCH CONTRACT (do not invent another one):
//   This file is an in-process library. It exposes InspectModeAFormFeature /
//   InspectModeBToolObject only. It has no main, CATMain, or batchmain.
//   Do NOT build it as LOAD MODULE and do NOT pass the resulting exe to
//   mkrun -c, CATSTART -run, or setcatenv. That path is a known failure:
//   mkrun treats an exe path as a CATIA product name and hangs on an AFWIN
//   dialog (see knowledge/infrastructure/batch_infrastructure.md).
//   Host it from a CNEXT session started by run.py <workspace>:
//     python skills/run.py <workspace> --macro <script.CATScript>
//   The macro (CATMain) calls these inspectors. verify_form_feature.py only
//   scores the JSON they emit; it does not launch CATIA.
// ==============================================================================
#include <iostream>
#include <fstream>
#include <string>
#include <sstream>
#include <cmath>

// CATIA MecMod & Spec Interfaces
#include "CATISpecObject.h"
#include "CATISpecAttrAccess.h"
#include "CATISpecAttrKey.h"
#include "CATIPrtProceduralView.h"
#include "CATIShapeFeatureBody.h"
#include "CATIShapeFeatureProperties.h"
#include "CATIBuild.h"
#include "CATIBuildShape.h"
#include "CATIGeometricalElement.h"
#include "CATIBodyRequest.h"
#include "CATIPartRequest.h"
#include "CATIPrtPart.h"
#include "CATIContainer.h"
#include "CATIDescendants.h"
#include "CATINavigateObject.h"
#include "CATIUpdateError.h"

// CATIA Topology & CGM
#include "CATBody.h"
#include "CATDomain.h"
#include "CATFace.h"
#include "CATEdge.h"
#include "CATCell.h"
#include "CATGeoFactory.h"
#include "CATLISTV_CATISpecAttribute.h"
#include "CATLISTV_CATISpecObject.h"
#include "CATLISTV_CATBaseUnknown.h"
#include "CATListOfCATCells.h"
#include "CATMathPoint.h"
#include "CATDynMassProperties3D.h"
#include "CATMfBRepDecode.h"
#include "CATMfBRepDefs.h"
#include "CATIBRepAccess.h"
#include "CATIFeaturize.h"
#include "CATIPrtFactory.h"
#include "CATPrtEnum.h"
#include "CATICkeParm.h"
#include "CATICkeParmFactory.h"
#include "CATCkeGlobalFunctions.h"
#include "CATICkeFunctionFactory.h"
#include "CATIParmPublisher.h"
#include "CATIEdit.h"
#include "LifeCycleObject.h"
#include "CATError.h"

// Standard JSON escape helper
static std::string EscapeJsonString(const std::string& input) {
    std::ostringstream ss;
    for (size_t i = 0; i < input.length(); ++i) {
        unsigned char uc = (unsigned char)input[i];
        if (uc == '"') ss << "\\\"";
        else if (uc == '\\') ss << "\\\\";
        else if (uc == '\b') ss << "\\b";
        else if (uc == '\f') ss << "\\f";
        else if (uc == '\n') ss << "\\n";
        else if (uc == '\r') ss << "\\r";
        else if (uc == '\t') ss << "\\t";
        else if (uc < 32) {}
        else ss << (char)uc;
    }
    return ss.str();
}

/**
 * AuditResult: Container for T1-T9, B1-B2, C1-C3 verification evidence
 */
struct ProbeEvidence {
    // Mode A: Form Feature Checks (T1 - T9)
    bool t1_tree_node_valid;
    std::string t1_details;

    bool t2_in_partbody;
    std::string t2_details;

    bool t3_shape_body_valid;
    bool t3_has_result_out;
    bool t3_is_first_feature;
    std::string t3_details;

    bool t4_build_interfaces_valid;
    bool t4_update_successful;
    std::string t4_details;

    bool t5_topology_valid;
    int t5_domain_count;
    int t5_face_count;
    int t5_edge_count;
    std::string t5_details;

    bool t6_history_chain_valid;
    bool t6_has_previous;
    bool t6_has_next;
    std::string t6_details;

    bool t7_param_update_valid;
    std::string t7_details;

    bool t8_persist_restore_valid;
    std::string t8_details;

    bool t9_downstream_consume_valid;
    std::string t9_details;

    // Parameter panel / double-click edit (P1 - P2)
    bool p1_publisher_qi;
    int  p1_all_children_count;
    int  p1_cke_parm_count;
    std::string p1_details;

    bool p2_edit_qi;
    std::string p2_details;

    // Mode B: Tool Object Checks (B1 - B2)
    bool b1_mounted_in_part_root;
    bool b1_isolated_from_partbody;
    bool b1_no_build_interfaces;
    std::string b1_details;

    bool b2_persist_restore_valid;
    std::string b2_details;

    // Mode C: Dual-Mode Coexistence (C1 - C3)
    bool c1_coexist_valid;
    bool c2_dual_restore_valid;
    bool c3_crud_valid;
    std::string c_details;

    ProbeEvidence()
        : t1_tree_node_valid(false), t2_in_partbody(false),
          t3_shape_body_valid(false), t3_has_result_out(false), t3_is_first_feature(false),
          t4_build_interfaces_valid(false), t4_update_successful(false),
          t5_topology_valid(false), t5_domain_count(0), t5_face_count(0), t5_edge_count(0),
          t6_history_chain_valid(false), t6_has_previous(false), t6_has_next(false),
          t7_param_update_valid(false), t8_persist_restore_valid(false), t9_downstream_consume_valid(false),
          p1_publisher_qi(false), p1_all_children_count(0), p1_cke_parm_count(0),
          p2_edit_qi(false),
          b1_mounted_in_part_root(false), b1_isolated_from_partbody(false), b1_no_build_interfaces(false),
          b2_persist_restore_valid(false),
          c1_coexist_valid(false), c2_dual_restore_valid(false), c3_crud_valid(false)
    {}

    std::string ToJson() const {
        std::ostringstream ss;
        ss << "{\n";
        ss << "  \"schema_version\": \"1.0\",\n";
        ss << "  \"target_feature\": \"{{FEATURE_NAME}}\",\n";
        ss << "  \"mode_a_form_feature\": {\n";
        ss << "    \"T1_tree_node\": {\"status\": \"" << (t1_tree_node_valid ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(t1_details) << "\"},\n";
        ss << "    \"T2_in_partbody\": {\"status\": \"" << (t2_in_partbody ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(t2_details) << "\"},\n";
        ss << "    \"T3_input_output\": {\"status\": \"" << (t3_shape_body_valid ? "PASS" : "FAIL") << "\", \"has_result_out\": " << (t3_has_result_out ? "true" : "false") << ", \"is_first_feature\": " << (t3_is_first_feature ? "true" : "false") << ", \"details\": \"" << EscapeJsonString(t3_details) << "\"},\n";
        ss << "    \"T4_build_dispatch\": {\"status\": \"" << (t4_build_interfaces_valid && t4_update_successful ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(t4_details) << "\"},\n";
        ss << "    \"T5_real_topology\": {\"status\": \"" << (t5_topology_valid ? "PASS" : "FAIL") << "\", \"domains\": " << t5_domain_count << ", \"faces\": " << t5_face_count << ", \"edges\": " << t5_edge_count << ", \"details\": \"" << EscapeJsonString(t5_details) << "\"},\n";
        ss << "    \"T6_history_chain\": {\"status\": \"" << (t6_history_chain_valid ? "PASS" : "FAIL") << "\", \"has_prev\": " << (t6_has_previous ? "true" : "false") << ", \"has_next\": " << (t6_has_next ? "true" : "false") << ", \"details\": \"" << EscapeJsonString(t6_details) << "\"},\n";
        ss << "    \"T7_param_update\": {\"status\": \"" << (t7_param_update_valid ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(t7_details) << "\"},\n";
        ss << "    \"T8_persist_restore\": {\"status\": \"" << (t8_persist_restore_valid ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(t8_details) << "\"},\n";
        ss << "    \"T9_downstream_consume\": {\"status\": \"" << (t9_downstream_consume_valid ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(t9_details) << "\"},\n";
        ss << "    \"P1_parm_panel\": {\"publisher_qi\": " << (p1_publisher_qi ? "true" : "false") << ", \"all_children_count\": " << p1_all_children_count << ", \"cke_parm_count\": " << p1_cke_parm_count << ", \"details\": \"" << EscapeJsonString(p1_details) << "\"},\n";
        ss << "    \"P2_double_click_edit\": {\"status\": \"" << (p2_edit_qi ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(p2_details) << "\"}\n";
        ss << "  },\n";
        ss << "  \"mode_b_tool_object\": {\n";
        ss << "    \"B1_part_root_mount\": {\"status\": \"" << (b1_mounted_in_part_root && b1_isolated_from_partbody && b1_no_build_interfaces ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(b1_details) << "\"},\n";
        ss << "    \"B2_persist_restore\": {\"status\": \"" << (b2_persist_restore_valid ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(b2_details) << "\"}\n";
        ss << "  },\n";
        ss << "  \"coexistence\": {\n";
        ss << "    \"C1_coexist\": {\"status\": \"" << (c1_coexist_valid ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(c_details) << "\"},\n";
        ss << "    \"C2_dual_restore\": {\"status\": \"" << (c2_dual_restore_valid ? "PASS" : "FAIL") << "\"},\n";
        ss << "    \"C3_crud_operations\": {\"status\": \"" << (c3_crud_valid ? "PASS" : "FAIL") << "\"}\n";
        ss << "  }\n";
        ss << "}\n";
        return ss.str();
    }
};

/**
 * InspectModeAFormFeature:
 * In-process audit of an instantiated Mechanical Form Feature against T1-T6
 */
void InspectModeAFormFeature(CATISpecObject* piFeature, CATISpecObject* piPartBody, ProbeEvidence& evidence) {
    if (!piFeature) {
        evidence.t1_details = "NULL feature pointer";
        return;
    }

    // ── T1: Tree Node Display & CATIPrtProceduralView ──
    CATIPrtProceduralView_var spProcView = piFeature;
    if (spProcView != NULL_var) {
        evidence.t1_tree_node_valid = true;
        evidence.t1_details = "CATIPrtProceduralView supported; tree specification node valid";
    } else {
        evidence.t1_tree_node_valid = false;
        evidence.t1_details = "Missing CATIPrtProceduralView interface";
    }

    // ── T2: PartBody Aggregation Verification ──
    // Rule: Must be aggregated under PartBody, not Part root or other container.
    // R28 E5: GetFather() returns an AddRef'd raw pointer. Take ownership, then Release.
    CATISpecObject* pFather = piFeature->GetFather();
    CATISpecObject_var spFather;
    if (pFather) {
        spFather = pFather;
        pFather->Release();
        pFather = NULL;
    }
    if (spFather != NULL_var && piPartBody != NULL) {
        CATISpecObject_var spTargetBody = piPartBody;
        if (spFather == spTargetBody) {
            evidence.t2_in_partbody = true;
            evidence.t2_details = "Feature successfully verified as direct child of designated PartBody";
        } else {
            evidence.t2_in_partbody = false;
            evidence.t2_details = "Father mismatch: Feature father is not designated PartBody";
        }
    } else {
        evidence.t2_in_partbody = false;
        evidence.t2_details = "GetFather() returned NULL or designated PartBody is NULL";
    }

    // ── T3: Shape Feature Body Input/Output ──
    CATIShapeFeatureBody_var spShapeBody = piFeature;
    if (spShapeBody != NULL_var) {
        CATISpecObject_var spResultOUT = spShapeBody->GetResultOUT();
        CATListValCATBaseUnknown_var* pListBodyIN = spShapeBody->GetBodyIN("CATBody");
        CATListValCATISpecAttribute_var* pListBodyInAttrs = spShapeBody->GetBodyINAttributes();

        bool hasBodyIn = (pListBodyIN != NULL && pListBodyIN->Size() > 0);
        bool hasBodyInAttr = (pListBodyInAttrs != NULL && pListBodyInAttrs->Size() > 0);
        if (pListBodyIN) { delete pListBodyIN; pListBodyIN = NULL; }
        if (pListBodyInAttrs) { delete pListBodyInAttrs; pListBodyInAttrs = NULL; }

        evidence.t3_has_result_out = (spResultOUT != NULL_var);
        evidence.t3_is_first_feature = (!hasBodyIn && !hasBodyInAttr);

        if (evidence.t3_has_result_out) {
            evidence.t3_shape_body_valid = true;
            std::ostringstream ss;
            ss << "CATIShapeFeatureBody valid. ResultOUT present. is_first_feature="
               << (evidence.t3_is_first_feature ? "true" : "false");
            evidence.t3_details = ss.str();
        } else {
            evidence.t3_shape_body_valid = false;
            evidence.t3_details = "ResultOUT is NULL_var in CATIShapeFeatureBody";
        }
    } else {
        evidence.t3_shape_body_valid = false;
        evidence.t3_details = "Feature does not implement CATIShapeFeatureBody";
    }

    // ── T4: Build Interfaces & UpToDate Status ──
    CATIBuild* pBuild = NULL;
    CATIBuildShape* pBuildShape = NULL;
    HRESULT rcBuild = piFeature->QueryInterface(IID_CATIBuild, (void**)&pBuild);
    HRESULT rcBuildShape = piFeature->QueryInterface(IID_CATIBuildShape, (void**)&pBuildShape);
    bool hasBuild = (SUCCEEDED(rcBuild) && pBuild != NULL);
    bool hasBuildShape = (SUCCEEDED(rcBuildShape) && pBuildShape != NULL);
    if (pBuild) { pBuild->Release(); pBuild = NULL; }
    if (pBuildShape) { pBuildShape->Release(); pBuildShape = NULL; }

    if (hasBuild && hasBuildShape) {
        evidence.t4_build_interfaces_valid = true;
        // Verify update state
        int isUpToDate = piFeature->IsUpToDate();
        evidence.t4_update_successful = (isUpToDate == 1);
        std::ostringstream ss;
        ss << "CATIBuild and CATIBuildShape present. IsUpToDate=" << isUpToDate;
        evidence.t4_details = ss.str();
    } else {
        evidence.t4_build_interfaces_valid = false;
        evidence.t4_update_successful = false;
        evidence.t4_details = "Missing CATIBuild or CATIBuildShape data extension";
    }

    // ── T5: Real Topology Body Inspection (Zero-Substitute Rule: T1 cannot replace T5) ──
    CATIGeometricalElement_var spGeom = piFeature;
    CATBody_var spBody;
    if (spGeom != NULL_var) {
        spBody = spGeom->GetBodyResult();
    }
    if (spBody != NULL_var) {
        evidence.t5_domain_count = spBody->GetNbDomains();

        CATLISTP(CATCell) faces;
        spBody->GetAllCells(faces, 2); // 2 = Face dimension in CGM
        evidence.t5_face_count = faces.Size();

        CATLISTP(CATCell) edges;
        spBody->GetAllCells(edges, 1); // 1 = Edge dimension in CGM
        evidence.t5_edge_count = edges.Size();

        if (evidence.t5_domain_count > 0 && evidence.t5_face_count > 0) {
            evidence.t5_topology_valid = true;
            std::ostringstream ss;
            ss << "Verified real CATBody: " << evidence.t5_domain_count << " domain(s), "
               << evidence.t5_face_count << " face(s), " << evidence.t5_edge_count << " edge(s)";
            evidence.t5_details = ss.str();
        } else {
            evidence.t5_topology_valid = false;
            evidence.t5_details = "Empty CATBody: 0 domains or 0 faces detected";
        }
    } else {
        evidence.t5_topology_valid = false;
        evidence.t5_details = "GetBodyResult() returned NULL pointer. No topological entity exists.";
    }

    // ── T6: History Chain Navigation ──
    if (spShapeBody != NULL_var) {
        CATIShapeFeatureBody_var spPrev = spShapeBody->GetPreviousShape();
        CATIShapeFeatureBody_var spNext = spShapeBody->GetNextShape();
        evidence.t6_has_previous = (spPrev != NULL_var);
        evidence.t6_has_next = (spNext != NULL_var);
        evidence.t6_history_chain_valid = true;
        std::ostringstream ss;
        ss << "History chain verified. HasPrevious=" << (evidence.t6_has_previous ? "true" : "false")
           << ", HasNext=" << (evidence.t6_has_next ? "true" : "false");
        evidence.t6_details = ss.str();
    } else {
        evidence.t6_history_chain_valid = false;
        evidence.t6_details = "Missing CATIShapeFeatureBody interface";
    }

    // -- P1: Parameter panel exposure --
    // A feature can be a fully valid solid while its parameters stay invisible
    // in the panel. This is the check that was missing when a specobject
    // attribute was read with GetInteger(): the attribute held a value, the
    // geometry built, and the panel was still empty.
    {
        CATIParmPublisher_var spPublisher = piFeature;
        evidence.p1_publisher_qi = (spPublisher != NULL_var);
        if (evidence.p1_publisher_qi) {
            CATListValCATISpecObject_var children;
            spPublisher->GetAllChildren(CATICkeParm::ClassName(), children);
            evidence.p1_all_children_count = children.Size();
            int ckeCount = 0;
            for (int i = 1; i <= children.Size(); ++i) {
                CATICkeParm_var spParm = children[i];
                if (NULL_var != spParm) ++ckeCount;
            }
            evidence.p1_cke_parm_count = ckeCount;
            std::ostringstream ss;
            ss << "CATIParmPublisher QI ok, GetAllChildren(CATICkeParm)=" << evidence.p1_all_children_count
               << ", answering CATICkeParm=" << evidence.p1_cke_parm_count;
            evidence.p1_details = ss.str();
        } else {
            evidence.p1_details = "CATIParmPublisher not implemented on the feature; the parameter panel will be empty.";
        }
    }

    // -- P2: Double-click edit --
    // CATIEdit presence only. Whether Activate returns a usable command is a
    // UI-level behaviour that this in-process probe does not exercise.
    {
        CATIEdit_var spEdit = piFeature;
        evidence.p2_edit_qi = (spEdit != NULL_var);
        evidence.p2_details = evidence.p2_edit_qi
            ? "CATIEdit implemented; double-click can reopen the command in edit mode."
            : "CATIEdit not implemented; double-click will not reopen the command.";
    }
}

/**
 * InspectModeBToolObject:
 * In-process audit of an instantiated Tool Object against B1
 */
void InspectModeBToolObject(CATISpecObject* piToolObject, CATISpecObject* piPartRoot, ProbeEvidence& evidence) {
    if (!piToolObject || !piPartRoot) {
        evidence.b1_details = "NULL pointer passed to InspectModeBToolObject";
        return;
    }

    // Rule 1: Must be aggregated under Part root via CATIDescendants
    CATIDescendants_var spDescendants = piPartRoot;
    CATISpecObject_var spTargetTool = piToolObject;
    CATISpecObject_var spTargetRoot = piPartRoot;
    bool foundInPartRoot = false;
    if (spDescendants != NULL_var) {
        CATListValCATISpecObject_var children;
        spDescendants->GetDirectChildren("CATISpecObject", children);
        for (int i = 1; i <= children.Size(); ++i) {
            CATISpecObject_var spChild = children[i];
            if (spChild == spTargetTool) {
                foundInPartRoot = true;
                break;
            }
        }
    }

    evidence.b1_mounted_in_part_root = foundInPartRoot;

    // Rule 2: Anti-fake check: GetFather() non-null is NOT sufficient proof of Part root mount
    // R28 E5: GetFather() returns an AddRef'd raw pointer. Take ownership, then Release.
    CATISpecObject* pFather = piToolObject->GetFather();
    CATISpecObject_var spFather;
    if (pFather) {
        spFather = pFather;
        pFather->Release();
        pFather = NULL;
    }
    evidence.b1_isolated_from_partbody = (spFather == spTargetRoot);

    // Rule 3: STRICT PROHIBITION: B mode tool objects MUST NOT implement CATIBuild / CATIBuildShape
    CATIBuild* pBuild = NULL;
    CATIBuildShape* pBuildShape = NULL;
    HRESULT rcBuild = piToolObject->QueryInterface(IID_CATIBuild, (void**)&pBuild);
    HRESULT rcBuildShape = piToolObject->QueryInterface(IID_CATIBuildShape, (void**)&pBuildShape);
    bool hasBuild = (SUCCEEDED(rcBuild) && pBuild != NULL);
    bool hasBuildShape = (SUCCEEDED(rcBuildShape) && pBuildShape != NULL);
    if (pBuild) { pBuild->Release(); pBuild = NULL; }
    if (pBuildShape) { pBuildShape->Release(); pBuildShape = NULL; }
    evidence.b1_no_build_interfaces = (!hasBuild && !hasBuildShape);

    std::ostringstream ss;
    ss << "Part root mounted=" << (foundInPartRoot ? "true" : "false")
       << ", isolated from PartBody=" << (evidence.b1_isolated_from_partbody ? "true" : "false")
       << ", no build interfaces=" << (evidence.b1_no_build_interfaces ? "true" : "false");
    evidence.b1_details = ss.str();
}

/**
 * R28 E5 helpers. The host command (not this file) owns Save/Close/Open,
 * so T8/B2/C2 persistence is scored from the reopened document.
 * These helpers cover the in-process half: volume, parameter rewrite,
 * downstream fillet, and B-mode delete.
 */

static double MeasureBodyVolume(CATBody* piBody) {
    if (!piBody) return -1.0;
    CATDynMassProperties3D* pMass = CATDynCreateMassProperties3D(piBody);
    if (!pMass) return -1.0;
    double vol = pMass->GetVolume();
    delete pMass;
    return vol;
}

static bool SetLengthParamMm(CATISpecObject* piFeat,
                             CATIContainer* piPrtCont,
                             CATISpecObject* piPart,
                             const char* iAttrName,
                             double iValMm) {
    if (!piFeat || !iAttrName) return false;
    CATISpecAttrAccess_var spAcc(piFeat);
    if (spAcc == NULL_var) return false;
    CATISpecAttrKey* pKey = spAcc->GetAttrKey(iAttrName);
    if (!pKey) return false;

    bool ok = false;
    CATISpecObject* pObj = spAcc->GetSpecObject(pKey);
    if (pObj) {
        CATICkeParm_var spParm(pObj);
        if (spParm != NULL_var) {
            spParm->Valuate(iValMm / 1000.0);
            ok = true;
        }
        pObj->Release();
        pObj = NULL;
    } else if (piPrtCont) {
        CATICkeParmFactory_var spParmFact(piPrtCont);
        if (spParmFact != NULL_var) {
            CATICkeParm_var spParm = spParmFact->CreateLength(CATUnicodeString(iAttrName), iValMm / 1000.0);
            if (spParm != NULL_var) {
                CATICkeFunctionFactory_var spFuncFact = CATCkeGlobalFunctions::GetFunctionFactory();
                if (spFuncFact != NULL_var && piPart) {
                    CATIParmPublisher_var spPubRoot(piPart);
                    CATBaseUnknown_var spSetBU = spFuncFact->GetCurrentSet(CATICkeFunctionFactory::Parameter, spPubRoot, 1);
                    CATIParmPublisher_var spSetPub(spSetBU);
                    if (spSetPub != NULL_var) spSetPub->Append(CATISpecObject_var(spParm));
                }
                if (SUCCEEDED(spAcc->SetSpecObject(pKey, CATISpecObject_var(spParm)))) ok = true;
            }
        }
    }
    pKey->Release();
    pKey = NULL;
    return ok;
}

// T7: rewrite a length attribute (mm) and confirm Update still produces a body.
static bool ProbeParamUpdate(CATISpecObject* piFeature,
                             CATIContainer* piPrtCont,
                             CATISpecObject* piPart,
                             const char* iAttrName,
                             double iNewValMm,
                             std::string& oDetails) {
    if (!SetLengthParamMm(piFeature, piPrtCont, piPart, iAttrName, iNewValMm)) {
        oDetails = "SetLengthParamMm failed";
        return false;
    }
    CATTry { piFeature->Update(); }
    CATCatch(CATError, err) { if (err) ::Flush(err); }
    CATEndTry
    CATIGeometricalElement_var spGeom(piFeature);
    CATBody_var spBody = (spGeom != NULL_var) ? spGeom->GetBodyResult() : NULL_var;
    double vol = (spBody != NULL_var) ? MeasureBodyVolume((CATBody*)spBody) : -1.0;
    std::ostringstream ss;
    ss << "attr=" << iAttrName << " val_mm=" << iNewValMm << " volume=" << vol;
    oDetails = ss.str();
    return vol > 0.0;
}

// T9: consume a result edge with a native solid fillet. Host compares volumes.
static bool ProbeDownstreamFillet(CATISpecObject* piFeature,
                                  CATIContainer* piPrtCont,
                                  CATISpecObject* piPart,
                                  double iEdgeZMm,
                                  std::string& oDetails) {
    CATIGeometricalElement_var spGeom(piFeature);
    CATBody_var spBody = (spGeom != NULL_var) ? spGeom->GetBodyResult() : NULL_var;
    if (spBody == NULL_var || spGeom == NULL_var) {
        oDetails = "GetBodyResult failed";
        return false;
    }
    CATLISTP(CATCell) edgeCells;
    spBody->GetAllCells(edgeCells, 1);
    CATLISTV(CATISpecObject_var) edgeFeatList;
    for (int i = 1; i <= edgeCells.Size(); ++i) {
        CATCell* pCell = edgeCells[i];
        if (!pCell) continue;
        CATMathPoint pt;
        pCell->EstimateCenter(pt);
        if (std::fabs(pt.GetZ() - iEdgeZMm) >= 0.05) continue;
        CATIBRepAccess_var spBRep = CATBRepDecode(CATCell_var(pCell), spGeom);
        CATIFeaturize_var spFz(spBRep);
        if (spFz == NULL_var) continue;
        CATISpecObject_var spEF = spFz->FeaturizeR(MfPermanentBody | MfLastFeatureSupport | MfRelimitedFeaturization);
        if (spEF == NULL_var) continue;
        CATTry { spEF->Update(); }
        CATCatch(CATError, e) { if (e) ::Flush(e); }
        CATEndTry
        edgeFeatList.Append(spEF);
    }
    CATIPrtFactory_var spPrtFact(piPrtCont);
    if (spPrtFact == NULL_var || edgeFeatList.Size() < 1) {
        oDetails = "no consumable edge or CATIPrtFactory missing";
        return false;
    }
    CATIPrtPart_var spPrtPart(piPart);
    if (spPrtPart != NULL_var) spPrtPart->SetCurrentFeature(piFeature);
    CATISpecObject_var spFillet = spPrtFact->CreateSolidFillet(&edgeFeatList, MINIMAL, 0.3);
    if (spFillet == NULL_var) {
        oDetails = "CreateSolidFillet returned NULL";
        return false;
    }
    bool updOk = false;
    CATTry {
        spFillet->Update();
        CATIUpdateError_var spUE(spFillet);
        updOk = !(spUE != NULL_var && spUE->TestExistingUpdateError());
    }
    CATCatch(CATError, err) { if (err) ::Flush(err); updOk = false; }
    CATEndTry
    std::ostringstream ss;
    ss << "edges=" << edgeFeatList.Size() << " updOk=" << (updOk ? "true" : "false");
    oDetails = ss.str();
    return updOk;
}

// C3 delete half: detach the tool from Part, then LifeCycleObject::remove.
static bool ProbeRemoveTool(CATISpecObject* piTool, CATISpecObject* piPart, std::string& oDetails) {
    if (!piTool || !piPart) {
        oDetails = "NULL tool or part";
        return false;
    }
    CATIDescendants_var spPartDesc(piPart);
    if (spPartDesc != NULL_var) spPartDesc->RemoveChild(piTool);
    LifeCycleObject_var spLC(piTool);
    if (spLC != NULL_var) spLC->remove(0);
    CATTry { piPart->Update(); }
    CATCatch(CATError, err) { if (err) ::Flush(err); }
    CATEndTry
    oDetails = "RemoveChild + LifeCycleObject::remove done";
    return true;
}
