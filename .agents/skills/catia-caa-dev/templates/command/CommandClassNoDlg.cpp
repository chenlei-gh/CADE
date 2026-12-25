//===================================================================
// COPYRIGHT DASSAULT SYSTEMES YYYY
//===================================================================
// <CommandClassName>.cpp
// [CADE] 无对话框 CATStateCommand 模板（遵循 Dassault DialogEngine 规范）
//===================================================================

#include "<CommandClassName>.h"

#include "CATDialogState.h"
#include "CATPathElement.h"
#include "CATPathElementAgent.h"
#include "CATCommandGlobalUndo.h"
#include "CATCreateExternalObject.h"

// 官方对象模型宏绑定
CATCreateClass(<CommandClassName>);
CATImplementClass(<CommandClassName>, Implementation, CATStateCommand, CATNull);

<CommandClassName>::<CommandClassName>()
    : CATStateCommand("<CommandClassName>")
    , _pSelAgent(NULL)
{
}

<CommandClassName>::~<CommandClassName>()
{
    // 官方生命周期铁律：严禁 delete，必须调用 RequestDelayedDestruction 并置空
    if (_pSelAgent)
    {
        _pSelAgent->RequestDelayedDestruction();
        _pSelAgent = NULL;
    }
}

void <CommandClassName>::BuildGraph()
{
    // 1. 获取初始状态（由 CATStateCommand 托管，不要手动 Release）
    CATDialogState *pInitState = GetInitialState("SelectStateId");
    if (!pInitState) return;

    // 2. 创建 3D 选择代理（按需调整过滤类型）
    _pSelAgent = new CATPathElementAgent("SelAgentId");
    if (_pSelAgent)
    {
        _pSelAgent->SetBehavior(CATDlgEngRepeat);
        _pSelAgent->AddElementType("CATISpecObject");
        pInitState->AddDialogAgent(_pSelAgent);

        // 3. 绑定自转换：每次拾取触发 OnElementSelected
        AddTransition(
            pInitState,
            pInitState,
            IsLastModifiedAgentCondition(_pSelAgent),
            Action((ActionMethod)&<CommandClassName>::OnElementSelected));
    }
}

CATStatusChangeRC <CommandClassName>::Activate(CATCommand *iFromClient, CATNotification *iNotif)
{
    return CATStatusChangeRCCompleted;
}

CATStatusChangeRC <CommandClassName>::Desactivate(CATCommand *iFromClient, CATNotification *iNotif)
{
    return CATStatusChangeRCCompleted;
}

CATStatusChangeRC <CommandClassName>::Cancel(CATCommand *iFromClient, CATNotification *iNotif)
{
    return CATStatusChangeRCCompleted;
}

CATBoolean <CommandClassName>::OnElementSelected(void *iData)
{
    if (!_pSelAgent) return FALSE;

    CATPathElement *pPath = _pSelAgent->GetValue();
    if (!pPath) return FALSE;

    // 在此实现选中对象后的核心业务逻辑
    return TRUE;
}

CATCommandGlobalUndo *<CommandClassName>::GetGlobalUndo()
{
    // 命令级全局撤销事务；若无需自定义事务，返回 NULL 走默认处理
    return NULL;
}
