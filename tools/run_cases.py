"""一次跑完全部案例：每个案例前重启编辑器，保证桥接干净、结果可复现。

用法：python tools/run_cases.py [case1 case2 ...]
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")

CASES = {
    "case1": "tools/run_case1.py",
    "case2": "tools/run_case2.py",
    "case3": "tools/run_case3.py",
}


def restart_editor() -> None:
    subprocess.run(["taskkill", "/F", "/IM", "lceda-pro.exe"], capture_output=True)
    time.sleep(4)


def main(argv: list[str]) -> int:
    names = argv or list(CASES)
    failed = []
    for name in names:
        script = CASES.get(name)
        if not script:
            print(f"未知案例 {name}")
            continue
        restart_editor()
        print(f"\n===== {name} =====", flush=True)
        proc = subprocess.run([sys.executable, script], cwd=".", capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        print(out)
        if proc.returncode != 0:
            print(err[-1500:])
            failed.append(name)
    restart_editor()
    print("\n总结：", "全部通过" if not failed else f"失败 {failed}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
