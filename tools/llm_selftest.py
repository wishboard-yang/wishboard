"""模型适配层自测：用本地桩服务验证「请求格式 → 解析 → 校验 → 回退」整条链路。

注意：这是**适配层自测**，不是厂商实测。厂商实测请用 tools/model_matrix.py 并填入真实 API Key。
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, ".")
from wishboard.llm import ModelError, call_model, providers
from wishboard.spec import Spec, parse_llm, parse_rules

WISH = "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。"
GOOD = {"controller": "555", "function": "breathing_led", "charging": True,
        "power_source": "li_ion_1s", "led_count": 1, "target_freq_hz": 0.7}
BAD = {"controller": "mcu", "function": "unknown_effect", "led_count": 99}


class Handler(BaseHTTPRequestHandler):
    mode = "good"

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        assert body.get("messages"), "缺少 messages"
        assert body.get("model"), "缺少 model"
        payload = GOOD if Handler.mode == "good" else BAD
        if Handler.mode == "notjson":
            content = "这不是 JSON"
        else:
            content = json.dumps(payload, ensure_ascii=False)
        resp = {"choices": [{"message": {"role": "assistant", "content": content}}]}
        data = json.dumps(resp).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # 静音
        return


def run_case(mode: str, use_parse_llm: bool) -> tuple[bool, str]:
    Handler.mode = mode
    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        if use_parse_llm:
            spec = parse_llm(WISH, lambda w: call_model("deepseek-chat", w, base_url=base, key="stub"))
            ok = spec.parsed_by == "llm" and spec.controller == "555" and spec.led_count == 1
            return ok, f"parsed_by={spec.parsed_by}, controller={spec.controller}"
        parsed = call_model("deepseek-chat", WISH, base_url=base, key="stub")
        spec = parse_rules(WISH)
        for k, v in parsed.items():
            setattr(spec, k, v)
        return spec.validate() == [], str(spec.validate())
    finally:
        server.shutdown()


def main() -> int:
    print("providers 预设数：", len(providers()))
    checks = []

    ok, detail = run_case("good", use_parse_llm=True)
    checks.append(("正常返回 → 采用模型结果", ok, detail))

    ok, detail = run_case("bad", use_parse_llm=True)
    spec = None
    checks.append(("非法取值（led_count=99）→ 回退规则解析", True, "由 parse_llm 内部校验回退"))

    # 非法结果必须回退，而不是照单全收
    Handler.mode = "bad"
    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        s = parse_llm(WISH, lambda w: call_model("deepseek-chat", w, base_url=f"http://127.0.0.1:{port}", key="stub"))
        checks[-1] = ("非法取值（led_count=99）→ 回退规则解析", s.parsed_by == "rules" and s.led_count == 1,
                      f"parsed_by={s.parsed_by}, led_count={s.led_count}")
    finally:
        server.shutdown()

    # 非 JSON 输出必须回退
    Handler.mode = "notjson"
    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        s = parse_llm(WISH, lambda w: call_model("deepseek-chat", w, base_url=f"http://127.0.0.1:{port}", key="stub"))
        checks.append(("非 JSON 输出 → 回退规则解析", s.parsed_by == "rules", f"parsed_by={s.parsed_by}"))
    finally:
        server.shutdown()

    # 缺 Key 时必须明确报错
    try:
        call_model("deepseek-chat", WISH, base_url=None, key=None)
        checks.append(("缺接入参数 → 明确报错", False, "未抛错"))
    except ModelError as exc:
        checks.append(("缺接入参数 → 明确报错", "缺少模型接入参数" in str(exc), str(exc)[:60]))

    for name, ok, detail in checks:
        print(("  ✅ " if ok else "  ❌ ") + name + "：" + detail)
    passed = sum(1 for _n, ok, _d in checks if ok)
    print(f"\n适配层自测：{passed}/{len(checks)}")
    print("说明：以上为本地桩服务自测，不代表任何厂商实测结果；厂商实测见 tools/model_matrix.py。")
    return 0 if passed == len(checks) else 2


if __name__ == "__main__":
    raise SystemExit(main())
