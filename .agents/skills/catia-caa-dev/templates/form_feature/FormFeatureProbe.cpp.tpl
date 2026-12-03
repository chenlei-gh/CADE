// ==============================================================================
// {{FEATURE_NAME}}Probe.cpp — Mechanical Form Feature & Tool Object Runtime Probe
// Target: CATIA V5 R28 (Part Design & ObjectSpecs In-Process Deep Verification)
// ==============================================================================
#include <iostream>
#include <fstream>
#include <string>
#include <sstream>

// CATIA MecMod & Spec Interfaces
#include "CATISpecObject.h"
#include "CATIPrtProceduralView.h"
#include "CATIShapeFeatureBody.h"
#include "CATIShapeFeatureProperties.h"
#include "CATIBuild.h"
#include "CATIBuildShape.h"
#include "CATIGeometricalElement.h"
#include "CATIBodyRequest.h"
#include "CATIPartRequest.h"
#include "CATIDescendants.h"
#include "CATINavigateObject.h"
#include "CATIUpdateError.h"

// CATIA Topology & CGM
#include "CATBody.h"
#include "CATDomain.h"
#include "CATFace.h"
#include "CATEdge.h"
#include "CATGeoFactory.h"
#include "CATLISTV_CATISpecAttribute.h"
#include "CATLISTV_CATISpecObject.h"
#include "CATLISTV_CATBaseUnknown.h"
#include "CATListOfCATCells.h"

// Standard JSON escape helper
static std::string EscapeJsonString(const std::string& input) {
    std::ostringstream ss;
    for (size_t i = 0; i < input.length(); ++i) {
        char c = input[i];
        if (c == '"') ss << "\\\"";
        else if (c == '\\') ss << "\\\\";
        else if (c == '\b') ss << "\\b";
        else if (c == '\f') ss << "\\f";
        else if (c == '\n') ss << "\\n";
        else if (c == '\r') ss << "\\r";
        else if (c == '\t') ss << "\\t";
        else ss << c;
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
        ss << "    \"T9_downstream_consume\": {\"status\": \"" << (t9_downstream_consume_valid ? "PASS" : "FAIL") << "\", \"details\": \"" << EscapeJsonString(t9_details) << "\"}\n";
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
    CATISpecObject_var spFather = piFeature->GetFather();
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
    CATISpecObject_var spFather = piToolObject->GetFather();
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
