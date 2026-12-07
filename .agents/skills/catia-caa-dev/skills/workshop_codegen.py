# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""C++ and resource rendering for a Start menu Workshop application.

Holds the generated-file bodies that ``workshop_application.inspect_create_workshop``
used to build inline. The rendering is pure: it reads the naming plan, the
target framework/module paths, and the three GUIDs, and returns the file list
plus the GUID mapping. It never touches disk, so the inspect path stays
read-only.

The bodies are kept here rather than in the template tree because they are
parameterised by more than a dozen names from the plan (class names, interface
names, factory names, GUIDs, year, workbench titles) and a placeholder
template would obscure which identifier lands where.
"""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import uuid

from actions import _resolve_icon_bytes


def _format_cpp_guid(u: uuid.UUID) -> str:
    """Format a python UUID into a standard C++ IID struct initializer."""
    b = u.bytes
    d1 = int.from_bytes(b[0:4], "big")
    d2 = int.from_bytes(b[4:6], "big")
    d3 = int.from_bytes(b[6:8], "big")
    d4 = ", ".join(f"0x{byte:02x}" for byte in b[8:16])
    return f"""{{ /* {str(u)} */
    0x{d1:08x},
    0x{d2:04x},
    0x{d3:04x},
    {{{d4}}}
  }}"""


def render_workshop_files(
    *,
    names: Dict[str, Any],
    fw: Any,
    li_dir: Any,
    src_dir: Any,
    guid_seed: Optional[Dict[str, str]],
    generate_icon: bool,
    dico_creation: Optional[Dict[str, Any]],
    fact_creation: Optional[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Return ``(file_creations, guids)`` for one workshop application.

    ``guid_seed`` reuses caller-supplied interface GUIDs so a plan can be
    replayed deterministically; without it three fresh UUIDs are drawn.
    """

    year_str = str(datetime.now().year)

    # Deterministic GUID generation or seed reuse
    if guid_seed:
        u_cfg = uuid.UUID(guid_seed["configuration_interface"])
        u_wks_fac = uuid.UUID(guid_seed["workshop_factory_interface"])
        u_wkb_fac = uuid.UUID(guid_seed["workbench_factory_interface"])
    else:
        u_cfg = uuid.uuid4()
        u_wks_fac = uuid.uuid4()
        u_wkb_fac = uuid.uuid4()

    guids = {
        "configuration_interface": str(u_cfg),
        "workshop_factory_interface": str(u_wks_fac),
        "workbench_factory_interface": str(u_wkb_fac),
    }

    # 1. Workshop Class Header
    wks_h_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workshop_class']}.h
// Workshop implementation for CATIA Start menu application
//===================================================================
#ifndef {names['workshop_class']}_h
#define {names['workshop_class']}_h

#include <CATBaseUnknown.h>

class CATCmdWorkshop;

class {names['workshop_class']} : public CATBaseUnknown
{{
    CATDeclareClass;

public:
    {names['workshop_class']}();
    virtual ~{names['workshop_class']}();

    void CreateCommands();
    CATCmdWorkshop* CreateWorkshop();
    CATClassId GetWorkbenchInterface();
    CATClassId GetAddinInterface();

private:
    {names['workshop_class']}(const {names['workshop_class']}&);
    {names['workshop_class']}& operator=(const {names['workshop_class']}&);
}};

#endif // {names['workshop_class']}_h
"""

    # 2. Workshop Class CPP
    wks_cpp_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workshop_class']}.cpp
// Workshop implementation
//===================================================================
#include "{names['workshop_class']}.h"
#include <CATCommandHeader.h>
#include <CATCreateWorkshop.h>
#include <TIE_CATIWorkshop.h>

TIE_CATIWorkshop({names['workshop_class']});

CATImplementClass({names['workshop_class']}, Implementation, CATBaseUnknown, CATNull);

{names['workshop_class']}::{names['workshop_class']}()
    : CATBaseUnknown()
{{
}}

{names['workshop_class']}::~{names['workshop_class']}()
{{
}}

void {names['workshop_class']}::CreateCommands()
{{
}}

CATCmdWorkshop* {names['workshop_class']}::CreateWorkshop()
{{
    NewAccess(CATCmdWorkshop, pWorkshop, {names['workshop_class']});

    NewAccess(CATCmdContainer, pToolbar, {names['workshop_class']}Tlb);
    SetAccessChild(pWorkshop, pToolbar);
    AddToolbarView(pToolbar, 1, Right);

    return pWorkshop;
}}

CATClassId {names['workshop_class']}::GetWorkbenchInterface()
{{
    return "{names['configuration_interface']}";
}}

CATClassId {names['workshop_class']}::GetAddinInterface()
{{
    return "{names['workshop_addin_interface']}";
}}
"""

    # 3. Workshop Factory Header
    wks_fac_h_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workshop_factory_class']}.h
// Factory class for {names['workshop_class']} workshop
//===================================================================
#ifndef {names['workshop_factory_class']}_h
#define {names['workshop_factory_class']}_h

#include <CATWorkshopFactory.h>

CATDeclareWorkshopFactory({names['workshop_class']});

#endif // {names['workshop_factory_class']}_h
"""

    # 4. Workshop Factory CPP
    wks_fac_cpp_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workshop_factory_class']}.cpp
// Factory implementation for {names['workshop_class']} workshop
//===================================================================
#include "{names['workshop_class']}.h"
#include "{names['workshop_factory_class']}.h"
#include "TIE_{names['workshop_factory_interface']}.h"

CATImplementWorkshopFactory({names['workshop_class']}, {names['workshop_factory_interface']});
"""

    # 5. Workshop Factory Interface Header
    wks_fac_itf_h_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workshop_factory_interface']}.h
// Factory interface for {names['workshop_class']} workshop
//===================================================================
#ifndef {names['workshop_factory_interface']}_h
#define {names['workshop_factory_interface']}_h

#include <CATIGenericFactory.h>

extern IID IID_{names['workshop_factory_interface']};

class {names['workshop_factory_interface']} : public CATIGenericFactory
{{
    CATDeclareInterface;

public:
}};

#endif // {names['workshop_factory_interface']}_h
"""

    # 6. Workshop Factory Interface CPP
    wks_fac_itf_cpp_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workshop_factory_interface']}.cpp
// Factory interface IID definition
//===================================================================
#include "{names['workshop_factory_interface']}.h"

IID IID_{names['workshop_factory_interface']} = {_format_cpp_guid(u_wks_fac)};

CATImplementInterface({names['workshop_factory_interface']}, CATIGenericFactory);
"""

    # 7. Local TIE for Workshop Factory
    tie_wks_fac_content = f"""#ifndef __TIE_{names['workshop_factory_interface']}
#define __TIE_{names['workshop_factory_interface']}

#include <string.h>
#include "CATBaseUnknown.h"
#include "CATMetaClass.h"
#include "CATMacForTie.h"
#include "{names['workshop_factory_interface']}.h"
#include "JS0DSPA.h"

#ifdef _WINDOWS_SOURCE
#define Exported __declspec(dllexport)
#define Imported __declspec(dllimport)
#else
#define Exported
#define Imported
#endif

/* To link an implementation with the interface {names['workshop_factory_interface']} */
#define declare_TIE_{names['workshop_factory_interface']}(classe) \\
 \\
 \\
class TIE{names['workshop_factory_interface']}##classe : public {names['workshop_factory_interface']} \\
{{ \\
   private: \\
      CATDeclareCommonTIEMembers \\
   public: \\
      CATDeclareTIEMethods({names['workshop_factory_interface']}, classe) \\
      CATDeclareIUnknownMethodsForCATBaseUnknownTIE \\
      CATDeclareIDispatchMethodsForCATBaseUnknownTIE \\
      CATDeclareCATBaseUnknownMethodsForTIE \\
      virtual unsigned char   Support (const CATUnicodeString & iEditName) const ; \\
      virtual CATBaseUnknown * Create (const CATUnicodeString & iIntfName) const ; \\
}};

/* Common methods inside a TIE */
#define common_TIE_{names['workshop_factory_interface']}(classe) \\
 \\
 \\
CATDefineCommonTIEMembers({names['workshop_factory_interface']}, classe) \\
 \\
 \\
CATImplementTIEMethods({names['workshop_factory_interface']}, classe) \\
CATImplementIUnknownMethodsForCATBaseUnknownTIE({names['workshop_factory_interface']}, classe, 1) \\
CATImplementIDispatchMethodsForCATBaseUnknownTIE({names['workshop_factory_interface']}, classe) \\
CATImplementCATBaseUnknownMethodsForTIE({names['workshop_factory_interface']}, classe) \\
 \\
unsigned char    TIE{names['workshop_factory_interface']}##classe::Support (const CATUnicodeString & iEditName) const \\
{{ \\
   return(((classe *)Tie_Method(NecessaryData.ForTIE,ptstat))->Support (iEditName)); \\
}} \\
CATBaseUnknown * TIE{names['workshop_factory_interface']}##classe::Create (const CATUnicodeString & iIntfName) const \\
{{ \\
   return(((classe *)Tie_Method(NecessaryData.ForTIE,ptstat))->Create (iIntfName)); \\
}} \\

#define TIE_{names['workshop_factory_interface']}(classe) \\
 \\
 \\
declare_TIE_{names['workshop_factory_interface']}(classe) \\
 \\
 \\
CATMetaClass * __stdcall TIE{names['workshop_factory_interface']}##classe::MetaObject() \\
{{ \\
   if (!meta_object) \\
   {{ \\
      meta_object=new CATMetaClass(&IID_{names['workshop_factory_interface']},"{names['workshop_factory_interface']}",{names['workshop_factory_interface']}::MetaObject(),classe::MetaObject(),TIE); \\
   }} \\
   return(meta_object); \\
}} \\
 \\
 \\
common_TIE_{names['workshop_factory_interface']}(classe) \\
 \\
 \\
CATImplementTIECreation({names['workshop_factory_interface']}, classe) \\
 \\
static CATFillDictionary Dic{names['workshop_factory_interface']}##classe(classe::MetaObject(),{names['workshop_factory_interface']}::MetaObject(),(void *)CreateTIE{names['workshop_factory_interface']}##classe)

#endif
"""

    # 8. Configuration Interface Header
    cfg_itf_h_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['configuration_interface']}.h
// Workbench configuration interface for {names['workshop_class']} workshop
//===================================================================
#ifndef {names['configuration_interface']}_h
#define {names['configuration_interface']}_h

#include <CATIWorkbench.h>

extern IID IID_{names['configuration_interface']};

class {names['configuration_interface']} : public CATIWorkbench
{{
    CATDeclareInterface;

public:
}};

#endif // {names['configuration_interface']}_h
"""

    # 9. Configuration Interface CPP
    cfg_itf_cpp_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['configuration_interface']}.cpp
// Workbench configuration interface IID definition
//===================================================================
#include "{names['configuration_interface']}.h"

IID IID_{names['configuration_interface']} = {_format_cpp_guid(u_cfg)};

CATImplementInterface({names['configuration_interface']}, CATIWorkbench);
"""

    # 10. Local TIE for Configuration Interface
    tie_cfg_content = f"""#ifndef __TIE_{names['configuration_interface']}
#define __TIE_{names['configuration_interface']}

#include <string.h>
#include "CATBaseUnknown.h"
#include "CATMetaClass.h"
#include "CATMacForTie.h"
#include "{names['configuration_interface']}.h"
#include "JS0DSPA.h"

#ifdef _WINDOWS_SOURCE
#define Exported __declspec(dllexport)
#define Imported __declspec(dllimport)
#else
#define Exported
#define Imported
#endif

/* To link an implementation with the interface {names['configuration_interface']} */
#define declare_TIE_{names['configuration_interface']}(classe) \\
 \\
 \\
class TIECATI{names['name']}Configuration##classe : public {names['configuration_interface']} \\
{{ \\
   private: \\
      CATDeclareCommonTIEMembers \\
   public: \\
      CATDeclareTIEMethods({names['configuration_interface']}, classe) \\
      CATDeclareIUnknownMethodsForCATBaseUnknownTIE \\
      CATDeclareIDispatchMethodsForCATBaseUnknownTIE \\
      CATDeclareCATBaseUnknownMethodsForTIE \\
      virtual void              CreateCommands () ; \\
      virtual CATCmdWorkbench * CreateWorkbench () ; \\
      virtual CATClassId        GetAddinInterface () ; \\
      virtual void              GetCustomInterfaces (CATListPV * oDefaultIIDList, CATListPV * oCustomIIDList) ; \\
}};

/* Common methods inside a TIE */
#define common_TIE_{names['configuration_interface']}(classe) \\
 \\
 \\
CATDefineCommonTIEMembers({names['configuration_interface']}, classe) \\
 \\
 \\
CATImplementTIEMethods({names['configuration_interface']}, classe) \\
CATImplementIUnknownMethodsForCATBaseUnknownTIE({names['configuration_interface']}, classe, 1) \\
CATImplementIDispatchMethodsForCATBaseUnknownTIE({names['configuration_interface']}, classe) \\
CATImplementCATBaseUnknownMethodsForTIE({names['configuration_interface']}, classe) \\
 \\
void              TIECATI{names['name']}Configuration##classe::CreateCommands () \\
{{ \\
   ((classe *)Tie_Method(NecessaryData.ForTIE,ptstat))->CreateCommands (); \\
}} \\
CATCmdWorkbench * TIECATI{names['name']}Configuration##classe::CreateWorkbench () \\
{{ \\
   return(((classe *)Tie_Method(NecessaryData.ForTIE,ptstat))->CreateWorkbench ()); \\
}} \\
CATClassId        TIECATI{names['name']}Configuration##classe::GetAddinInterface () \\
{{ \\
   return(((classe *)Tie_Method(NecessaryData.ForTIE,ptstat))->GetAddinInterface ()); \\
}} \\
void              TIECATI{names['name']}Configuration##classe::GetCustomInterfaces (CATListPV * oDefaultIIDList, CATListPV * oCustomIIDList) \\
{{ \\
   ((classe *)Tie_Method(NecessaryData.ForTIE,ptstat))->GetCustomInterfaces (oDefaultIIDList, oCustomIIDList); \\
}} \\

#define TIE_{names['configuration_interface']}(classe) \\
 \\
 \\
declare_TIE_{names['configuration_interface']}(classe) \\
 \\
 \\
CATMetaClass * __stdcall TIECATI{names['name']}Configuration##classe::MetaObject() \\
{{ \\
   if (!meta_object) \\
   {{ \\
      meta_object=new CATMetaClass(&IID_{names['configuration_interface']},"{names['configuration_interface']}",{names['configuration_interface']}::MetaObject(),classe::MetaObject(),TIE); \\
   }} \\
   return(meta_object); \\
}} \\
 \\
 \\
common_TIE_{names['configuration_interface']}(classe) \\
 \\
 \\
CATImplementTIECreation({names['configuration_interface']}, classe) \\
 \\
static CATFillDictionary Dic{names['configuration_interface']}##classe(classe::MetaObject(),{names['configuration_interface']}::MetaObject(),(void *)CreateTIECATI{names['name']}Configuration##classe)

#endif
"""

    # 11. Workbench Class Header
    wkb_h_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workbench_class']}.h
// Workbench implementation for {names['workshop_class']} workshop
//===================================================================
#ifndef {names['workbench_class']}_h
#define {names['workbench_class']}_h

#include <CATBaseUnknown.h>
#include "CATListPV.h"

class CATCmdWorkbench;

class {names['workbench_class']} : public CATBaseUnknown
{{
    CATDeclareClass;

public:
    {names['workbench_class']}();
    virtual ~{names['workbench_class']}();

    void CreateCommands();
    CATCmdWorkbench* CreateWorkbench();
    CATClassId GetAddinInterface();
    void GetCustomInterfaces(CATListPV* oDefaultIIDList, CATListPV* oCustomIIDList);

private:
    {names['workbench_class']}(const {names['workbench_class']}&);
    {names['workbench_class']}& operator=(const {names['workbench_class']}&);
}};

#endif // {names['workbench_class']}_h
"""

    # 12. Workbench Class CPP
    wkb_cpp_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workbench_class']}.cpp
// Workbench implementation
//===================================================================
#include "{names['workbench_class']}.h"
#include <CATCommandHeader.h>
#include <CATCreateWorkshop.h>
#include "TIE_{names['configuration_interface']}.h"

TIE_{names['configuration_interface']}({names['workbench_class']});

CATImplementClass({names['workbench_class']}, Implementation, CATBaseUnknown, CATNull);

{names['workbench_class']}::{names['workbench_class']}()
    : CATBaseUnknown()
{{
}}

{names['workbench_class']}::~{names['workbench_class']}()
{{
}}

void {names['workbench_class']}::CreateCommands()
{{
}}

CATCmdWorkbench* {names['workbench_class']}::CreateWorkbench()
{{
    NewAccess(CATCmdWorkbench, pWorkbench, {names['workbench_class']});

    NewAccess(CATCmdContainer, pToolbar, {names['workbench_class']}Tlb);
    SetAccessChild(pWorkbench, pToolbar);
    AddToolbarView(pToolbar, 1, Right);

    return pWorkbench;
}}

CATClassId {names['workbench_class']}::GetAddinInterface()
{{
    return "{names['workbench_addin_interface']}";
}}

void {names['workbench_class']}::GetCustomInterfaces(CATListPV* oDefaultIIDList, CATListPV* oCustomIIDList)
{{
}}
"""

    # 13. Workbench Factory Header
    wkb_fac_h_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workbench_factory_class']}.h
// Factory class for {names['workbench_class']} workbench
//===================================================================
#ifndef {names['workbench_factory_class']}_h
#define {names['workbench_factory_class']}_h

#include <CATWorkshopConfigurationFactory.h>

CATDeclareConfigurationFactory({names['workbench_class']});

#endif // {names['workbench_factory_class']}_h
"""

    # 14. Workbench Factory CPP
    wkb_fac_cpp_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workbench_factory_class']}.cpp
// Factory implementation for {names['workbench_class']} workbench
//===================================================================
#include "{names['workbench_class']}.h"
#include "{names['workbench_factory_class']}.h"
#include "TIE_{names['workbench_factory_interface']}.h"

CATImplementConfigurationFactory({names['workbench_class']}, {names['workbench_factory_interface']});
"""

    # 15. Workbench Factory Interface Header
    wkb_fac_itf_h_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workbench_factory_interface']}.h
// Factory interface for {names['workbench_class']} workbench
//===================================================================
#ifndef {names['workbench_factory_interface']}_h
#define {names['workbench_factory_interface']}_h

#include <CATIGenericFactory.h>

extern IID IID_{names['workbench_factory_interface']};

class {names['workbench_factory_interface']} : public CATIGenericFactory
{{
    CATDeclareInterface;

public:
}};

#endif // {names['workbench_factory_interface']}_h
"""

    # 16. Workbench Factory Interface CPP
    wkb_fac_itf_cpp_content = f"""// COPYRIGHT DASSAULT SYSTEMES {year_str}
//===================================================================
// {names['workbench_factory_interface']}.cpp
// Factory interface IID definition
//===================================================================
#include "{names['workbench_factory_interface']}.h"

IID IID_{names['workbench_factory_interface']} = {_format_cpp_guid(u_wkb_fac)};

CATImplementInterface({names['workbench_factory_interface']}, CATIGenericFactory);
"""

    # 17. Local TIE for Workbench Factory
    tie_wkb_fac_content = f"""#ifndef __TIE_{names['workbench_factory_interface']}
#define __TIE_{names['workbench_factory_interface']}

#include <string.h>
#include "CATBaseUnknown.h"
#include "CATMetaClass.h"
#include "CATMacForTie.h"
#include "{names['workbench_factory_interface']}.h"
#include "JS0DSPA.h"

#ifdef _WINDOWS_SOURCE
#define Exported __declspec(dllexport)
#define Imported __declspec(dllimport)
#else
#define Exported
#define Imported
#endif

/* To link an implementation with the interface {names['workbench_factory_interface']} */
#define declare_TIE_{names['workbench_factory_interface']}(classe) \\
 \\
 \\
class TIE{names['workbench_factory_interface']}##classe : public {names['workbench_factory_interface']} \\
{{ \\
   private: \\
      CATDeclareCommonTIEMembers \\
   public: \\
      CATDeclareTIEMethods({names['workbench_factory_interface']}, classe) \\
      CATDeclareIUnknownMethodsForCATBaseUnknownTIE \\
      CATDeclareIDispatchMethodsForCATBaseUnknownTIE \\
      CATDeclareCATBaseUnknownMethodsForTIE \\
      virtual unsigned char   Support (const CATUnicodeString & iEditName) const ; \\
      virtual CATBaseUnknown * Create (const CATUnicodeString & iIntfName) const ; \\
}};

/* Common methods inside a TIE */
#define common_TIE_{names['workbench_factory_interface']}(classe) \\
 \\
 \\
CATDefineCommonTIEMembers({names['workbench_factory_interface']}, classe) \\
 \\
 \\
CATImplementTIEMethods({names['workbench_factory_interface']}, classe) \\
CATImplementIUnknownMethodsForCATBaseUnknownTIE({names['workbench_factory_interface']}, classe, 1) \\
CATImplementIDispatchMethodsForCATBaseUnknownTIE({names['workbench_factory_interface']}, classe) \\
CATImplementCATBaseUnknownMethodsForTIE({names['workbench_factory_interface']}, classe) \\
 \\
unsigned char    TIE{names['workbench_factory_interface']}##classe::Support (const CATUnicodeString & iEditName) const \\
{{ \\
   return(((classe *)Tie_Method(NecessaryData.ForTIE,ptstat))->Support (iEditName)); \\
}} \\
CATBaseUnknown * TIE{names['workbench_factory_interface']}##classe::Create (const CATUnicodeString & iIntfName) const \\
{{ \\
   return(((classe *)Tie_Method(NecessaryData.ForTIE,ptstat))->Create (iIntfName)); \\
}} \\

#define TIE_{names['workbench_factory_interface']}(classe) \\
 \\
 \\
declare_TIE_{names['workbench_factory_interface']}(classe) \\
 \\
 \\
CATMetaClass * __stdcall TIE{names['workbench_factory_interface']}##classe::MetaObject() \\
{{ \\
   if (!meta_object) \\
   {{ \\
      meta_object=new CATMetaClass(&IID_{names['workbench_factory_interface']},"{names['workbench_factory_interface']}",{names['workbench_factory_interface']}::MetaObject(),classe::MetaObject(),TIE); \\
   }} \\
   return(meta_object); \\
}} \\
 \\
 \\
common_TIE_{names['workbench_factory_interface']}(classe) \\
 \\
 \\
CATImplementTIECreation({names['workbench_factory_interface']}, classe) \\
 \\
static CATFillDictionary Dic{names['workbench_factory_interface']}##classe(classe::MetaObject(),{names['workbench_factory_interface']}::MetaObject(),(void *)CreateTIE{names['workbench_factory_interface']}##classe)

#endif
"""

    # Resources
    rsc_path = fw.path / "CNext" / "resources" / "msgcatalog" / f"{names['workbench_class']}.CATRsc"
    wkb_nls_en_path = fw.path / "CNext" / "resources" / "msgcatalog" / f"{names['workbench_class']}.CATNls"
    wkb_nls_zh_path = fw.path / "CNext" / "resources" / "msgcatalog" / "Simplified_Chinese" / f"{names['workbench_class']}.CATNls"
    wks_nls_en_path = fw.path / "CNext" / "resources" / "msgcatalog" / f"{names['workshop_class']}.CATNls"
    wks_nls_zh_path = fw.path / "CNext" / "resources" / "msgcatalog" / "Simplified_Chinese" / f"{names['workshop_class']}.CATNls"

    wkb_rsc_content = f"""// Resource file for Workbench: {names['workbench_class']}
{names['workbench_class']}.Category = "Infrastructure";

{names['workbench_class']}.Icon.NormalPnl = "I_WkAs{names['workbench_class']}";
{names['workbench_class']}.Icon.PressedPnl = "IP_WkAs{names['workbench_class']}";
{names['workbench_class']}.Icon.FocusPnl = "IF_WkAs{names['workbench_class']}";

{names['workbench_class']}.Icon.NormalCtx = "I_WkNv{names['workbench_class']}";
{names['workbench_class']}.Icon.PressedCtx = "IP_WkNv{names['workbench_class']}";
{names['workbench_class']}.Icon.FocusCtx = "IF_WkNv{names['workbench_class']}";

{names['workbench_class']}.Icon.NormalRep = "I_Wk{names['workbench_class']}";
{names['workbench_class']}.Icon.PressedRep = "IP_Wk{names['workbench_class']}";
{names['workbench_class']}.Icon.FocusRep = "IF_Wk{names['workbench_class']}";
"""

    wkb_nls_en_content = f"""{names['workbench_class']}.Title = "{names['workbench_name']}";
{names['workbench_class']}.Help = "{names['workbench_name']} Workbench";
{names['workbench_class']}.ShortHelp = "{names['workbench_name']}";
{names['workbench_class']}.LongHelp = "{names['workbench_name']} Workbench for {names['workshop_name']} application";
{names['workbench_class']}Tlb.Title = "{names['workbench_name']} Toolbar";
"""

    wkb_nls_zh_content = f"""{names['workbench_class']}.Title = "{names['workbench_name']}";
{names['workbench_class']}.Help = "{names['workbench_name']} 工作台";
{names['workbench_class']}.ShortHelp = "{names['workbench_name']}";
{names['workbench_class']}.LongHelp = "{names['workshop_name']} 应用的 {names['workbench_name']} 工作台";
{names['workbench_class']}Tlb.Title = "{names['workbench_name']} 工具栏";
"""

    wks_nls_en_content = f"""{names['workshop_class']}.Title = "{names['workshop_name']}";
{names['workshop_class']}.Help = "{names['workshop_name']} Application";
{names['workshop_class']}.ShortHelp = "{names['workshop_name']}";
{names['workshop_class']}.LongHelp = "{names['workshop_name']} Application Workshop";
{names['workshop_class']}Tlb.Title = "{names['workshop_name']} Toolbar";
"""

    wks_nls_zh_content = f"""{names['workshop_class']}.Title = "{names['workshop_name']}";
{names['workshop_class']}.Help = "{names['workshop_name']} 应用";
{names['workshop_class']}.ShortHelp = "{names['workshop_name']}";
{names['workshop_class']}.LongHelp = "{names['workshop_name']} 应用工作区";
{names['workshop_class']}Tlb.Title = "{names['workshop_name']} 工具栏";
"""

    file_creations = [
        {"path": str(li_dir / f"{names['workshop_class']}.h"), "kind": "header", "content": wks_h_content},
        {"path": str(src_dir / f"{names['workshop_class']}.cpp"), "kind": "source", "content": wks_cpp_content},
        {"path": str(li_dir / f"{names['workshop_factory_class']}.h"), "kind": "header", "content": wks_fac_h_content},
        {"path": str(src_dir / f"{names['workshop_factory_class']}.cpp"), "kind": "source", "content": wks_fac_cpp_content},
        {"path": str(li_dir / f"{names['workshop_factory_interface']}.h"), "kind": "header", "content": wks_fac_itf_h_content},
        {"path": str(src_dir / f"{names['workshop_factory_interface']}.cpp"), "kind": "source", "content": wks_fac_itf_cpp_content},
        {"path": str(li_dir / f"TIE_{names['workshop_factory_interface']}.h"), "kind": "header", "content": tie_wks_fac_content},
        {"path": str(li_dir / f"{names['configuration_interface']}.h"), "kind": "header", "content": cfg_itf_h_content},
        {"path": str(src_dir / f"{names['configuration_interface']}.cpp"), "kind": "source", "content": cfg_itf_cpp_content},
        {"path": str(li_dir / f"TIE_{names['configuration_interface']}.h"), "kind": "header", "content": tie_cfg_content},
        {"path": str(li_dir / f"{names['workbench_class']}.h"), "kind": "header", "content": wkb_h_content},
        {"path": str(src_dir / f"{names['workbench_class']}.cpp"), "kind": "source", "content": wkb_cpp_content},
        {"path": str(li_dir / f"{names['workbench_factory_class']}.h"), "kind": "header", "content": wkb_fac_h_content},
        {"path": str(src_dir / f"{names['workbench_factory_class']}.cpp"), "kind": "source", "content": wkb_fac_cpp_content},
        {"path": str(li_dir / f"{names['workbench_factory_interface']}.h"), "kind": "header", "content": wkb_fac_itf_h_content},
        {"path": str(src_dir / f"{names['workbench_factory_interface']}.cpp"), "kind": "source", "content": wkb_fac_itf_cpp_content},
        {"path": str(li_dir / f"TIE_{names['workbench_factory_interface']}.h"), "kind": "header", "content": tie_wkb_fac_content},
        {"path": str(rsc_path), "kind": "rsc", "content": wkb_rsc_content},
        {"path": str(wkb_nls_en_path), "kind": "nls", "content": wkb_nls_en_content},
        {"path": str(wkb_nls_zh_path), "kind": "nls_zh", "content": wkb_nls_zh_content},
        {"path": str(wks_nls_en_path), "kind": "nls", "content": wks_nls_en_content},
        {"path": str(wks_nls_zh_path), "kind": "nls_zh", "content": wks_nls_zh_content},
    ]

    if dico_creation:
        file_creations.append(dico_creation)
    if fact_creation:
        file_creations.append(fact_creation)

    if generate_icon:
        icon_path = fw.path / "CNext" / "resources" / "graphic" / "icons" / "normal" / f"I_{names['workbench_name']}.bmp"
        icon_bytes = None
        try:
            from icon_provider import get_icon
            ico_file = get_icon(names["workbench_name"], format="bmp")
            if ico_file and ico_file.exists():
                icon_bytes = ico_file.read_bytes()
        except Exception:
            pass
        if not icon_bytes:
            icon_bytes = _resolve_icon_bytes("I_" + names["workbench_name"], hint=names["workbench_name"])
        if icon_bytes:
            file_creations.append({
                "path": str(icon_path),
                "kind": "icon_binary",
                "content": "[BINARY]",
                "binary_b64": base64.b64encode(icon_bytes).decode("ascii"),
            })


    return file_creations, guids
