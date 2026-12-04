"""取一次 DeepSeek 响应里的服务端模型标识，用于在验证记录里注明版本。"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, ".")
from wishboard import llm

key = os.environ.get("WISHBOARD_KEY_DEEPSEEK") or os.environ.get("WISHBOARD_MODEL_KEY")
if not key:
    print("no key")
    raise SystemExit(2)

payload = {
    "model": "deepseek-chat",
    "temperature": 0,
    "response_format": {"type": "json_object"},
    "messages": [{"role": "user", "content": 'reply with a json object {"ok": true}'}],
}
data = llm._post("https://api.deepseek.com/v1/chat/completions", payload, key)
print(json.dumps({
    "servedModel": data.get("model"),
    "responseId": data.get("id"),
    "finishReason": (data.get("choices") or [{}])[0].get("finish_reason"),
    "usage": data.get("usage"),
}, ensure_ascii=False))
