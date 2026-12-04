//===================================================================
// COPYRIGHT DASSAULT SYSTEMES / CADE 2026
//===================================================================
// {{PKG}}HostMod.m
// LINK_WITH is the HostLinkProbe baseline (compiled, DLL imports checked).
// Forbidden here: topology libraries and the A/B implementation libraries.
//===================================================================

BUILT_OBJECT_TYPE = SHARED LIBRARY

LOCAL_CCFLAGS = /EHsc

LINK_WITH = $(WIZARD_LINK_MODULES)
WIZARD_LINK_MODULES = \
JS0GROUP \
JS0FM \
CATApplicationFrame \
CATDialogEngine \
DI0PANV2 \
CATObjectModelerBase \
CATObjectSpecsModeler \
ObjectSpecsModelerUUID \
CATMecModInterfaces \
CATVisualization \
CATViz
# END WIZARD EDITION ZONE
