#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把网页版核心（Node 测试生成的 .tmp/pwa-test/out_*.pdf）与 Python 版
seal_pdf.py 的输出逐页渲染对比，确认位置、旋转页、双面、分组、反转分条一致。

用法：先运行 node --test tests/pwa_core.test.mjs，再运行本脚本。
"""
import sys
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import seal_pdf  # noqa: E402

OUT = ROOT / ".tmp" / "pwa-test"
SEAL = ROOT / "tests" / "fixtures" / "seal.png"

CASES = {
    "A": dict(side="right", size=40, margin=0, pos=0.5, group=0),
    "B": dict(side="left", size=35, margin=5, pos=0.35, group=2,
              reverse=True, duplex=True),
    "C": dict(side="right", size=40, margin=2, pos=0.5, pages="1-3,5",
              duplex=True),
    "D": dict(),  # 单页签章/签名，见 D_PLACEMENTS
}
# 与 tests/pwa_core.test.mjs 中 D 的 placements 保持一致
D_PLACEMENTS = [
    (0, 0.3, 0.3, 40),
    (0, 0.7, 0.65, 25),
    (1, 0.5, 0.5, 50),
    (2, 0.7, 0.7, 30),
    (3, 0.2, 0.8, 45),
]


def render(path, pno):
    doc = pymupdf.open(path)
    try:
        pix = doc[pno].get_pixmap(dpi=72, alpha=False)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    finally:
        doc.close()


def page_count(path):
    doc = pymupdf.open(path)
    try:
        return doc.page_count
    finally:
        doc.close()


def main():
    if not (OUT / "out_A.pdf").exists():
        sys.exit("缺少样例：请先运行 node --test tests/pwa_core.test.mjs")
    seal = Image.open(SEAL).convert("RGBA")
    ref_dir = OUT / "ref"
    ref_dir.mkdir(exist_ok=True)
    failed = False
    for key, kw in CASES.items():
        if key == "D":
            placements = [
                seal_pdf.Placement(image=seal, page=p, x=x, y=y, width=w)
                for p, x, y, w in D_PLACEMENTS
            ]
            ref = seal_pdf.stamp_pdf(
                OUT / "src_D.pdf", None,
                seal_pdf.SealSettings(suffix="_D", placements=placements),
                ref_dir, index=1, seal_name="")
        else:
            ref = seal_pdf.stamp_pdf(OUT / f"src_{key}.pdf", seal,
                                     seal_pdf.SealSettings(**kw), ref_dir,
                                     index=1, seal_name="seal")
        js_out = OUT / f"out_{key}.pdf"
        if page_count(js_out) != page_count(ref):
            print(f"[FAIL] {key}: 页数不同")
            failed = True
            continue
        for pno in range(page_count(ref)):
            a = render(js_out, pno)
            b = render(ref, pno)
            if a.size != b.size:
                print(f"[FAIL] {key} p{pno + 1}: 页面尺寸不同 {a.size} != {b.size}")
                failed = True
                continue
            mask = ImageChops.difference(a, b).convert("L").point(
                lambda v: 255 if v > 40 else 0)
            changed = mask.histogram()[255]
            frac = changed / (a.width * a.height)
            ok = frac <= 0.002
            print(f"[{'ok' if ok else 'FAIL'}] {key} p{pno + 1}: "
                  f"与 Python 版差异像素 {frac:.5%}")
            if not ok:
                failed = True
    if failed:
        sys.exit(1)
    print("网页版与 Python 版渲染结果一致")


if __name__ == "__main__":
    main()
