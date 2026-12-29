# -*- coding: utf-8 -*-
"""GUI 冒烟测试：生成匿名示例 PDF 与印章，启动客户端自检，确认能生成截图和盖章 PDF。

运行：
    python tests/gui_smoke.py          # 测试源码版 seal_gui.py
    python tests/gui_smoke.py --exe    # 测试已打包的 dist/onedir 安装版 exe
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf
from PIL import Image, ImageDraw


def make_demo(folder):
    doc = pymupdf.open()
    for i in range(3):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"GUI smoke test page {i + 1}", fontsize=16)
    doc.save(folder / "smoke.pdf")
    doc.close()

    img = Image.new("RGBA", (240, 240), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((12, 12, 228, 228), outline=(200, 30, 30, 255), width=14)
    draw.line((120, 60, 120, 180), fill=(200, 30, 30, 255), width=10)
    img.save(folder / "seal.png")


def find_exe():
    base = ROOT / "dist" / "onedir"
    for p in sorted(base.glob("*/*.exe")):
        if p.name.lower().startswith("unins"):
            continue
        return p
    return None


def main():
    use_exe = "--exe" in sys.argv
    if use_exe:
        exe = find_exe()
        if exe is None:
            sys.exit("未找到 dist/onedir 下的 exe，请先执行 python build.py onedir")
        cmd = [str(exe)]
        label = f"exe: {exe.name}"
    else:
        cmd = [sys.executable, str(ROOT / "seal_gui.py")]
        label = "source: seal_gui.py"

    with tempfile.TemporaryDirectory(prefix="seal_gui_smoke_") as tmp:
        folder = Path(tmp)
        make_demo(folder)
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        r = subprocess.run(cmd + ["--self-test", str(folder)],
                           cwd=str(ROOT), env=env, timeout=180)
        if r.returncode != 0:
            sys.exit(f"GUI 冒烟失败（{label}）：退出码 {r.returncode}")
        shot = folder / "gui.png"
        if not shot.is_file() or shot.stat().st_size < 5000:
            sys.exit(f"GUI 冒烟失败（{label}）：未生成界面截图")
        outs = sorted((folder / "out_gui").glob("*.pdf"))
        if not outs:
            sys.exit(f"GUI 冒烟失败（{label}）：未生成盖章 PDF")
        doc = pymupdf.open(outs[0])
        try:
            pages = doc.page_count
            images = sum(len(doc[i].get_images()) for i in range(pages))
        finally:
            doc.close()
        if pages != 3 or images < 4:  # 3 条骑缝章 + 1 枚单页签章
            sys.exit(f"GUI 冒烟失败（{label}）：输出异常 "
                     f"pages={pages} images={images}")
        print(f"GUI 冒烟通过（{label}）：{outs[0].name}, {pages} 页, "
              f"截图 {shot.stat().st_size} 字节")


if __name__ == "__main__":
    main()
