<?xml version="1.0" encoding="iso-8859-1"?>
<eduFramework xmlns="http://www.3ds.ic"
              xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
              xsi:schemaLocation="http://www.3ds.ic ICModel.xsd">
  <!-- Prerequisites verified for CATIA V5 R28 Mechanical Form Feature -->
  <prerequisite name="System" access="Protected"/>
  <prerequisite name="SpecialAPI" access="Protected"/>
  <prerequisite name="Mathematics" access="Protected"/>
  <prerequisite name="GeometricObjects" access="Protected"/>
  <prerequisite name="NewTopologicalObjects" access="Protected"/>
  <prerequisite name="TopologicalOperators" access="Protected"/>
  <prerequisite name="GMModelInterfaces" access="Protected"/>
  <prerequisite name="GMOperatorsInterfaces" access="Protected"/>
  <prerequisite name="ObjectModelerBase" access="Protected"/>
  <prerequisite name="ObjectModelerSystem" access="Protected"/>
  <prerequisite name="ObjectSpecsLegacy" access="Protected"/>
  <prerequisite name="ObjectSpecsModeler" access="Protected"/>
  <prerequisite name="MecModInterfaces" access="Protected"/>
  <prerequisite name="MechanicalModeler" access="Protected"/>
  <prerequisite name="PartInterfaces" access="Protected"/>
  <prerequisite name="KnowledgeInterfaces" access="Protected"/>
  <prerequisite name="Visualization" access="Protected"/>
  <prerequisite name="VisualizationBase" access="Protected"/>
  <prerequisite name="ApplicationFrame" access="Protected"/>
  <prerequisite name="Dialog" access="Protected"/>
  <prerequisite name="DialogEngine" access="Protected"/>
  <!-- Required by the generated interaction layer:
       MechanicalCommands / MechanicalModelerUI - command and panel integration
       InteractiveInterfaces                      - CATIEdit double-click
       LiteralFeatures                            - CATICkeParm / CATIParmPublisher

       ObjectModelerNavigator is deliberately NOT declared: package_mount_rules
       reserves it for Mode B (the tree-navigating tool object). A Mode A solid
       feature must not claim it, and merge_prerequisites rejects the card. -->
  <prerequisite name="MechanicalCommands" access="Protected"/>
  <prerequisite name="MechanicalModelerUI" access="Protected"/>
  <prerequisite name="InteractiveInterfaces" access="Protected"/>
  <prerequisite name="LiteralFeatures" access="Protected"/>
</eduFramework>
