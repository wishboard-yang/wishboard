# 目标验收表

项目：**许愿板 WishBoard —— 许愿式硬件开发 Agent**
参赛话题：`#嘉立创EDA AI生态热身赛`｜赛道：AI Agent 赛道
实测环境：Windows 10 22H2｜嘉立创EDA专业版 **4.1.123.e61f456f**（CLI + 半离线模式）｜Python 3.12.14

> 说明：本表只记录**已在编辑器中真实跑通**的能力。未实现的部分写在文末"未达成/限制"，不含推测性结论。

## 一、立项目标 → 验收标准 → 实测

| # | 立项目标 | 验收标准（可核对） | 实测结果 | 证据（仓库内路径） | 结论 |
| --- | --- | --- | --- | --- | --- |
| 1 | 一句中文许愿 → 结构化指标 | 输出含功能/供电/充电/路数/目标频率/成本上限的 Spec，且能标出解析不出的项 | 输入"做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。" → `controller=555, function=breathing_led, led_count=1, power_source=li_ion_1s, charging=true, target_freq_hz=0.7, cost_max_cny=15` | `runs/case1/spec.json` | ✅ 达成 |
| 2 | 器件选型对齐库器件与件号 | 每个器件都能在编辑器内置库里按型号精确命中，并回读真实引脚 | 21 器件全部命中；如 `0603WAF1002T5E → R0603 / C25804`、`NE555PE4 → PDIP-8 / C2859604`、`USB3.1TYPE-C16P → C9900012665` | `catalog/library.cache.json`、`runs/case1/connections.json` | ✅ 达成 |
| 3 | 生成可编辑 `.eprj3` 原理图 | 工程可被编辑器打开，器件/导线/No-Connect 均为可编辑图元，位号与 IR 一致 | 生成 `wishboard-555-breathing-led-charger-led1.eprj3`：21 器件、63 条带网络名引出线、7 个 No-Connect | `runs/case1/editor/`（工程快照）、`docs/images/case1-schematic.png` | ✅ 达成 |
| 4 | 导出 BOM/网表并复验 | 网表可导出；与 IR 逐引脚一致；BOM 成本可核算 | 网表 62KB；复验 **5/5** 通过（器件、逐引脚网络、电源网络、引脚数、成本）；BOM **¥2.588 ≤ ¥15** | `runs/case1/netlist.json`、`runs/case1/bom.csv`、`runs/case1/report.md` | ✅ 达成 |
| 5 | 约束锁 + 增量改版 | 需求变更后只改受影响部分；锁定项零变更；给出 BOM diff | 追加"加按键 + LED 改 3 颗"：新增 6 器件、删除 0、仅替换 1 条导线（U2 RESET）、锁定项（J1/BT1/U1/成本/电压）零变更；BOM +¥0.142 | `runs/case2/patch_plan.json`、`runs/case2/bom_diff.json`、`runs/case2/report.md` | ✅ 达成 |
| 6 | 异常处理 | 缺货能替代；不可行要求必须显式失败且不破坏工程 | 3a：TP4056 缺货 → 自动选同封装替代 `TP4056_C17702041`，工程复验 5/5；3b：要求不存在的 `LED-SOT23-3` → 明确报错，工程目录哈希 `97c6e756…` 前后一致 | `runs/case3/report.json` | ✅ 达成 |
| 7 | 至少 3 个可运行测试案例 | 一条命令可跑，且给出预期结果 | `tools/run_cases.py` 依次跑通 case1/2/3，全部 PASS | `tools/run_cases.py` | ✅ 达成 |
| 8 | 开发记录真实连续 | 仓库保留真实 commit 记录 | 已推送 https://github.com/wishboard-yang/wishboard（Public），按开发阶段分多次提交 | 仓库 commit log | ✅ 达成 |
| 9 | 多模型兼容性实测 | 同一作品 + 同一任务在不同厂商模型上实测并附记录 | **DeepSeek 实测通过**：同一任务解析字段全部命中（请求 `deepseek-chat`，服务端返回 `deepseek-flash`）；适配层自测 4/4；其余 9 家未配置 Key，如实记为"未实测" | `docs/多模型验证记录.md`、`runs/model_matrix.json`、`tools/llm_selftest.py` | ✅ 达成（1 家） |
| 10 | 项目演示视频 | 展示真实输入、操作过程、可核验结果与异常处理 | 脚本已写好，录制待完成 | `docs/演示视频脚本.md` | ⏳ 待录制 |

## 二、复验机制（为什么结论可信）

1. 生成阶段用 `sch_SourcePin.getGeometry` 回读**真实引脚几何**，再用同义词表把 IR 的语义引脚名映射到库引脚号（`VCC/VDD`、`CTRL/CONT`、`THR/THRES`、`DIS/DISCH`、`A/ANODE`、`P1→pinNumber 1`…）。
2. 复验阶段把导出的网表解析成 `{位号.引脚号: 网络}`，与 IR 期望值**逐条**比对，任何一条不符即 FAIL。
3. 同时校验"网络引脚数"，可发现"连了一半"这类隐蔽错误。
4. DRC 结果随生成落盘（`runs/<case>/drc.json`，实测 `drcPass=true`）。

## 三、未达成 / 限制

| 项 | 现状 | 原因 |
| --- | --- | --- |
| PCB 自动布线 | 部分达成：导入 + 自动布局已通，布线未通 | `importChanges` 导入 27 器件 / 19 网络成功；`startAutoLayout` 作业 completed 并已保存（`runs/case2/pcb.json`）；`startAutoRouting` 被引擎拒绝（提示画布未就绪，实测 `hasOutline=false`，缺闭合板框） |
| MCU / LDO / 运放等功能块 | 未实现 | 功能块库仅覆盖本次案例所需电路；解析到未覆盖需求会进入"待确认" |
| 图面美观度 | 一般 | 网格排布 + 网络名连接，可读但不紧凑 |
| macOS / Linux | 未验证 | 仅在 Windows 实测 |
