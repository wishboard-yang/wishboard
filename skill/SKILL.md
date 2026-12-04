---
name: wishboard
description: >-
  许愿式硬件开发技能：把一句中文产品构想变成嘉立创EDA（EasyEDA Pro）里可编辑的
  .eprj3 工程，并完成器件选型、参数反解、网表/BOM 导出与逐引脚复验；需求变更时在原
  工程上做增量改版，锁定项一律不动。当用户说"帮我做一块…板""把这个需求画成原理图"
  "改一下这版板子""这块板加个按键/改几颗灯""评估这个电路能不能投产"时使用。
  触发词：许愿、画原理图、生成工程、eprj3、嘉立创EDA CLI、lceda-pro、BOM、网表、
  增量改版、约束锁、复验。
---

# WishBoard 技能

## 这个技能做什么

把硬件需求变成**可核对**的工程结果，而不是一段"看起来对"的描述。四步固定流程：

1. `wish` —— 中文需求 → `spec.json`（功能/供电/充电/路数/目标频率/成本上限）
2. `design` —— `spec.json` → `ir.json`（功能块组合 + 555 参数反解 + 位号 + 锁定项）
3. `gen` —— `ir.json` → 编辑器里的真实工程 + `netlist.json` + `bom.csv` + `report.md`
4. `verify` —— 网表与 IR 逐引脚比对；不通过就**不算完成**

改版走 `patch`：只改受影响部分，锁定项（关键器件、对外接口、成本上限）有任何改动直接拒绝写入。

## 前置条件（先检查，缺一不可）

| 条件 | 检查方式 |
| --- | --- |
| 装了嘉立创EDA **专业版** v4.1.70+（浏览器版没有 CLI） | `"%WISHBOARD_LCEDA_EXE%" --help` 应打印版本头 |
| 编辑器能起来、桥接可用 | `"%WISHBOARD_LCEDA_EXE%" doctor` → `connected:true`、`versionMatch:true` |
| 工程根可写 | `config.json` 的 `APP_PROJECT_DIR` 指向的目录存在且可写 |

`WISHBOARD_LCEDA_EXE` 未设置时，按 `C:\Program Files\lceda-pro\lceda-pro.exe` 等常见路径探测。

## 标准操作顺序

```powershell
# 0) 自检（失败先修环境，不要硬跑）
python -m wishboard library sync

# 1) 需求解析
python -m wishboard wish "<用户的原始需求>" --out runs/task

# 2) 电路设计
python -m wishboard design --spec runs/task/spec.json --out runs/task

# 3) 写入编辑器 + 导出 + 复验
python -m wishboard gen --ir runs/task/ir.json --out runs/task

# 4) 需求变更（在既有工程上）
python tools/run_case2.py        # 参考实现：增量改版 + 锁定检查 + BOM diff
```

## 交付前必须自检的四件事

1. `report.md` 里 **5 项全绿**（器件一致 / 逐引脚网络一致 / 电源网络齐全 / 网络引脚数一致 / 成本达标）。
2. `drc.json` 里 `drcPass` 不是 `false`。
3. `connections.json` 中每条导线的 `net` 与 IR 一致。
4. 改版场景额外核对 `patch_plan.json`：`violations` 必须为空，`counts.removeComponents` 尽量为 0（说明是增量而不是重建）。

## 失败怎么处理（按错误码定位）

| 错误 | 含义 | 处理 |
| --- | --- | --- |
| `BRIDGE_NOT_READY` / `SPAWN_OWNER_TIMEOUT` | 编辑器窗口没起来或渲染器卡死 | 关掉 `lceda-pro` 进程后重开，`doctor` 确认 `connected:true` |
| `PROJECT_NOT_FOUND` | 用的是上次会话的工程 UUID | 现场重新读 `getCurrentProjectInfo()`，不要沿用状态文件 |
| `PARAM_REQUIRED: name 不能为空` | 器件没在库里解析到 | 先 `library sync`，确认型号能精确命中 |
| 网表为空字符串 | 原理图页没打开/没激活 | `openDocument` → `activateDocument` → `waitForDocumentReady` 后再取网表 |
| 引脚映射失败 | IR 语义引脚名在库器件里找不到 | 在 `wishboard/library.py` 的 `SYNONYMS` 里补同义词，不要跳过该引脚 |
| 改版后出现意外短接 | 新器件引脚压到旧器件引脚 | 新器件必须放到旧图之外的"改版区" |

## 硬性约束

- **不允许**跳过复验直接报告"完成"；也不允许把"网表里没有报错"当成复验通过。
- **不允许**在锁定项被改动的情况下写入工程——宁可失败退出，也不静默改锁。
- 器件必须来自编辑器内置库的真实检索结果，禁止凭记忆编造型号或件号。
- 每次写工程后都要 `waitForPersistReady`，读网表前要 `waitForAllDocsConsistent`。
