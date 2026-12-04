"""生成演示视频：幻灯片 + 中文旁白（Windows SAPI）+ ffmpeg 合成。

产物：docs/video/wishboard-demo.mp4（约 3 分钟，1280x720，H.264 + AAC）

依赖：
  * ffmpeg：tools/ffmpeg/package/ffmpeg.exe（由 npm 镜像的 @ffmpeg-installer 提供）
  * 中文语音：Microsoft Huihui Desktop（Windows 自带 zh-CN）
  * 字体：C:/Windows/Fonts/msyh.ttc

用法：python tools/make_demo_video.py
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1280, 720
BG = (15, 23, 42)
CARD = (30, 41, 59)
FG = (226, 232, 240)
DIM = (148, 163, 184)
ACCENT = (34, 211, 238)
WARN = (251, 191, 36)

FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
SLIDES_DIR = ROOT / "docs" / "video" / "slides"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold and Path(FONT_BOLD).exists() else FONT
    return ImageFont.truetype(path, size)


def wrap(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if draw.textlength(cur + ch, font=f) > max_w:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


SLIDES = [
    {
        "kind": "title",
        "title": "许愿板 WishBoard",
        "sub": "许愿式硬件开发 Agent · 一句话 → 可复验的嘉立创EDA 工程",
        "tag": "#嘉立创EDA AI生态热身赛   |   AI Agent 赛道",
        "narration": "这是一块电路板，从一句话开始。许愿板，把中文需求变成嘉立创EDA里可编辑、可复验的工程。"
                     "参赛话题：嘉立创EDA AI生态热身赛。",
    },
    {
        "kind": "bullets",
        "title": "问题：从一句话到能投产，隔着两周重复劳动",
        "bullets": [
            "拆指标、选型、算参数、画图、导网表、核 BOM、跑 ERC/DRC",
            "需求一变（加按键、改灯数、缺货），此前工作常常推倒重来",
            "谈定的接口 / 封装 / 成本，没有任何机制保证不被悄悄改掉",
        ],
        "narration": "硬件立项的头两周，时间大多不在设计，而在拆指标、选型、算参数、画图、导网表、核BOM。"
                     "更麻烦的是需求一变，之前谈定的接口、封装、成本，没有任何机制保证不被悄悄改掉。",
    },
    {
        "kind": "flow",
        "title": "五步流水线，每步都能单独复跑",
        "steps": ["一句中文 → Spec", "Spec → 电路 IR", "IR → .eprj3 工程", "网表逐引脚复验", "变更 → 增量改版"],
        "narration": "许愿板把这条链路做成五步。一句中文先变成结构化指标，再变成电路中间表示；"
                     "然后通过嘉立创EDA命令行，把器件和连线真正写进工程；导出网表逐引脚复验；最后把变更做成增量改版。",
    },
    {
        "kind": "code",
        "title": "真实接入：全部走 lceda-pro CLI（4.1.123）",
        "lines": [
            "dmt_Project.createProject + waitForReady      建工程",
            "lib_Device.search(\"0603WAF1002T5E\") → C25804  型号精确命中",
            "sch_SourcePrimitiveComponent.add              放置器件",
            "sch_SourcePin.getGeometry                     回读真实引脚几何",
            "sch_SourcePrimitiveWire.add                   引脚引出线 + 网络名",
            "sch_SourcePin.setNoConnect                    未用引脚显式标注",
            "waitForPersistReady / waitForAllDocsConsistent 两道屏障",
            "sch_Netlist.getNetlist                        导出网表供复验",
        ],
        "note": "命令与 API 一律运行时用 --help / doc api 现场发现，不写死签名",
        "narration": "接入不是截图，是命令。建工程用 createProject；放器件用 Source API；连完等落盘；"
                     "读网表前等画布一致。所有命令都在运行时用 help 和 doc 查，不靠记忆。",
    },
    {
        "kind": "result",
        "title": "案例一：一句话生成（Type-C 充电 + 锂电 555 呼吸灯）",
        "image": "docs/images/case1-schematic.png",
        "facts": [
            "21 器件 / 16 网络 / 63 条带网络名引出线 / 7 个 No-Connect",
            "DRC = true   逐引脚复验 5/5 通过",
            "BOM ¥2.588（上限 ¥15）",
        ],
        "narration": "第一句需求：锂电池供电的五百五十五呼吸灯，要能Type-C充电。生成二十一个器件、十六条网络、"
                     "六十三条带网络名的连线、七个显式的不连接。逐引脚复验五项全过，BOM 两块五八八元。",
    },
    {
        "kind": "result",
        "title": "案例二：需求变更 → 增量改版（不是重画）",
        "image": "docs/images/case2-schematic.png",
        "facts": [
            "新增 6 器件（R9 R10 R11 D4 D5 SW2），删除 0",
            "只替换 1 条导线：U2 RESET 由 V_SW 改接 N_RESET",
            "锁定项 J1 / BT1 / U1 / 成本上限：零变更",
            "BOM +¥0.142；复验 5/5 通过",
        ],
        "narration": "第二句：再加一个按键，灯改成三颗。这不是重画，是改版。新增六个器件，删除零个，只替换了一条导线。"
                     "锁定的接口、充电芯片和成本上限，一个都没动。",
    },
    {
        "kind": "result",
        "title": "案例三：异常注入（缺货 / 不可行要求）",
        "image": None,
        "facts": [
            "3a TP4056 缺货 → 自动选同封装替代 TP4056_C17702041，复验 5/5",
            "3b 要求换成库里不存在的 SOT-23 封装 → 明确报错退出",
            "3b 原工程目录哈希 97c6e756… 前后一致：一个字节都没改",
        ],
        "narration": "异常也要能处理。充电芯片缺货，自动选同封装的替代料，复验照样通过。"
                     "要求换成库里不存在的封装，直接报错退出，原工程哈希前后一致，一个字节都没动。",
    },
    {
        "kind": "bullets",
        "title": "凭什么说它是对的：复验是硬闸门",
        "bullets": [
            "器件一致｜逐引脚网络一致｜电源地网络齐全｜网络引脚数一致｜BOM 成本达标",
            "网表解析成 {位号.引脚号: 网络}，与设计意图逐条比对，一条不符即 FAIL",
            "「网络引脚数」能抓出「看起来连了、其实只连一半」这类隐蔽错误",
            "DRC 结果随每次生成落盘：runs/<case>/drc.json",
        ],
        "narration": "凭什么说它是对的。复验把网表解析成每个引脚落在哪个网络，跟设计意图逐条比对。"
                     "器件、逐引脚、电源网络、引脚数量、成本，任何一项不过就是失败。",
    },
    {
        "kind": "bullets",
        "title": "验收表：目标 / 标准 / 实测 / 证据，逐项可查",
        "bullets": [
            "已达成：需求解析、选型命中、可编辑工程、BOM/网表复验、约束锁与增量改版、异常处理、三案例脚本",
            "部分达成：PCB 导入变更 + 自动布局（27 器件 / 19 网络，自动布线未打通：缺闭合板框）",
            "未达成（如实写明）：厂商模型直连实测（需 API Key），适配层自测 4/4 通过",
        ],
        "narration": "验收表里逐项写了目标、标准、实测结果和证据路径。PCB 已经能把器件和网络导入并自动布局；"
                     "自动布线还没打通，因为布线引擎要求板框闭合就绪，这一点照实写。",
    },
    {
        "kind": "end",
        "title": "能复验，才叫完成",
        "sub": "wishboard · 中文 README · 目标验收表 · 三个可运行案例",
        "tag": "#嘉立创EDA AI生态热身赛",
        "narration": "能复验，才叫完成。仓库和演示视频都带话题：嘉立创EDA AI生态热身赛。",
    },
]


def render(slide: dict, idx: int, out: Path) -> Path:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 6], fill=ACCENT)

    kind = slide["kind"]
    if kind in ("title", "end"):
        f1 = font(58, bold=True)
        for i, line in enumerate(wrap(d, slide["title"], f1, W - 160)):
            d.text((80, 220 + i * 74), line, font=f1, fill=FG)
        f2 = font(26)
        for i, line in enumerate(wrap(d, slide["sub"], f2, W - 160)):
            d.text((80, 220 + len(wrap(d, slide['title'], f1, W-160)) * 74 + 20 + i * 40), line, font=f2, fill=DIM)
        f3 = font(24, bold=True)
        d.text((80, H - 96), slide["tag"], font=f3, fill=ACCENT)
    else:
        f1 = font(34, bold=True)
        for i, line in enumerate(wrap(d, slide["title"], f1, W - 160)):
            d.text((80, 56 + i * 46), line, font=f1, fill=FG)
        d.line([80, 56 + len(wrap(d, slide['title'], f1, W-160)) * 46 + 12, W - 80,
                56 + len(wrap(d, slide['title'], f1, W-160)) * 46 + 12], fill=(51, 65, 85), width=2)

        if kind == "bullets":
            f = font(25)
            y = 170
            for b in slide["bullets"]:
                d.ellipse([84, y + 12, 96, y + 24], fill=ACCENT)
                for j, line in enumerate(wrap(d, b, f, W - 240)):
                    d.text((112, y + j * 36), line, font=f, fill=FG)
                y += 36 * len(wrap(d, b, f, W - 240)) + 18
        elif kind == "flow":
            f = font(23, bold=True)
            x, y = 80, 230
            for i, s in enumerate(slide["steps"]):
                box_w = d.textlength(s, font=f) + 48
                d.rounded_rectangle([x, y, x + box_w, y + 76], 12, fill=CARD, outline=ACCENT, width=2)
                d.text((x + 24, y + 24), s, font=f, fill=FG)
                x += box_w + 34
                if x > W - 220:
                    x, y = 80, y + 116
        elif kind == "code":
            f = font(19)
            y = 150
            for line in slide["lines"]:
                d.text((84, y), line, font=f, fill=(203, 213, 225))
                y += 34
            f3 = font(19, bold=True)
            d.text((84, y + 16), slide["note"], font=f3, fill=WARN)
        elif kind == "result":
            f = font(23)
            y = 150
            for b in slide["facts"]:
                d.ellipse([84, y + 10, 94, y + 20], fill=ACCENT)
                for j, line in enumerate(wrap(d, b, f, 640)):
                    d.text((108, y + j * 32), line, font=f, fill=FG)
                y += 32 * len(wrap(d, b, f, 640)) + 14
            img_path = ROOT / slide["image"] if slide.get("image") else None
            if img_path and img_path.exists():
                shot = Image.open(img_path).convert("RGB")
                box = (0, 90, shot.width, min(shot.height, 1010))
                shot = shot.crop(box)
                shot.thumbnail((520, 380))
                img.paste(shot, (W - shot.width - 70, 170))
                d.rectangle([W - shot.width - 72, 168, W - 68, 170 + shot.height + 2], outline=(51, 65, 85), width=2)

    d.text((80, H - 40), f"wishboard · {idx + 1}/{len(SLIDES)}", font=font(16), fill=(100, 116, 139))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def tts(text: str, out_wav: Path, voice: str = "Microsoft Huihui Desktop") -> bool:
    script = f"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('{voice}')
$s.Rate = 0
$s.SetOutputToWaveFile('{str(out_wav).replace(chr(92), '/')}')
$s.Speak('''{text}''')
$s.Dispose()
"""
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                              capture_output=True, text=True, timeout=120)
        return out_wav.exists() and proc.returncode == 0
    except Exception as exc:  # noqa: BLE001
        print("  TTS 失败：", exc)
        return False


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as fh:
        return fh.getnframes() / float(fh.getframerate())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/video/wishboard-demo.mp4")
    ap.add_argument("--ffmpeg", default=str(ROOT.parent / "tools" / "ffmpeg" / "package" / "ffmpeg.exe"))
    ap.add_argument("--no-voice", action="store_true")
    args = ap.parse_args()

    ffmpeg = Path(args.ffmpeg)
    if not ffmpeg.exists():
        print(f"找不到 ffmpeg：{ffmpeg}")
        return 2

    work = Path(tempfile.mkdtemp(prefix="wishboard-video-"))
    if SLIDES_DIR.exists():
        shutil.rmtree(SLIDES_DIR)
    SLIDES_DIR.mkdir(parents=True, exist_ok=True)

    entries = []
    for idx, slide in enumerate(SLIDES):
        png = render(slide, idx, SLIDES_DIR / f"slide{idx:02d}.png")
        wav = work / f"voice{idx:02d}.wav"
        if args.no_voice or not tts(slide["narration"], wav):
            dur = 9.0
            audio = None
        else:
            dur = wav_seconds(wav) + 0.9
            audio = wav
        entries.append({"png": png, "wav": audio, "dur": round(dur, 2)})
        print(f"  第 {idx + 1} 张：{dur:.1f}s  {slide['title'][:28]}")

    # 视频：concat demuxer + 30fps
    list_file = work / "concat.txt"
    with open(list_file, "w", encoding="utf-8") as fh:
        for e in entries:
            fh.write(f"file '{e['png'].as_posix()}'\nduration {e['dur']}\n")
        fh.write(f"file '{entries[-1]['png'].as_posix()}'\n")

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    inputs = ["-f", "concat", "-safe", "0", "-i", str(list_file)]
    outputs = ["-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "23"]

    if all(e["wav"] for e in entries):
        alist = work / "audio.txt"
        with open(alist, "w", encoding="utf-8") as fh:
            for e in entries:
                fh.write(f"file '{e['wav'].as_posix()}'\nduration {e['dur']}\n")
            fh.write(f"file '{entries[-1]['wav'].as_posix()}'\n")
        inputs += ["-f", "concat", "-safe", "0", "-i", str(alist)]
        outputs += ["-c:a", "aac", "-b:a", "128k", "-shortest"]

    cmd = [str(ffmpeg), "-y"] + inputs + outputs + [str(out)]

    print("  合成中…")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(proc.stderr[-1500:])
        return 3
    total = sum(e["dur"] for e in entries)
    print(f"\n完成：{out}  时长约 {int(total) // 60}分{int(total) % 60}秒")
    print(f"幻灯片：{SLIDES_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
