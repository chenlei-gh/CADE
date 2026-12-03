# ==============================================================================
# Imakefile.mk for Mechanical Form Feature Module
# Target: CATIA V5 R28 (Verified against win_b64/code/lib)
# ==============================================================================
BUILT_OBJECT_TYPE = SHARED LIBRARY

# Core CAA Framework Libraries
LINK_WITH = $(WIZARD_LINK_MODULES) \
    JS0GROUP \
    JS0FM \
    CATMathematics \
    CATMathStream \
    CATGeometricObjects \
    CATTopologicalOperators \
    CATTopologicalObjects \
    CATGMModelInterfaces \
    CATGMOperatorsInterfaces \
    CATObjectModelerBase \
    CATObjectSpecsModeler \
    ObjectSpecsModelerUUID \
    CATMecModInterfaces \
    CATMechanicalModeler \
    MechanicalModelerUUID \
    CATPartInterfaces \
    KnowledgeItf \
    CATVisualization \
    CATViz \
    CATApplicationFrame \
    DI0PANV2 \
    CATDialogEngine
