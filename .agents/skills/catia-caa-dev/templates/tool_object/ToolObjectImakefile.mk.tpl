# ==============================================================================
# Imakefile.mk for Part Tool Object Module (Mode B)
# Target: CATIA V5 R28 (Verified against win_b64/code/lib)
# Note: Mode B objects do not produce topology and MUST NOT link topological operators
# ==============================================================================
BUILT_OBJECT_TYPE = SHARED LIBRARY

# Core CAA Framework Libraries for Independent Part-Level Tool Object
LINK_WITH = $(WIZARD_LINK_MODULES) \
    JS0GROUP \
    JS0FM \
    CATObjectModelerBase \
    CATObjectSpecsModeler \
    ObjectSpecsModelerUUID \
    CATMecModInterfaces \
    CATObjectModelerNavigator \
    CATMechanicalModeler \
    MechanicalModelerUUID \
    KnowledgeItf \
    CATVisualization \
    CATViz \
    CATMathematics \
    CATApplicationFrame \
    DI0PANV2 \
    CATDialogEngine
