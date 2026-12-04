"""WishBoard 命令行：把"许愿 → IR → 工程 → 改版 → 复验"拆成可单独复跑的子命令。

示例：
  python -m wishboard wish "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。"
  python -m wishboard design --spec runs/demo/spec.json --out runs/demo
  python -m wishboard gen --ir runs/demo/ir.json --out runs/demo
  python -m wishboard verify --ir runs/demo/ir.json --netlist runs/demo/netlist.json
  python -m wishboard library sync --catalog catalog/parts.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .bom import Catalog, catalog_path
from .design import build
from .eda_cli import EdaCli
from .generator import Generator
from .ir import Board
from .library import LibraryCache, Resolver
from .spec import Spec, parse_llm, parse_rules
from .util import read_json, write_json
from .verify import render_markdown, verify_board


def _catalog(args) -> Catalog:
    return Catalog.load(catalog_path(getattr(args, "catalog", None)))


def cmd_wish(args) -> int:
    spec = parse_rules(args.text)
    if args.model:
        from .llm import call_model

        spec = parse_llm(args.text, lambda w: call_model(args.model, w))
    out = Path(args.out or "runs/demo")
    write_json(out / "spec.json", spec.to_dict())
    print(json.dumps(spec.to_dict(), ensure_ascii=False, indent=1))
    if spec.open_questions:
        print("待确认：", "；".join(spec.open_questions))
    return 0


def cmd_design(args) -> int:
    spec = Spec.from_dict(read_json(args.spec))
    cat = _catalog(args)
    board = build(spec, cat)
    issues = board.validate()
    out = Path(args.out or Path(args.spec).parent)
    write_json(out / "ir.json", board.to_dict())
    print(f"器件 {len(board.components)} / 网络 {len(board.nets)} / 问题 {len(issues)}")
    for i in issues:
        print(f"  {i.level} {i.code} {i.message}")
    return 0 if not board.errors() else 2


def cmd_gen(args) -> int:
    board = Board.from_dict(read_json(args.ir))
    cat = _catalog(args)
    out = Path(args.out or Path(args.ir).parent)
    cli = EdaCli(executable=args.lceda)
    gen = Generator(cli, Path(".").resolve(), cat)
    res = gen.generate(board, out, project_slug=args.project_slug, fresh=not args.incremental)
    cost = cat.cost(board)
    report = verify_board(board, out / "netlist.json", cost_total=cost["total_cny"])
    (out / "report.md").write_text(render_markdown(report, f"{board.title} 复验"), encoding="utf-8")
    write_json(out / "report.json", report)
    print(f"工程：{res.project_path}")
    print(f"导线 {res.wires} / 电源符号 {res.flags} / No-Connect {res.noconnects}")
    print(f"复验：{report['passed']}/{report['total']} -> {'PASS' if report['ok'] else 'FAIL'}")
    return 0 if report["ok"] else 2


def cmd_verify(args) -> int:
    board = Board.from_dict(read_json(args.ir))
    cat = _catalog(args)
    report = verify_board(board, args.netlist, cost_total=cat.cost(board)["total_cny"])
    text = render_markdown(report, f"{board.title} 复验")
    print(text)
    if args.report:
        Path(args.report).write_text(text, encoding="utf-8")
    return 0 if report["ok"] else 2


def cmd_library_sync(args) -> int:
    cat = _catalog(args)
    cache = LibraryCache.load(Path(__file__).resolve().parent.parent / "catalog" / "library.cache.json")
    cli = EdaCli(executable=args.lceda)
    cli.ensure_bridge()
    info = cli.open(headless=True)
    sid = str(info["sessionId"])
    try:
        resolver = Resolver(cli, sid, cache)
        mpns = [p.mpn for p in cat.parts.values()]
        report = resolver.sync(mpns)
        from .util import now_iso

        cache.save(now_iso())
        print(json.dumps({"libraryUuid": report["libraryUuid"], "missing": report["missing"],
                          "inexact": report["inexact"][:5]}, ensure_ascii=False, indent=1))
        return 0 if not report["missing"] else 2
    finally:
        try:
            cli.close(sid)
        except Exception:  # noqa: BLE001
            pass


def cmd_cases(args) -> int:
    import subprocess

    scripts = ["tools/run_case1.py", "tools/run_case2.py", "tools/run_case3.py"]
    for script in scripts:
        print(f"\n===== {script} =====")
        proc = subprocess.run([sys.executable, script], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        print(proc.stdout.strip())
        if proc.returncode != 0:
            print(proc.stderr.strip()[-800:])
            return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="wishboard", description="许愿式硬件开发 Agent")
    p.add_argument("--lceda", help="lceda-pro 可执行文件路径")
    p.add_argument("--catalog", help="器件目录路径")
    sub = p.add_subparsers(dest="command", required=True)

    w = sub.add_parser("wish", help="把一句中文许愿解析成结构化 Spec")
    w.add_argument("text")
    w.add_argument("--out")
    w.add_argument("--model", help="用模型解析（OpenAI 兼容接口，如 deepseek-chat）")
    w.set_defaults(func=cmd_wish)

    d = sub.add_parser("design", help="Spec → 电路 IR")
    d.add_argument("--spec", required=True)
    d.add_argument("--out")
    d.set_defaults(func=cmd_design)

    g = sub.add_parser("gen", help="IR → 嘉立创EDA 工程 + 网表 + BOM + 复验")
    g.add_argument("--ir", required=True)
    g.add_argument("--out")
    g.add_argument("--project-slug")
    g.add_argument("--incremental", action="store_true", help="在既有工程上增量写入")
    g.set_defaults(func=cmd_gen)

    v = sub.add_parser("verify", help="用网表复验 IR")
    v.add_argument("--ir", required=True)
    v.add_argument("--netlist", required=True)
    v.add_argument("--report")
    v.set_defaults(func=cmd_verify)

    lib = sub.add_parser("library", help="库器件缓存")
    lib_sub = lib.add_subparsers(dest="lib_command", required=True)
    sync = lib_sub.add_parser("sync", help="从编辑器内置库刷新型号→器件缓存")
    sync.set_defaults(func=cmd_library_sync)

    c = sub.add_parser("cases", help="跑全部测试案例")
    c.set_defaults(func=cmd_cases)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
