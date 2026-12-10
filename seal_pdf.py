#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量给 PDF 加盖电子骑缝章（核心库 + 命令行）。

原理：把印章图片沿水平方向均分成 N 条（N = 该组页数），第 i 页在页边
贴第 i 条，所有页的印章位置/大小完全一致。翻页（或扇开打印稿）时，
各页的窄条拼合成完整印章。

命令行用法：
    python seal_pdf.py 合同1.pdf 合同2.pdf -s 公章.png
    python seal_pdf.py D:\\合同 -s 公章.png --size 40 --pos 0.35
    python seal_pdf.py 标书.pdf -s 公章.png --group 20 --side left --reverse
"""

import argparse
import io
import sys
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from PIL import Image

MM = 72.0 / 25.4  # 1 毫米 = 2.8346 pt


@dataclass
class SealSettings:
    side: str = "right"      # right / left
    size: float = 40.0       # 印章直径（mm）
    margin: float = 0.0      # 距页边（mm）
    pos: float = 0.5         # 垂直位置 0~1
    group: int = 0           # 每 N 页一组，0 = 整份
    reverse: bool = False    # 反转分条顺序
    opacity: float = 1.0     # 不透明度
    suffix: str = "_骑缝章"


def collect_pdfs(items):
    files = []
    for item in items:
        p = Path(item)
        if p.is_dir():
            files.extend(sorted(x for x in p.iterdir()
                                if x.is_file() and x.suffix.lower() == ".pdf"))
        elif p.is_file():
            files.append(p)
        else:
            matches = sorted(x for x in Path(".").glob(item) if x.is_file())
            files.extend(matches)
    seen, uniq = set(), []
    for f in files:
        key = str(f.resolve()).lower()
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    return uniq


def load_seal(path, opacity=1.0):
    img = Image.open(path)
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    if opacity < 1.0:
        alpha = img.getchannel("A").point(lambda v: int(v * opacity))
        img.putalpha(alpha)
    return img


def page_groups(total, group):
    order = list(range(total))
    if group and group > 0:
        return [order[i:i + group] for i in range(0, total, group)]
    return [order]


def split_strips(img, n, reverse=False):
    """把印章横向切成 n 条，返回 PNG 字节列表。"""
    w, h = img.size
    if n > w:
        print(f"[警告] 页数 {n} 大于印章像素宽度 {w}，部分窄条会重叠。")
    edges = [round(i * w / n) for i in range(n + 1)]
    strips = []
    for i in range(n):
        a, b = edges[i], edges[i + 1]
        if b <= a:
            a, b = min(a, w - 1), min(a + 1, w)
        buf = io.BytesIO()
        img.crop((a, 0, b, h)).save(buf, format="PNG")
        strips.append(buf.getvalue())
    if reverse:
        strips.reverse()
    return strips


def get_strips(seal_img, n, reverse=False, cache=None):
    key = (id(seal_img), n, reverse)
    if cache is not None and key in cache:
        return cache[key]
    strips = split_strips(seal_img, n, reverse)
    if cache is not None:
        cache[key] = strips
    return strips


def place_strip(page, strip, cfg: SealSettings, n_strips, seal_img):
    """在单页的页边上贴第 i 条骑缝章。"""
    img_w, img_h = seal_img.size
    seal_h = cfg.size * MM
    seal_w = seal_h * img_w / img_h

    pr = page.rect
    top = pr.y0 + (pr.height - seal_h) * cfg.pos
    top = max(pr.y0, min(top, pr.y1 - seal_h))
    sw = seal_w / n_strips
    if cfg.side == "right":
        x_edge = pr.x1 - cfg.margin * MM
        rect = pymupdf.Rect(x_edge - sw, top, x_edge, top + seal_h)
    else:
        x_edge = pr.x0 + cfg.margin * MM
        rect = pymupdf.Rect(x_edge, top, x_edge + sw, top + seal_h)

    page.insert_image(rect, stream=strip, overlay=True)


def stamp_document(doc, seal_img, cfg: SealSettings, cache=None,
                   progress=None, should_stop=None):
    """给已打开的文档所有页盖章；返回实际处理的页数。"""
    total = doc.page_count
    done = 0
    for group in page_groups(total, cfg.group):
        n = len(group)
        strips = get_strips(seal_img, n, cfg.reverse, cache)
        for idx, pno in enumerate(group):
            if should_stop and should_stop():
                return done
            place_strip(doc[pno], strips[idx], cfg, n, seal_img)
            done += 1
            if progress:
                progress(done, total)
    return done


def stamp_single_page(doc, pno, seal_img, cfg: SealSettings, cache=None):
    """只给某一页盖章，用于界面预览。"""
    for group in page_groups(doc.page_count, cfg.group):
        if pno in group:
            n = len(group)
            idx = group.index(pno)
            strips = get_strips(seal_img, n, cfg.reverse, cache)
            place_strip(doc[pno], strips[idx], cfg, n, seal_img)
            return


def stamp_pdf(pdf_path, seal_img, cfg: SealSettings, outdir, cache=None,
              progress=None, should_stop=None):
    """处理单个 PDF，成功返回输出路径，被取消返回 None。"""
    doc = pymupdf.open(pdf_path)
    try:
        if doc.needs_pass:
            raise RuntimeError("文件有密码，无法处理")
        done = stamp_document(doc, seal_img, cfg, cache, progress, should_stop)
        if done < doc.page_count:
            return None
        outdir = Path(outdir)
        outdir.mkdir(parents=True, exist_ok=True)
        out = outdir / f"{Path(pdf_path).stem}{cfg.suffix}.pdf"
        if out.resolve() == Path(pdf_path).resolve():
            out = outdir / f"{Path(pdf_path).stem}{cfg.suffix}_1.pdf"
        doc.save(out, garbage=4, deflate=True)
        return out
    finally:
        doc.close()


def main():
    ap = argparse.ArgumentParser(
        description="批量给 PDF 加盖电子骑缝章（按页数均分印章，逐页贴页边）")
    ap.add_argument("pdf", nargs="+", help="PDF 文件、文件夹或通配符")
    ap.add_argument("-s", "--seal", required=True, help="印章图片（推荐透明 PNG）")
    ap.add_argument("-o", "--outdir", help="输出目录（默认与源文件同目录）")
    ap.add_argument("--side", choices=["right", "left"], default="right")
    ap.add_argument("--size", type=float, default=40, help="印章直径（mm），默认 40")
    ap.add_argument("--margin", type=float, default=0, help="距页边（mm），默认 0")
    ap.add_argument("--pos", type=float, default=0.5, help="垂直位置 0~1，默认 0.5")
    ap.add_argument("--group", type=int, default=0,
                    help="每多少页为一组（0=整份文件一组）")
    ap.add_argument("--reverse", action="store_true", help="反转印章分条顺序")
    ap.add_argument("--opacity", type=float, default=1.0, help="不透明度 0~1")
    ap.add_argument("--suffix", default="_骑缝章", help="输出文件名后缀")
    args = ap.parse_args()

    cfg = SealSettings(side=args.side, size=args.size, margin=args.margin,
                       pos=args.pos, group=args.group, reverse=args.reverse,
                       opacity=max(0.0, min(1.0, args.opacity)),
                       suffix=args.suffix)

    pdfs = collect_pdfs(args.pdf)
    if not pdfs:
        sys.exit("没有找到可处理的 PDF。")

    seal_img = load_seal(args.seal, cfg.opacity)
    base_out = Path(args.outdir) if args.outdir else None

    ok = 0
    for pdf in pdfs:
        outdir = base_out if base_out else pdf.parent
        try:
            out = stamp_pdf(pdf, seal_img, cfg, outdir,
                            progress=lambda d, t: print(f"\r  {d}/{t} 页", end=""))
            print()
            if out:
                print(f"[完成] {pdf.name} -> {out}")
                ok += 1
            else:
                print(f"[取消] {pdf.name}")
        except Exception as e:
            print(f"[失败] {pdf.name}: {e}")

    print(f"\n共处理 {ok}/{len(pdfs)} 份。")


if __name__ == "__main__":
    main()
