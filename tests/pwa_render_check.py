#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把网页版核心（Node 测试生成的 .tmp/pwa-test/out_*.pdf）与 Python 版
seal_pdf.py 的输出逐页渲染对比，确认位置、双面、分组、反转分条一致。

旋转页（/Rotate 90/180/270）单独按视觉位置校验：Python 版 insert_image
把旋转页当未旋转页面写坐标，旋转页结果本身不对，不能作为参照。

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
MM = 72.0 / 25.4

CASES = {
    "A": dict(side="right", size=40, margin=0, pos=0.5, group=0),
    "B": dict(side="left", size=35, margin=5, pos=0.35, group=2,
              reverse=True, duplex=True),
    "C": dict(side="right", size=40, margin=2, pos=0.5, pages="1-3,5",
              duplex=True),
}
# B 的旋转页：期望的视觉矩形（独立按配置文件推算）
B_ROT = {
    1: dict(rot=90, side="right", n=2),   # 第 2 页（0 起始 1）
    2: dict(rot=180, side="left", n=2),
    3: dict(rot=270, side="right", n=2),
}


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


def red_pixels(im):
    px = im.load()
    pts = []
    for y in range(im.height):
        for x in range(im.width):
            r, g, b = px[x, y]
            if r > 140 and r - g > 40 and r - b > 40:
                pts.append((x, y))
    return pts


def expected_rect(cfg, pno, n):
    W, H = 595.0, 842.0
    rot = B_ROT[pno]["rot"]
    Vw, Vh = (H, W) if rot in (90, 270) else (W, H)
    seal = cfg["size"] * MM
    sw = seal / n
    side = B_ROT[pno]["side"]
    if side == "right":
        vx = Vw - cfg["margin"] * MM - sw
    else:
        vx = cfg["margin"] * MM
    vy = max(0.0, min((Vh - seal) * cfg["pos"], Vh - seal))
    return vx, vy, vx + sw, vy + seal


def main():
    if not (OUT / "out_A.pdf").exists():
        sys.exit("缺少样例：请先运行 node --test tests/pwa_core.test.mjs")
    seal = Image.open(SEAL).convert("RGBA")
    ref_dir = OUT / "ref"
    ref_dir.mkdir(exist_ok=True)
    failed = False
    for key, kw in CASES.items():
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
            if key == "B" and pno in B_ROT:
                ex0, ey0, ex1, ey1 = expected_rect(kw, pno, B_ROT[pno]["n"])
                pts = red_pixels(a)
                if not pts:
                    print(f"[FAIL] {key} p{pno + 1}: 旋转页没有印章")
                    failed = True
                    continue
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                ecx, ecy = (ex0 + ex1) / 2, (ey0 + ey1) / 2
                outside = sum(1 for x, y in pts
                              if not (ex0 - 2 <= x <= ex1 + 2
                                      and ey0 - 2 <= y <= ey1 + 2))
                ok = abs(cx - ecx) <= 3 and abs(cy - ecy) <= 3 and outside == 0
                print(f"[{'ok' if ok else 'FAIL'}] {key} p{pno + 1} (rot "
                      f"{B_ROT[pno]['rot']}): 红像素中心 ({cx:.1f},{cy:.1f}) "
                      f"期望 ({ecx:.1f},{ecy:.1f})，越界 {outside}")
                if not ok:
                    failed = True
                continue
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
    print("网页版与 Python 版渲染结果一致（旋转页按视觉位置校验通过）")


if __name__ == "__main__":
    main()
