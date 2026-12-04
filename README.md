# WishBoard · 许愿板

> 一句中文需求 → 可编辑的嘉立创EDA 工程 → 网表/BOM → 逐引脚复验 → 需求变更时做**增量改版**且锁定项不动。

参赛话题：`#嘉立创EDA AI生态热身赛`｜赛道：**AI Agent 赛道**（独立 Agent + Agent Skill + Workflow）

仓库：https://github.com/wishboard-yang/wishboard ｜ 演示视频：`docs/video/wishboard-demo.mp4`（3 分 15 秒，带中文解说）

![案例一：一句话生成的 Type-C 充电 555 呼吸灯板](docs/images/case1-schematic.png)

## 1. 解决什么问题

硬件立项的头两周，绝大部分时间不在"设计"，而在把一句话变成能投产的东西：拆指标、选型、算参数、画图、导网表、核 BOM、跑 ERC/DRC。更麻烦的是需求一变（加个按键、灯改 3 颗、某个料缺货），此前的工作常常只能推倒重来，之前谈定的接口、封装、成本约束没有任何机制保证不被悄悄改掉。

WishBoard 把这条链路做成可复现的流水线，并且把"改版"当成一等公民：

1. **许愿 → Spec**：中文需求解析成结构化指标（灯效、供电、充电、路数、目标频率、成本上限）。
2. **Spec → IR**：功能块组合 + 参数求解（例如按目标频率反解 555 的 Ra/Rb/C 并吸附到 E12 系列）。
3. **IR → 工程**：通过**嘉立创EDA 专业版 CLI** 调用 Source API，在 `.eprj3` 工程里真实放置器件、写导线、设置 No-Connect。
4. **复验**：导出网表，与 IR **逐引脚**比对；导出 BOM 核成本。不是"看起来画出来了"，而是每个引脚落在哪个网络都能对上。
5. **增量改版**：需求变更时先算结构 diff，再只改受影响的部分；**锁定项**（关键器件、对外接口、成本上限）有任何改动直接拒绝写入。

## 2. 三个可运行案例

| 案例 | 输入 | 命令 | 预期结果（实测见括号） |
| --- | --- | --- | --- |
| ① 端到端生成 | "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。" | `python tools/run_case1.py` | 21 器件 / 16 网络 / 复验 5 项全过 / BOM ¥2.588（**通过**） |
| ② 增量改版 | 同上 + "再加一个按键，LED 改成 3 颗。" | `python tools/run_case2.py` | 新增 6 器件、删除 0、仅改 1 条导线；锁定器件零变更；BOM diff 明确；复验 5 项全过（**通过**） |
| ③ 异常与边界 | 3a TP4056 缺货；3b 要求换成库里不存在的封装 | `python tools/run_case3.py` | 3a 自动选同封装替代料并复验通过；3b 明确报错且原工程哈希零变化（**通过**） |

一次跑完：`python tools/run_cases.py`（每个案例前自动重启编辑器，保证桥接干净）。

## 3. 快速开始

### 3.1 环境要求

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows 10/11（当前实测环境）；macOS/Linux 未验证 |
| 嘉立创EDA专业版 | **v4.1.123**（CLI 需 v4.1.70+，Source API 需 v4.1.83+；实测版本 `4.1.123.e61f456f`） |
| Python | 3.10+（实测 3.12.14），无第三方依赖 |
| 运行模式 | 半离线 / 全离线 / 在线均可（实测 HALF_OFFLINE） |

### 3.2 安装与配置

```powershell
# 1) 安装嘉立创EDA专业版（官网 lceda.cn/page/download），并至少打开一次
# 2) 指定 CLI 可执行文件（也可写进环境变量 WISHBOARD_LCEDA_EXE）
$env:WISHBOARD_LCEDA_EXE = "C:\Program Files\lceda-pro\lceda-pro.exe"

# 3) 自检：应输出 connected=true、versionMatch=true
python -m wishboard library sync
```

### 3.3 用法

```powershell
# 一句许愿 → 结构化指标
python -m wishboard wish "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。" --out runs/demo

# 指标 → 电路 IR
python -m wishboard design --spec runs/demo/spec.json --out runs/demo

# IR → 嘉立创EDA 工程 + 网表 + BOM + 复验
python -m wishboard gen --ir runs/demo/ir.json --out runs/demo

# 单独复验任意一次生成结果
python -m wishboard verify --ir runs/demo/ir.json --netlist runs/demo/netlist.json
```

产物在 `runs/<case>/`：`spec.json`、`ir.json`、`netlist.json`、`bom.csv`、`connections.json`（每条导线与引脚映射）、`report.md`（复验报告）、`state.json`（器件 ↔ primitiveId 映射，改版用）。

## 4. 与嘉立创EDA CLI 的对接

全部通过 `lceda-pro` 内置 CLI，没有绕开编辑器：

| 环节 | 实际调用 |
| --- | --- |
| 建工程 | `dmt_Project.createProject` + `waitForReady` |
| 打开工程 | `lceda-pro open --path <工程>.eprj3`（`.eprj3` 与磁盘双向同步） |
| 器件检索 | `lib_Device.search`（按型号精确命中，如 `0603WAF1002T5E → C25804`） |
| 放置器件 | `sch_SourcePrimitiveComponent.add` → `sch_SourcePin.getGeometry` 回读真实引脚几何 |
| 连线 | `sch_SourcePrimitiveWire.add`（每个引脚一段引出线 + 网络名） |
| 未用引脚 | `sch_SourcePin.setNoConnect` |
| 屏障 | `sch_SourceDocument.waitForPersistReady`（落盘）、`sch_Document.waitForAllDocsConsistent`（读模型） |
| 网表 | `sch_Netlist.getNetlist`（需先 `openDocument` + `activateDocument`） |
| PCB 导入 | `pcb_Document.importChanges(原理图 uuid, force)` → 器件与网络落到 PCB（实测 27 器件 / 19 网络） |
| PCB 布局 | `pcb_Document.startAutoLayout` + `getAutoJobStatus` 轮询 → 作业完成后 `save` |

命令与 API 一律运行时发现（`--help`、`doc api`、`doc format`），不依赖记忆中的签名；每次调用先判 `ok`，`invoke` 之后还判业务 `value`。

### 4.1 踩过并写进代码的坑

| 现象 | 根因 | 现在的做法 |
| --- | --- | --- |
| 电源符号按坐标放置后，GND/VBUS 引脚全悬空 | 符号的连接点在旋转后不在锚点上 | 改为"引脚引出线 + 网络名"，连通性由几何保证 |
| 网络标号与已命名导线冲突（`PARAM_INVALID 网络名冲突`） | 导线已带网络名，标号再命名即冲突 | 只保留带网络名的引出线 |
| 网表导出为空字符串 | 原理图页未打开/未激活，画布未重建 | 先 `openDocument` + `activateDocument` + `waitForDocumentReady` |
| 改版后新器件引脚短接旧器件 | 锚点不撞但**引脚坐标**撞（不同符号引脚偏移不同） | 新增器件统一放到旧图右侧"改版区"，物理隔离 |
| 重启编辑器后工程 UUID 变化导致 `PROJECT_NOT_FOUND` | 沿用了上次会话的身份 | 每次改版现场重新读取 projectId / 原理图名 / 图页名 |
| 连续 open/close 后桥接卡死 | 渲染器堆积 | 每个案例前重启编辑器；失败自动 `taskkill` 并重试一次 |

## 5. 为什么复验可信

`wishboard/verify.py` 做五件事，任何一项不过就判 FAIL：

1. **器件一致**：工程里的位号集合 == IR 的位号集合。
2. **逐引脚网络一致**：用 `getGeometry` 拿到的真实引脚号，把 IR 的语义引脚（VCC/OUT/A/K/P1…）映射到库引脚，再与网表里每个引脚的 `net` 逐一比对。
3. **电源/地网络齐全**。
4. **网络引脚数一致**（防止"看起来连了、其实只连了一半"）。
5. **BOM 成本达标**（对照 Spec 里声明的上限）。

## 6. 现有限制（如实说明）

- **PCB 只打通到「导入 + 自动布局」**：`pcb_Document.importChanges` 已把 27 个器件、19 个网络导入 PCB（含飞线），`startAutoLayout` 作业完成并保存，见 `docs/images/pcb-import.png` 与 `runs/case2/pcb.json`。**自动布线未打通**：布线引擎要求板框闭合就绪，画布侧创建板框的入参仍在试，因此本次不声称"已生成可制板 PCB"。
- **功能块库覆盖有限**：已覆盖 Type-C 受电、TP4056 充电、1S 电池接口、电源开关、555 无稳态、LED 支路、复位按键；MCU 方案、LDO、运放等尚未建块，解析到未覆盖需求会进入"待确认"而不是硬猜。
- **库型号依赖编辑器内置系统库**：型号能否命中取决于本机库版本；`catalog/library.cache.json` 是实测缓存，换机器需 `library sync` 刷新。
- **图面美观度一般**：器件按网格排布、以网络名连接，可读但不如人手画的布局紧凑。
- **多模型实测**：DeepSeek 已实测通过（同一任务解析字段全部命中；请求 `deepseek-chat`、服务端返回 `deepseek-flash`），记录见 `docs/多模型验证记录.md`；其余 9 家未配置 Key，如实标为"未实测"。适配层用本地桩自测 4/4（`tools/llm_selftest.py`）。

## 7. 目录结构

```
wishboard/
├─ wishboard/            核心包
│  ├─ spec.py            中文需求 → 结构化 Spec（规则优先，模型增强，校验不过回退）
│  ├─ blocks.py          电路功能块（只关心"这段电路怎么连才对"）
│  ├─ design.py          Spec → IR：功能块组合 + 555 定时参数反解 + 位号分配 + 锁定
│  ├─ ir.py              电路中立表示、结构校验、diff、锁定违规检测
│  ├─ library.py         型号 → 库器件解析 + 引脚映射（含同义词表）
│  ├─ eda_cli.py         lceda-pro CLI 封装（会话/信封/屏障/自愈）
│  ├─ generator.py       IR → 工程（放置/连线/No-Connect/导出）
│  ├─ patch.py           增量改版引擎（最小编辑集）
│  ├─ verify.py          逐引脚复验
│  ├─ bom.py             器件目录、缺货替代、成本核算
│  └─ cli.py             命令行
├─ catalog/              器件目录、型号→器件缓存、多模型预设
├─ skill/SKILL.md        给任意支持 SKILL.md 的 Agent 的技能入口
├─ tools/                三个案例脚本 + 批量运行
└─ docs/                 架构说明、库器件映射、多模型验证记录、截图
```

## 8. 许可证

MIT。器件型号与立创件号来自嘉立创EDA 内置系统库检索结果，仅用于可复现的示例工程。
