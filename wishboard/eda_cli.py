"""嘉立创EDA CLI 封装：会话生命周期 + 统一信封解析 + 落盘/画布屏障。

设计要点（与 SKILL.md 的硬性要求对齐）：
- 一律使用探测到的绝对路径调用 lceda-pro，不假设 PATH；
- 每条命令都先看顶层 ok，再看 value；invoke 的 ok 只代表"代码跑过"；
- Source 写操作之后调用 waitForPersistReady（磁盘）或 waitForAllDocsConsistent（网表/DRC）；
- 会话用完必须 --destroy 关闭，user 会话绝不触碰。
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CANDIDATES = [
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"C:\Program Files (x86)\lceda-pro\lceda-pro.exe",
    r"C:\Program Files\easyeda-pro\easyeda-pro.exe",
    r"C:\Users\%USERNAME%\Apps\lceda-pro\lceda-pro.exe",
]


class EdaError(RuntimeError):
    pass


@dataclass
class Envelope:
    ok: bool
    value: Any
    error: dict[str, Any] | None
    logs: list
    duration_ms: int

    @staticmethod
    def parse(payload: str) -> "Envelope":
        payload = payload.strip()
        if not payload:
            raise EdaError("CLI 返回空输出")
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise EdaError(f"CLI 输出不是 JSON：{payload[:300]}") from exc
        return Envelope(
            ok=bool(data.get("ok")),
            value=data.get("value"),
            error=data.get("error"),
            logs=data.get("logs") or [],
            duration_ms=int(data.get("durationMs") or 0),
        )


def find_executable(explicit: str | None = None) -> str:
    for cand in [explicit, os.environ.get("WISHBOARD_LCEDA_EXE")] + CANDIDATES:
        if not cand:
            continue
        path = os.path.expandvars(cand)
        if os.path.isfile(path):
            return path
    raise EdaError(
        "未找到 lceda-pro / easyeda-pro 可执行文件；用 --lceda <path> 或环境变量 WISHBOARD_LCEDA_EXE 指定"
    )


class EdaCli:
    def __init__(self, executable: str | None = None, cwd: str | None = None, verbose: bool = False):
        self.exe = find_executable(executable)
        self.cwd = cwd or str(Path(self.exe).parent)
        self.verbose = verbose
        self._tmpdir = Path(tempfile.mkdtemp(prefix="wishboard-cli-"))

    # ---------- 基础调用 ----------
    def run(self, args: list[str], timeout: int = 180) -> Envelope:
        cmd = [self.exe] + args
        if self.verbose:
            print("[cli]", " ".join(cmd)[:400])
        proc = subprocess.run(
            cmd, cwd=self.cwd, capture_output=True, timeout=timeout, text=True, errors="replace"
        )
        out = (proc.stdout or "").strip()
        if not out and (proc.stderr or "").strip():
            raise EdaError(f"CLI 无 stdout，stderr：{proc.stderr.strip()[:400]}")
        env = Envelope.parse(out)
        if self.verbose and not env.ok:
            print("[cli:error]", json.dumps(env.error, ensure_ascii=False)[:400])
        return env

    def require(self, args: list[str], timeout: int = 180) -> Any:
        env = self.run(args, timeout=timeout)
        if not env.ok:
            raise EdaError(f"{' '.join(args[:2])} 失败：{json.dumps(env.error, ensure_ascii=False)}")
        return env.value

    # ---------- 环境 ----------
    def doctor(self) -> dict:
        return self.require(["doctor"])

    def ensure_bridge(self, timeout_s: int = 120, launch: bool = True) -> dict:
        """确保编辑器窗口在跑（bridge connected），必要时拉起客户端。"""
        info = self.doctor()
        if info.get("connected"):
            return info
        if launch:
            subprocess.Popen([self.exe], cwd=self.cwd, close_fds=True)
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            time.sleep(3)
            try:
                info = self.doctor()
            except EdaError:
                continue
            if info.get("connected"):
                return info
        raise EdaError(f"编辑器在 {timeout_s}s 内没有就绪（doctor={info}）")

    def mode(self) -> str:
        return (self.require(["mode", "query"]) or {}).get("mode", "")

    def sessions(self) -> list[dict]:
        return self.require(["session", "list"]) or []

    def close_all_cli_sessions(self) -> list[str]:
        """关掉本工具开出来的会话（origin=cli），user 会话一律不动。"""
        closed: list[str] = []
        try:
            slots = self.sessions()
        except EdaError:
            return closed
        for s in slots:
            if s.get("origin") != "cli":
                continue
            try:
                self.close(s["sessionId"])
                closed.append(s["sessionId"])
            except EdaError:
                continue
        return closed

    # ---------- 文档查询 ----------
    def doc_api(self, class_name: str, method_name: str | None = None) -> dict:
        args = ["doc", "api", "--class-name", class_name]
        if method_name:
            args += ["--method-name", method_name]
        return self.require(args) or {}

    def doc_format(self, class_name: str) -> dict:
        return self.require(["doc", "format", "--class-name", class_name]) or {}

    # ---------- 会话 ----------
    def open(self, project_path: str | None = None, headless: bool = True, retries: int = 3) -> dict:
        args = ["open", "--headless", "true" if headless else "false"]
        if project_path:
            args += ["--path", project_path.replace("\\", "/")]
        last: Exception | None = None
        for attempt in range(retries):
            try:
                return self.require(args, timeout=300)
            except EdaError as exc:
                last = exc
                if "BRIDGE_NOT_READY" not in str(exc):
                    raise
                time.sleep(5 * (attempt + 1))
        raise last if last else EdaError("open 失败")

    def close(self, session_id: str, destroy: bool = True) -> None:
        args = ["session", "close", "--session", str(session_id)]
        if destroy:
            args.append("--destroy")
        env = self.run(args, timeout=120)
        if not env.ok:
            raise EdaError(f"关闭会话失败：{json.dumps(env.error, ensure_ascii=False)}")

    # ---------- invoke ----------
    def invoke(
        self,
        session_id: str,
        code: str,
        args: dict[str, Any] | None = None,
        timeout_ms: int = 120000,
        fn: str = "run",
    ) -> Any:
        code_file = self._tmpdir / f"invoke_{int(time.time() * 1000)}.js"
        code_file.write_text(code, encoding="utf-8")
        cmd = [
            "invoke",
            "--session", str(session_id),
            "--code-file", str(code_file).replace("\\", "/"),
            "--fn", fn,
            "--timeout", str(timeout_ms),
        ]
        if args is not None:
            cmd += ["--args", json.dumps(args, ensure_ascii=False)]
        env = self.run(cmd, timeout=max(60, timeout_ms // 1000 + 60))
        if not env.ok:
            raise EdaError(f"invoke 失败：{json.dumps(env.error, ensure_ascii=False)}")
        return env.value

    def invoke_checked(self, session_id: str, code: str, args: dict[str, Any] | None = None,
                       timeout_ms: int = 120000) -> Any:
        """业务层校验：value.ok 必须为真，否则抛出编辑器返回的错误。"""
        value = self.invoke(session_id, code, args=args, timeout_ms=timeout_ms)
        if isinstance(value, dict) and value.get("ok") is False:
            raise EdaError(f"业务失败：{json.dumps(value.get('error'), ensure_ascii=False)}")
        return value
