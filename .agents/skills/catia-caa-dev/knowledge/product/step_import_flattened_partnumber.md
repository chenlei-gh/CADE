---
id: product.step_import_flattened_partnumber
title: STEP 导入把装配路径压进 PartNumber / Imported path-flattened PartNumber
category: knowledge
domain: product
keywords: [STEP, import, PartNumber, flattened path, backslash, BOM, leaf part, GetChildren, 路径压缩, 叶子零件, 通用名, PartBody, PIVOT]
apis: [CATIProduct, CATIAProduct, CATIAProducts, CATIACollection]
requires: [product.assembly, philo.ref_vs_instance]
patterns: []
examples: []
release: [R19, R28]
tags: [product, assembly, import, BOM, pitfall, verified]
---

# STEP 导入把装配路径压进 PartNumber

## 结论（先看这条）

**PartNumber 里含反斜杠（形如 `A\B\C`）的节点是叶子零件，不是总成。**
`GetChildren()` 返回 NULL / 0 是正确行为，**不是缺陷**。

不要因为名字看起来像"多级路径"就推断它是子总成，也不要据此怀疑 BOM 遍历漏了子级。

## 实测证据（2026-12-22，B28）

装配体 `ArmrestASSY-1211`（桌面 `armrest/` 目录）经 COM 只读连接运行中的 CATIA 实测：

| 判据 | 实测值 |
|---|---|
| L2 节点总数 | 85 |
| L2 中 `children > 0` 的节点数 | **0** |
| PartNumber 含反斜杠的 L2 节点 | 8 |
| 目录内 `.CATPart` / `.CATProduct` | 87 / 1（唯一的 `.CATProduct` 是根装配体） |

8 个含反斜杠的节点，其 `ReferenceProduct.Parent.Name` 全部指向 `.CATPart`：

| PartNumber（节选） | 参考文档 | children |
|---|---|---|
| `Y1033919-...\Y1033949-...\主驾后侧扭簧` | `Y1033919-Y1033949-1.CATPart` | 0 |
| `Y1086379_1_BYD EZ Armrest ASSY.1\下盖板` | `Y1086379_1_BYDEZArmrestASSY1.CATPart` | 0 |
| `Y1033919-...\Y1179713-...\PartBody` | `Y1033919-Y1179713-1PartBody.CATPart` | 0 |

STEP 导入把原装配层级压平：每个叶子零件变成独立 `.CATPart`，原路径整段写进 PartNumber。
**文件扩展名是判据** —— `.CATPart` 结构上不可能有子级。

## 关联陷阱：通用名撞车（已修复）

同一批 STEP 导入数据里，PartNumber 大量重复：

| PartNumber | 出现次数 |
|---|---|
| `PartBody` | 7 |
| `____` | 3 |
| `PIVOT` | 3 |
| `___1` | 2 |
| `Body.3` | 2 |

**PartNumber 文字相同 ≠ 同一零件。** 曾因 BOM 聚合键只含 `(level, partNumber)`
而把物理不同的零件合并、另一行直接 `delete`（实测 92 → 79 行，丢 13 行，
被吞的 13 行参考产品指针**全部不同**）。

聚合键必须包含参考产品身份（`GetReferenceProduct()`），只合并同一参考的多个实例。
参考 `knowledge/product/assembly.md` 与 `philo.ref_vs_instance`。

## 如何自己验证（勿凭推断）

静态字节分析**区分不了**零件与装配体：`.CATPart` 与 `.CATProduct` 内部都含
`PRDREP` 标记（实测两者 `PRDREP` 计数均为 1），文件名引用也是压缩存储、明文搜不到。
**必须问 CATIA 本身。**

用 COM 连运行中的会话（只读，不启新进程、不动用户会话）：

```python
import win32com.client
catia = win32com.client.GetActiveObject("CATIA.Application")
root  = catia.ActiveDocument.Product
for i in range(1, root.Products.Count + 1):
    c = root.Products.Item(i)
    n = c.Products.Count if c.Products is not None else -1
    print(i, c.PartNumber, n)          # n == 0 -> 叶子零件
```

`c.Products.Count` 比 `GetChildren()` 更直接：
`GetChildren()` 对叶子返回 NULL，而 `Products` 是 Automation 集合，无子级时 `Count == 0`。

### ⚠️ pywin32 中文乱码

`pywin32` 默认编码取 COM 字符串，中文会变成方块（`□□□□`、`˫□෭□□□□□µװ□□ܳ□`）。
这是**读取侧乱码，不是装配体数据有问题** —— 同一份数据在 BOM 面板里显示正常。
别把它误判成缺陷。

## 别踩的坑

| 错误推断 | 实测 |
|---|---|
| "名字带路径 → 是子总成" | ❌ 8 个全部 `children == 0` |
| "`.CATProduct` 比 `.CATPart` 特殊 → 内部标记不同" | ❌ 两者 `PRDREP` 都为 1 |
| "`GetChildren()` 返回 -1 → 取不到子级 → 缺陷" | ❌ 叶子零件本来就无子级 |
| "PartNumber 相同 → 同一零件" | ❌ `PartBody` 出现 7 次，参考产品全不同 |
| "CAA 静态分析能判断有无子级" | ❌ 必须问 CATIA（COM / 宏） |

## 清理提醒

用 COM / 宏验证后，脚本与日志放仓库外（如 `C:/Users/DELL/.agents/skills/_tmp_*/`），
用完即删。仓库内不得遗留临时产物。
