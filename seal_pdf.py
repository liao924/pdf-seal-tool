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
    python seal_pdf.py 合同.pdf -s 公章.png --pages "1-3,5" --duplex
"""

import argparse
import io
import math
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops, ImageDraw, ImageFont

MM = 72.0 / 25.4  # 1 毫米 = 2.8346 pt

# 印章标准红（仅保留红色模式下统一使用）
SEAL_RED = (186, 32, 27)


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
    template: str = ""       # 输出文件名模板，非空时优先于 suffix
                             # 占位符：{name} {date} {index} {seal}
    pages: str = ""          # 页码范围，如 "1-3,5,8-"；空 = 全部页
    duplex: bool = False     # 双面打印：偶数页自动贴到另一侧页边
    on_exists: str = "rename"  # 目标文件已存在：rename 自动重命名 /
                               # overwrite 覆盖 / skip 跳过
    placements: list = field(default_factory=list)  # 单页签章/签名（Placement）


@dataclass
class Placement:
    """单页签章 / 签名：把一张图按中心点贴到某一页的视觉坐标上。"""
    image: object = None      # PIL RGBA 图片
    page: int = 0             # 0 起始页号
    x: float = 0.5            # 中心点横向位置（占页面视觉宽度比例 0~1）
    y: float = 0.5            # 中心点纵向位置（占页面视觉高度比例 0~1）
    width: float = 40.0       # 宽（mm），高度按图片宽高比
    kind: str = "seal"        # 'seal' 印章 / 'sign' 签名（仅用于界面展示）


class SealSkipped(RuntimeError):
    """目标文件已存在且 on_exists=skip 时抛出，便于界面单独统计。"""


def collect_pdfs(items, recursive=False):
    files = []
    for item in items:
        p = Path(item)
        if p.is_dir():
            it = p.rglob("*") if recursive else p.iterdir()
            files.extend(sorted(x for x in it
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


def pdf_needs_password(pdf_path):
    """PDF 是否需要打开密码（不修改文件）。"""
    doc = pymupdf.open(pdf_path)
    try:
        return bool(doc.needs_pass)
    finally:
        doc.close()


def load_seal(path, opacity=1.0):
    img = Image.open(path)
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    if opacity < 1.0:
        alpha = img.getchannel("A").point(lambda v: int(v * opacity))
        img.putalpha(alpha)
    return img


def _ramp(value, low, high, out=255):
    """把 value 从 [low, high] 线性映射到 [0, out]，超界截断。"""
    if high <= low:
        return out if value >= high else 0
    return max(0, min(out, round((value - low) * out / (high - low))))


def has_transparency(img):
    """判断图像是否已经有明显透明区域。"""
    if img.mode != "RGBA":
        return False
    return img.getchannel("A").getextrema()[0] < 250


def remove_white_background(img, threshold=236, dark=200):
    """把接近白色的底变成透明，保留原有颜色；透明处叠加保持透明。

    threshold：灰度大于等于此值的像素视为背景；
    dark     ：灰度小于等于此值的像素完全保留。
    """
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    gray = img.convert("L")
    inv = ImageChops.invert(gray)
    a = inv.point(lambda v: _ramp(v, 255 - threshold, 255 - dark))
    a = ImageChops.multiply(a, img.getchannel("A"))
    out = img.copy()
    out.putalpha(a)
    return out


def keep_red_only(img, threshold=45):
    """只保留偏红的笔画（去掉黑字/灰底/阴影），并统一为标准印章红。

    依据像素的“红度” R - max(G, B) 生成透明度，值越大越不透明。
    """
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    r, g, b = img.split()[:3]
    mx = ImageChops.lighter(g, b)
    diff = ImageChops.subtract(r, mx)
    a = diff.point(lambda v: _ramp(v, 8, max(16, threshold * 2)))
    a = ImageChops.multiply(a, img.getchannel("A"))
    color = Image.new("RGB", img.size, SEAL_RED)
    out = color.convert("RGBA")
    out.putalpha(a)
    return out


def trim_seal(img, threshold=245):
    """裁掉印章四周的透明/近白空白，让印章内容充满画布（避免分条偏移）。"""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    w, h = img.size
    a = img.getchannel("A")
    bbox = a.getbbox()
    if bbox is None:  # 全透明，保持原样
        return img
    if bbox == (0, 0, w, h) and a.getextrema()[0] >= 250:
        # 完全不透明（白底），按近白区域找内容边界
        gray = img.convert("L")
        mask = gray.point(lambda v: 255 if v < threshold else 0)
        bbox = mask.getbbox()
    if not bbox or bbox == (0, 0, w, h):
        return img
    return img.crop(bbox)


_SEAL_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
)


def make_round_seal(name, subtitle="合同专用章", size=600, color=SEAL_RED,
                    font_path=None):
    """生成透明背景的圆形电子印章（RGBA）。

    name 为单位名称，沿上方圆弧逐字排列；subtitle 为下方横排文字（可留空）；
    size 为输出边长（像素）。生成的图片仅作素材参考，样式请按实际印章核对。
    """
    name = (name or "").strip()
    if not name:
        raise ValueError("单位名称不能为空")
    subtitle = (subtitle or "").strip()
    size = int(size)
    if size < 120:
        raise ValueError("印章尺寸至少 120 像素")
    if font_path is None:
        font_path = next((p for p in _SEAL_FONT_CANDIDATES
                          if Path(p).is_file()), None)

    def load_font(px):
        px = max(8, int(px))
        if font_path:
            try:
                return ImageFont.truetype(font_path, px)
            except Exception:
                pass
        try:
            return ImageFont.load_default(px)
        except Exception:
            return ImageFont.load_default()

    n = size * 2  # 2 倍超采样，缩小后边缘更平滑
    canvas = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    fill = tuple(color[:3]) + (255,)
    cx = cy = n / 2.0

    # 外圈圆环
    m = n * 0.05
    draw.ellipse((m, m, n - m, n - m), outline=fill,
                 width=max(2, int(n * 0.032)))

    # 五角星
    star_cy = cy - n * 0.06
    r_out = n * 0.175
    r_in = r_out * 0.382
    pts = []
    for i in range(10):
        r = r_out if i % 2 == 0 else r_in
        ang = math.radians(-90 + i * 36)
        pts.append((cx + r * math.cos(ang), star_cy + r * math.sin(ang)))
    draw.polygon(pts, fill=fill)

    # 单位名称：沿上方圆弧逐字旋转排布
    chars = list(name)
    span = min(236.0, max(72.0, 23.0 * len(chars)))
    radius = n * 0.34
    if len(chars) > 1:
        step = span / (len(chars) - 1)
        fpx = min(n * 0.112, math.radians(step) * radius * 0.94)
    else:
        step = 0.0
        fpx = n * 0.112
    fpx = max(10.0, fpx)
    name_font = load_font(fpx)
    stroke = max(1, int(fpx * 0.012))
    for i, ch in enumerate(chars):
        theta_deg = (-span / 2.0 + i * step) if len(chars) > 1 else 0.0
        theta = math.radians(theta_deg)
        x = cx + radius * math.sin(theta)
        y = cy - radius * math.cos(theta)
        tile = int(fpx * 1.9)
        timg = Image.new("RGBA", (tile, tile), (0, 0, 0, 0))
        ImageDraw.Draw(timg).text(
            (tile / 2, tile / 2), ch, font=name_font, fill=fill,
            anchor="mm", stroke_width=stroke, stroke_fill=fill)
        timg = timg.rotate(-theta_deg, resample=Image.BICUBIC, expand=True)
        canvas.alpha_composite(
            timg, (int(round(x - timg.width / 2)),
                   int(round(y - timg.height / 2))))

    # 下方横排文字（如 合同专用章）
    if subtitle:
        spx = n * 0.098
        max_w = n * 0.92
        while spx > n * 0.04:
            sfont = load_font(spx)
            try:
                w = draw.textlength(subtitle, font=sfont)
            except Exception:
                w = spx * len(subtitle)
            if w <= max_w:
                break
            spx -= max(1.0, n * 0.004)
        sfont = load_font(spx)
        draw.text((cx, cy + n * 0.33), subtitle, font=sfont, fill=fill,
                  anchor="mm", stroke_width=max(1, int(spx * 0.015)),
                  stroke_fill=fill)

    return canvas.resize((size, size), Image.LANCZOS)


# 可选的签名字体：(参数名, 显示名, 候选字体文件)
SIGN_FONTS = (
    ("xingkai", "行楷", (r"C:\Windows\Fonts\STXINGKA.TTF",)),
    ("xinwei", "新魏", (r"C:\Windows\Fonts\STXINWEI.TTF",)),
    ("shuti", "舒体", (r"C:\Windows\Fonts\FZSTK.TTF",)),
    ("kaiti", "楷体", (r"C:\Windows\Fonts\simkai.ttf",
                       r"C:\Windows\Fonts\STKAITI.TTF")),
    ("lishu", "隶书", (r"C:\Windows\Fonts\SIMLI.TTF",
                       r"C:\Windows\Fonts\STLITI.TTF")),
    ("fangsong", "仿宋", (r"C:\Windows\Fonts\simfang.ttf",)),
    ("youyuan", "幼圆", (r"C:\Windows\Fonts\SIMYOU.TTF",)),
)
_SIGN_FONT_CANDIDATES = tuple(
    p for _k, _l, ps in SIGN_FONTS for p in ps) + (
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
)


def available_sign_fonts():
    """返回本机可用的签名字体 [(key, label, path), ...]，按推荐顺序。"""
    out = []
    for key, label, paths in SIGN_FONTS:
        p = next((p for p in paths if Path(p).is_file()), None)
        if p:
            out.append((key, label, p))
    return out


def _resolve_sign_font(font=None, font_path=None):
    if font_path:
        return font_path
    if font:
        name = str(font).strip()
        for key, label, paths in SIGN_FONTS:
            if name.lower() == key or name == label:
                p = next((p for p in paths if Path(p).is_file()), None)
                if not p:
                    raise ValueError(f"字体「{label}」未安装，请换一种字体或指定字体文件")
                return p
        if Path(name).is_file():
            return name
        opts = "、".join(k for k, _l, _p in SIGN_FONTS)
        raise ValueError(f"未知签名字体：{font}（可选 {opts} 或字体文件路径）")
    return next((p for p in _SIGN_FONT_CANDIDATES if Path(p).is_file()), None)


def make_text_signature(name, font_path=None, size=220, color=(25, 25, 25),
                        font=None):
    """把姓名渲染成手写体（行楷/楷体等）透明背景签名图（RGBA）。
    font 可选 SIGN_FONTS 里的 key 或显示名，也可直接给字体文件路径。"""
    name = (name or "").strip()
    if not name:
        raise ValueError("签名内容不能为空")
    if len(name) > 20:
        raise ValueError("签名内容不能超过 20 个字")
    font_path = _resolve_sign_font(font, font_path)
    n = int(size)
    if font_path:
        font = ImageFont.truetype(font_path, n)
    else:
        try:
            font = ImageFont.load_default(n)
        except Exception:
            font = ImageFont.load_default()
    pad = max(8, n // 6)
    box = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox(
        (0, 0), name, font=font)
    w = max(1, box[2] - box[0]) + pad * 2
    h = max(1, box[3] - box[1]) + pad * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((pad - box[0], pad - box[1]), name, font=font,
                             fill=tuple(color[:3]) + (255,))
    return trim_seal(img)


def prepare_seal(img, mode="auto", threshold=236, trim=False):
    """按模式处理印章：auto 仅在原图不透明白底时去底；white 强制去白底；
    red 仅保留红色；none 原样返回。trim 为真时再裁掉四周空白。"""
    if mode not in ("none", None):
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        if mode == "red":
            img = keep_red_only(img)
        elif not has_transparency(img):
            img = remove_white_background(img, threshold=threshold)
    if trim:
        img = trim_seal(img)
    return img


def parse_pages(spec, total):
    """解析页码范围，返回排序去重后的 0 起始页索引列表。

    spec 为空 / "all" / "全部" 时返回全部页。支持 "1-3,5,8-"、
    "1,3"、中文逗号/顿号/空格分隔；"8-" 表示第 8 页到最后一页，
    "-3" 表示第 1~3 页。超出总页数的部分自动忽略。
    """
    if not spec or str(spec).strip().lower() in ("", "all", "全部", "*"):
        return list(range(total))
    text = str(spec).strip()
    for ch in ("，", "、", "；", ";", " ", "\t"):
        text = text.replace(ch, ",")
    chosen = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*[-~—至]\s*(\d*)", part)
        if m:
            if not m.group(1) and not m.group(2):
                raise ValueError(f"无法识别的页码：{part}")
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else total
            if a < 1 or b < 1:
                raise ValueError(f"页码从 1 开始：{part}")
            if a > b:
                raise ValueError(f"起始页大于结束页：{part}")
            start, end = a - 1, b
        elif part.isdigit():
            n = int(part)
            if n < 1:
                raise ValueError(f"页码从 1 开始：{part}")
            start, end = n - 1, n
        else:
            raise ValueError(f"无法识别的页码：{part}")
        chosen.update(range(start, min(total, end)))
    return sorted(chosen)


def page_groups(total, group, pages=None):
    """按 group 把要盖章的页分组；pages 为 None 时使用全部页。"""
    order = list(range(total)) if pages is None else list(pages)
    if not order:
        return []
    if group and group > 0:
        return [order[i:i + group] for i in range(0, len(order), group)]
    return [order]


def sanitize_filename(name):
    """去掉 Windows 文件名非法字符。"""
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", str(name)).strip(" .")
    return name or "output"


def output_name(stem, cfg: SealSettings, index=1, seal_name=""):
    """根据模板生成输出文件名（含 .pdf）。"""
    tmpl = (cfg.template or "").strip() or ("{name}" + cfg.suffix)
    try:
        built = tmpl.format(name=stem, date=time.strftime("%Y%m%d"),
                            index=index, seal=Path(seal_name or "").stem)
    except (KeyError, IndexError, ValueError):
        built = stem + cfg.suffix
    built = sanitize_filename(built)
    if not built.lower().endswith(".pdf"):
        built += ".pdf"
    return built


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


def _page_side(cfg: SealSettings, pno):
    """返回该页（0 起始页号）实际使用的页边；双面打印时偶数页换到对侧。"""
    side = cfg.side
    if cfg.duplex and pno % 2 == 1:
        side = "left" if side == "right" else "right"
    return side


def place_image(page, png, rect):
    """在视觉坐标 rect 内贴一张 RGBA PNG；旋转页换算回未旋转坐标并预旋转图片。"""
    rot = page.rotation % 360
    if rot:
        # insert_image 的 rect 用的是未旋转页面坐标：换算回未旋转坐标，
        # 并把图片逆时针预旋转，抵消页面旋转后印迹保持正立
        buf = io.BytesIO()
        Image.open(io.BytesIO(png)).rotate(rot, expand=True).save(buf, format="PNG")
        page.insert_image(rect * page.derotation_matrix, stream=buf.getvalue(),
                          overlay=True)
    else:
        page.insert_image(rect, stream=png, overlay=True)


def place_strip(page, strip, cfg: SealSettings, n_strips, seal_img, side=None):
    """在单页的页边上贴第 i 条骑缝章。"""
    img_w, img_h = seal_img.size
    seal_h = cfg.size * MM
    seal_w = seal_h * img_w / img_h

    pr = page.rect
    top = pr.y0 + (pr.height - seal_h) * cfg.pos
    top = max(pr.y0, min(top, pr.y1 - seal_h))
    sw = seal_w / n_strips
    if (side or cfg.side) == "right":
        x_edge = pr.x1 - cfg.margin * MM
        rect = pymupdf.Rect(x_edge - sw, top, x_edge, top + seal_h)
    else:
        x_edge = pr.x0 + cfg.margin * MM
        rect = pymupdf.Rect(x_edge, top, x_edge + sw, top + seal_h)
    place_image(page, strip, rect)


def image_png(img):
    """把 PIL 图片导出为 PNG 字节。"""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def apply_placements(doc, placements, progress=None):
    """按视觉坐标把单页签章/签名贴到对应页；页码超出总页数的忽略。"""
    total = len(placements)
    done = 0
    for p in placements:
        if not (0 <= p.page < doc.page_count) or p.image is None:
            continue
        page = doc[p.page]
        pr = page.rect
        w = p.width * MM
        h = w * p.image.height / max(1, p.image.width)
        cx = pr.x0 + pr.width * p.x
        cy = pr.y0 + pr.height * p.y
        rect = pymupdf.Rect(cx - w / 2, cy - h / 2,
                            cx + w / 2, cy + h / 2)
        place_image(page, image_png(p.image), rect)
        done += 1
        if progress:
            progress(done, total)
    return done


def parse_placement_spec(spec, image):
    """解析 "页码:X,Y:宽度"（页码 1 起始，X/Y 为中心点比例 0~1，宽为毫米）。"""
    m = re.fullmatch(r"\s*(\d+)\s*:\s*([0-9.]+)\s*,\s*([0-9.]+)\s*:\s*([0-9.]+)\s*",
                     str(spec))
    if not m:
        raise ValueError(f"位置格式应为 页码:X,Y:宽度（如 1:0.8,0.3:40）：{spec}")
    page = int(m.group(1))
    x, y, width = float(m.group(2)), float(m.group(3)), float(m.group(4))
    if page < 1 or not (0 <= x <= 1) or not (0 <= y <= 1) or width <= 0:
        raise ValueError(f"签章位置超出范围：{spec}")
    return Placement(image=image, page=page - 1, x=x, y=y, width=width)


def stamp_document(doc, seal_img, cfg: SealSettings, cache=None,
                   progress=None, should_stop=None):
    """给已打开的文档盖骑缝章并贴单页签章/签名；返回骑缝章实际处理的页数。"""
    done = 0
    if seal_img is not None:
        pages = parse_pages(cfg.pages, doc.page_count)
        if not pages:
            raise RuntimeError("没有符合页码范围的页面")
        total = len(pages)
        for group in page_groups(doc.page_count, cfg.group, pages):
            n = len(group)
            strips = get_strips(seal_img, n, cfg.reverse, cache)
            for idx, pno in enumerate(group):
                if should_stop and should_stop():
                    return done
                place_strip(doc[pno], strips[idx], cfg, n, seal_img,
                            side=_page_side(cfg, pno))
                done += 1
                if progress:
                    progress(done, total)
    if cfg.placements and not (should_stop and should_stop()):
        apply_placements(doc, cfg.placements)
    return done


def stamp_single_page(doc, pno, seal_img, cfg: SealSettings, cache=None):
    """只给某一页盖章/贴签章，用于界面预览。"""
    if seal_img is not None:
        try:
            pages = parse_pages(cfg.pages, doc.page_count)
        except ValueError:
            pages = []
        for group in page_groups(doc.page_count, cfg.group, pages):
            if pno in group:
                n = len(group)
                idx = group.index(pno)
                strips = get_strips(seal_img, n, cfg.reverse, cache)
                place_strip(doc[pno], strips[idx], cfg, n, seal_img,
                            side=_page_side(cfg, pno))
                break
    if cfg.placements:
        apply_placements(doc, [p for p in cfg.placements if p.page == pno])


def _next_free_path(out, src_path):
    """在 out 基础上加 _1、_2… 直到不与已有文件或源文件冲突。"""
    base = out.stem
    k = 1
    while out.exists() or out.resolve() == src_path:
        out = out.with_name(f"{base}_{k}{out.suffix}")
        k += 1
    return out


def stamp_pdf(pdf_path, seal_img, cfg: SealSettings, outdir, cache=None,
              progress=None, should_stop=None, index=1, seal_name="",
              password=None):
    """处理单个 PDF，成功返回输出路径，被取消返回 None。

    目标文件已存在时按 cfg.on_exists 处理：rename 自动重命名、
    overwrite 覆盖（但绝不覆盖源文件）、skip 抛出 SealSkipped。
    """
    pdf_path = Path(pdf_path)
    outdir = Path(outdir)
    src = pdf_path.resolve()
    out = outdir / output_name(pdf_path.stem, cfg, index, seal_name)
    policy = (cfg.on_exists or "rename").lower()
    if out.resolve() == src:
        if policy == "skip":
            raise SealSkipped(f"与源文件同名，已跳过：{out.name}")
        out = _next_free_path(out, src)
    elif out.exists():
        if policy == "skip":
            raise SealSkipped(f"目标文件已存在，已跳过：{out.name}")
        if policy != "overwrite":
            out = _next_free_path(out, src)

    doc = pymupdf.open(pdf_path)
    try:
        if doc.needs_pass:
            if password is not None and doc.authenticate(password):
                pass
            else:
                raise RuntimeError("文件有密码，需要提供密码")
        has_seal = seal_img is not None
        if has_seal:
            expected = len(parse_pages(cfg.pages, doc.page_count))
            if expected == 0:
                raise RuntimeError("没有符合页码范围的页面")
        elif not cfg.placements:
            raise RuntimeError("没有可盖章的内容")
        done = stamp_document(doc, seal_img, cfg, cache, progress, should_stop)
        if has_seal and done < expected:
            return None
        outdir.mkdir(parents=True, exist_ok=True)
        doc.save(out, garbage=4, deflate=True)
        return out
    finally:
        doc.close()


def main():
    ap = argparse.ArgumentParser(
        description="批量给 PDF 加盖电子骑缝章（按页数均分印章，逐页贴页边）")
    ap.add_argument("pdf", nargs="*", help="PDF 文件、文件夹或通配符")
    ap.add_argument("-s", "--seal", help="印章图片（推荐透明 PNG）")
    ap.add_argument("--stamp", action="append", default=[], metavar="图片@页码:X,Y:宽",
                    help="单页签章/贴签名图片，可重复，如 公章.png@1:0.8,0.3:40"
                         "（页码从 1 起，X/Y 为中心点占页面宽高比例，宽为毫米）")
    ap.add_argument("--sign", action="append", default=[], metavar="姓名@页码:X,Y:宽",
                    help="用行楷/楷体生成手写体文本签名并贴到指定位置，可重复")
    ap.add_argument("--sign-font",
                    help="--sign 使用的手写体：xingkai 行楷 / xinwei 新魏 / "
                         "shuti 舒体 / kaiti 楷体 / lishu 隶书 / fangsong 仿宋 / "
                         "youyuan 幼圆，或字体文件路径（默认自动选行楷）")
    ap.add_argument("--make-seal", metavar="名称",
                    help="不处理 PDF，而是生成一枚圆形电子印章 PNG 后退出")
    ap.add_argument("--make-seal-out", default="印章.png",
                    help="配合 --make-seal 的输出文件（默认 印章.png）")
    ap.add_argument("--make-seal-sub", default="合同专用章",
                    help="配合 --make-seal 的下方文字（默认 合同专用章）")
    ap.add_argument("--make-seal-size", type=int, default=600,
                    help="配合 --make-seal 的边长像素（默认 600）")
    ap.add_argument("--make-seal-color", choices=["red", "blue"],
                    default="red", help="配合 --make-seal 的颜色（默认 red）")
    ap.add_argument("-o", "--outdir", help="输出目录（默认与源文件同目录）")
    ap.add_argument("--side", choices=["right", "left"], default="right")
    ap.add_argument("--size", type=float, default=40, help="印章直径（mm），默认 40")
    ap.add_argument("--margin", type=float, default=0, help="距页边（mm），默认 0")
    ap.add_argument("--pos", type=float, default=0.5, help="垂直位置 0~1，默认 0.5")
    ap.add_argument("--group", type=int, default=0,
                    help="每多少页为一组（0=整份文件一组）")
    ap.add_argument("--reverse", action="store_true", help="反转印章分条顺序")
    ap.add_argument("--opacity", type=float, default=1.0, help="不透明度 0~1")
    ap.add_argument("--suffix", default=None,
                    help="输出文件名后缀（默认 _骑缝章；只签章不盖骑缝章时为 _已签章）")
    ap.add_argument("--name-template", default="",
                    help="输出文件名模板，占位符 {name} {date} {index} {seal}")
    ap.add_argument("--remove-bg", choices=["auto", "white", "red", "none"],
                    default="none",
                    help="印章背景处理：auto 自动去白底 / white 去白底 / "
                         "red 仅保留红色 / none 原样")
    ap.add_argument("--trim", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="自动裁掉印章四周空白（默认开启），--no-trim 关闭")
    ap.add_argument("--pages", default="",
                    help='只盖指定页，如 "1-3,5,8-"；默认全部页')
    ap.add_argument("--duplex", action="store_true",
                    help="双面打印：偶数页自动贴到另一侧页边")
    ap.add_argument("--on-exists", choices=["rename", "overwrite", "skip"],
                    default="rename",
                    help="目标文件已存在时：rename 自动重命名（默认）/ "
                         "overwrite 覆盖 / skip 跳过")
    ap.add_argument("-r", "--recursive", action="store_true",
                    help="添加文件夹时递归处理子目录")
    ap.add_argument("--password", help="PDF 打开密码（如有）")
    args = ap.parse_args()

    if args.make_seal:
        color = (28, 64, 160) if args.make_seal_color == "blue" else SEAL_RED
        try:
            img = make_round_seal(args.make_seal, args.make_seal_sub,
                                  size=args.make_seal_size, color=color)
            out = Path(args.make_seal_out)
            if out.suffix.lower() != ".png":
                out = out.with_suffix(".png")
            if out.parent and not out.parent.exists():
                out.parent.mkdir(parents=True, exist_ok=True)
            img.save(out)
        except Exception as e:
            sys.exit(f"[失败] 生成印章失败：{e}")
        print(f"[完成] 已生成印章：{out}")
        return

    if not args.pdf:
        ap.error("需要提供 PDF 文件（或使用 --make-seal 生成印章）")
    if not args.seal and not args.stamp and not args.sign:
        ap.error("需要 -s/--seal 骑缝章图片，或用 --stamp / --sign 单页签章")

    placements = []
    try:
        for arg in args.stamp:
            if "@" not in arg:
                raise ValueError(f"--stamp 格式应为 图片@页码:X,Y:宽度：{arg}")
            path, spec = arg.rsplit("@", 1)
            img = prepare_seal(load_seal(path), mode=args.remove_bg,
                               trim=args.trim)
            placements.append(parse_placement_spec(spec, img))
        for arg in args.sign:
            if "@" not in arg:
                raise ValueError(f"--sign 格式应为 姓名@页码:X,Y:宽度：{arg}")
            text, spec = arg.rsplit("@", 1)
            img = make_text_signature(text, font=args.sign_font)
            placements.append(parse_placement_spec(spec, img))
    except Exception as e:
        sys.exit(f"[失败] {e}")

    seal_img = None
    if args.seal:
        seal_img = prepare_seal(load_seal(args.seal), mode=args.remove_bg,
                                trim=args.trim)

    suffix = args.suffix if args.suffix is not None else (
        "_骑缝章" if seal_img is not None else "_已签章")
    cfg = SealSettings(side=args.side, size=args.size, margin=args.margin,
                       pos=args.pos, group=args.group, reverse=args.reverse,
                       opacity=max(0.0, min(1.0, args.opacity)),
                       suffix=suffix, template=args.name_template,
                       pages=args.pages, duplex=args.duplex,
                       on_exists=args.on_exists, placements=placements)

    pdfs = collect_pdfs(args.pdf, recursive=args.recursive)
    if not pdfs:
        sys.exit("没有找到可处理的 PDF。")

    if seal_img is not None and cfg.opacity < 1.0:
        a = seal_img.getchannel("A").point(lambda v: int(v * cfg.opacity))
        seal_img.putalpha(a)
    base_out = Path(args.outdir) if args.outdir else None

    ok = skipped = 0
    for i, pdf in enumerate(pdfs, 1):
        outdir = base_out if base_out else pdf.parent
        try:
            out = stamp_pdf(pdf, seal_img, cfg, outdir, index=i,
                            seal_name=args.seal or "", password=args.password,
                            progress=lambda d, t: print(f"\r  {d}/{t} 页", end=""))
            print()
            if out:
                print(f"[完成] {pdf.name} -> {out}")
                ok += 1
            else:
                print(f"[取消] {pdf.name}")
        except SealSkipped as e:
            print()
            print(f"[跳过] {pdf.name}: {e}")
            skipped += 1
        except Exception as e:
            print()
            print(f"[失败] {pdf.name}: {e}")

    summary = f"\n共处理 {ok}/{len(pdfs)} 份。"
    if skipped:
        summary += f"跳过 {skipped} 份。"
    print(summary)


if __name__ == "__main__":
    main()
