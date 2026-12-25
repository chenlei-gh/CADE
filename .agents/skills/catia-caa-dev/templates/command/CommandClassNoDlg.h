//===================================================================
// COPYRIGHT DASSAULT SYSTEMES YYYY
//===================================================================
// <CommandClassName>.h
// [CADE] 无对话框 CATStateCommand 模板（遵循 Dassault DialogEngine 规范）
//===================================================================

#ifndef <CommandClassName>_H
#define <CommandClassName>_H

#include "CATStateCommand.h"
#include "CATBoolean.h"

class CATPathElementAgent;
class CATCommandGlobalUndo;

class <CommandClassName> : public CATStateCommand
{
    CATDeclareClass;

public:
    <CommandClassName>();
    virtual ~<CommandClassName>();

    // 状态机图构建
    virtual void BuildGraph();

    // 状态生命周期管理（激活、挂起、取消）
    virtual CATStatusChangeRC Activate(CATCommand *iFromClient, CATNotification *iNotif);
    virtual CATStatusChangeRC Desactivate(CATCommand *iFromClient, CATNotification *iNotif);
    virtual CATStatusChangeRC Cancel(CATCommand *iFromClient, CATNotification *iNotif);

    // 3D 元素选择动作响应
    CATBoolean OnElementSelected(void *iData);

    // 命令级全局 Undo/Redo 支持（不需要自定义事务时返回 NULL）
    virtual CATCommandGlobalUndo *GetGlobalUndo();

private:
    CATPathElementAgent *_pSelAgent;
};

#endif
