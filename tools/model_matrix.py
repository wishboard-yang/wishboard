"""同任务多模型兼容性矩阵：同一句需求 + 同一套校验，跑一遍所有配置了 Key 的厂商。

用法：
  set WISHBOARD_MODEL_KEY=sk-xxx          # 各厂商通用（同一 Key 只对一家有效时逐家设置）
  python tools/model_matrix.py --out docs/多模型验证记录.md
未配置 Key 的厂商记录为"未实测"，不伪造结果。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, ".")
from wishboard.llm import ModelError, call_model, providers
from wishboard.spec import Spec, parse_llm, parse_rules

TASK = "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。"
EXPECT = {
    "controller": "555",
    "function": "breathing_led",
    "charging": True,
    "power_source": "li_ion_1s",
    "led_count": 1,
}


def judge(spec: Spec) -> tuple[bool, list[str]]:
    problems = []
    for key, want in EXPECT.items():
        got = getattr(spec, key, None)
        if got != want:
            problems.append(f"{key}: 期望 {want} 实得 {got}")
    return (not problems, problems)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/多模型验证记录.md")
    ap.add_argument("--only", nargs="*", default=None, help="只测这些厂商（按 providers.json 的键名）")
    args = ap.parse_args()

    rows = []
    selected = providers()
    if args.only:
        toks = [t.lower() for t in args.only]
        selected = {
            k: v for k, v in selected.items()
            if any(t in (k + " " + str(v.get("vendor", ""))).lower() for t in toks)
        }

    for name, preset in selected.items():
        vendor = preset.get("vendor", name)
        per_vendor = os.environ.get("WISHBOARD_KEY_" + name.split("-")[0].upper())
        if not per_vendor and not os.environ.get("WISHBOARD_MODEL_KEY"):
            rows.append({"vendor": vendor, "model": preset.get("model"), "status": "未实测",
                         "detail": "未配置该厂商 API Key"})
            continue
        try:
            parsed = call_model(name, TASK, key=per_vendor)
            spec = parse_llm(TASK, lambda w, _k=per_vendor: call_model(name, w, key=_k))
            ok, problems = judge(spec)
            if spec.parsed_by != "llm":
                ok = False
                problems.append("模型结果未通过校验，已回退规则解析：" + "；".join(spec.trace[-1:]))
            rows.append({"vendor": vendor, "model": preset.get("model"), "status": "通过" if ok else "未通过",
                         "detail": "；".join(problems) if problems else "字段全部命中",
                         "parsed": parsed, "by": spec.parsed_by})
        except ModelError as exc:
            msg = str(exc)
            if "402" in msg or "Insufficient Balance" in msg:
                status, detail = "已连通/余额不足", "401/402 鉴权通过，账户无余额（HTTP 402），充值后复测即可"
            elif "401" in msg:
                status, detail = "凭据无效", msg[:80]
            else:
                status, detail = "未实测", msg[:80]
            rows.append({"vendor": vendor, "model": preset.get("model"), "status": status, "detail": detail})
        except Exception as exc:  # noqa: BLE001
            rows.append({"vendor": vendor, "model": preset.get("model"), "status": "异常", "detail": str(exc)[:80]})

    lines = ["# 多模型兼容性验证记录", "",
             f"同一任务：`{TASK}`", "",
             "判定标准：解析出的 `controller/function/charging/power_source/led_count` 与预期一致；"
             "解析结果还必须通过 `Spec.validate()`。", "",
             "| 厂商 | 模型 | 结果 | 说明 |", "| --- | --- | --- | --- |"]
    for r in rows:
        lines.append(f"| {r['vendor']} | `{r['model']}` | {r['status']} | {r['detail']} |")
    passed = sum(1 for r in rows if r["status"] == "通过")
    evidence = [r for r in rows if r.get("parsed")]
    if evidence:
        lines += ["", "## 实测明细（模型原始解析结果）", "", "| 厂商 | 模型 | 解析来源 | 模型返回字段 |", "| --- | --- | --- | --- |"]
        for r in evidence:
            lines.append(f"| {r['vendor']} | `{r['model']}` | {r.get('by','')} | `{json.dumps(r['parsed'], ensure_ascii=False)}` |")
    lines += ["", f"通过厂商数：**{passed}** / {len(rows)}", "",
              "## 复现命令", "", "```powershell",
              "$env:WISHBOARD_MODEL_KEY = \"<各厂商 API Key>\"",
              "python tools/model_matrix.py", "```", "",
              "> 未配置 Key 的厂商显示“未实测”属于如实记录，不是通过。"]
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    import datetime, json as _json
    sidecar = Path("runs/model_matrix.json")
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(_json.dumps({
        "task": TASK, "expect": EXPECT,
        "ranAt": datetime.datetime.now().isoformat(timespec="seconds"),
        "rows": rows, "passed": passed, "total": len(rows),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"明细已写入 {sidecar}")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
