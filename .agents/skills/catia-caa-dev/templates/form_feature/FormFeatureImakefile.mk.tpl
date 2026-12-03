# ==============================================================================
# Imakefile.mk for Mechanical Form Feature Module
# Target: CATIA V5 R28 (Verified against win_b64/code/lib)
# ==============================================================================
BUILT_OBJECT_TYPE = SHARED LIBRARY

# Core CAA Framework Libraries
LINK_WITH = \
    CATObjectSpecsModeler \
    ObjectModelerBase \
    MecModInterfaces \
    GMOperatorsInterfaces \
    GeometricObjects \
    TopologicalOperators \
    MechanicalModeler \
    SpecTopologyInterfaces \
    CATMathematics \
    JS0GROUP \
    CATApplicationFrame \
    DI0PANV2 \
    CATDialogEngine

# Local includes
INCLUDES = -I$(LocalInterfaces)
