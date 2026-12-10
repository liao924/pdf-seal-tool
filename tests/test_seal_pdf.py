# -*- coding: utf-8 -*-
"""seal_pdf 核心逻辑单元测试。

运行：python -m unittest discover -s tests -v
"""
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf
from PIL import Image

import seal_pdf as sp


def make_pdf(path, pages=3):
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=595, height=842)
    doc.save(path)
    doc.close()


def make_seal(size=(200, 80), color=(200, 30, 30)):
    img = Image.new("RGB", size, (255, 255, 255))
    w, h = size
    for x in range(w // 4, 3 * w // 4):
        for y in range(h // 4, 3 * h // 4):
            img.putpixel((x, y), color)
    return img


class TestGroups(unittest.TestCase):
    def test_no_group(self):
        self.assertEqual(sp.page_groups(5, 0), [[0, 1, 2, 3, 4]])

    def test_group_split(self):
        self.assertEqual(sp.page_groups(7, 3),
                         [[0, 1, 2], [3, 4, 5], [6]])

    def test_group_larger(self):
        self.assertEqual(sp.page_groups(2, 10), [[0, 1]])


class TestNames(unittest.TestCase):
    def test_default(self):
        self.assertEqual(sp.output_name("合同", sp.SealSettings()),
                         "合同_骑缝章.pdf")

    def test_template_tokens(self):
        cfg = sp.SealSettings(template="{index}-{name}-{seal}")
        self.assertEqual(sp.output_name("a", cfg, 2, "红章.png"), "2-a-红章.pdf")

    def test_sanitize(self):
        cfg = sp.SealSettings(template="{name}")
        self.assertEqual(sp.output_name('a/b:c*d', cfg), "a_b_c_d.pdf")

    def test_adds_pdf_ext(self):
        self.assertEqual(sp.output_name("x", sp.SealSettings(suffix="_章")),
                         "x_章.pdf")


class TestBackground(unittest.TestCase):
    def test_white_removed(self):
        out = sp.remove_white_background(make_seal())
        # 四角原本是白色 -> 应变为透明
        self.assertEqual(out.getpixel((0, 0))[3], 0)
        # 中间红色 -> 保持不透明
        self.assertGreater(out.getpixel((100, 40))[3], 200)

    def test_red_only(self):
        out = sp.keep_red_only(make_seal())
        self.assertEqual(out.getpixel((0, 0))[3], 0)
        self.assertGreater(out.getpixel((100, 40))[3], 200)

    def test_passthrough_transparent(self):
        img = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
        self.assertIs(sp.prepare_seal(img, "auto"), img)

    def test_none_mode(self):
        img = make_seal()
        self.assertIs(sp.prepare_seal(img, "none"), img)


class TestStrips(unittest.TestCase):
    def test_count(self):
        strips = sp.split_strips(make_seal(), 5)
        self.assertEqual(len(strips), 5)
        for s in strips:
            self.assertTrue(s.startswith(b"\x89PNG"))

    def test_reverse(self):
        a = sp.split_strips(make_seal(), 4)
        b = sp.split_strips(make_seal(), 4, reverse=True)
        self.assertEqual(a, list(reversed(b)))


class TestCollect(unittest.TestCase):
    def test_dir_and_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            make_pdf(p / "a.pdf")
            make_pdf(p / "b.pdf")
            (p / "c.txt").write_text("x")
            files = sp.collect_pdfs([str(p), str(p / "a.pdf")])
            self.assertEqual({f.name for f in files}, {"a.pdf", "b.pdf"})


class TestStampPdf(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "seal.png"
            make_seal().save(src)
            name = d / "doc.pdf"
            make_pdf(name, 4)

            out = d / "out"
            seal = sp.prepare_seal(sp.load_seal(src), "auto")
            cfg = sp.SealSettings(size=42, pos=0.5)
            result = sp.stamp_pdf(name, seal, cfg, out)
            self.assertIsNotNone(result)
            self.assertEqual(result.name, "doc_骑缝章.pdf")

            doc = pymupdf.open(result)
            self.assertEqual(doc.page_count, 4)
            doc.close()
            # 源文件未被改动
            self.assertTrue(name.exists())

    def test_template_and_index(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "seal.png"
            make_seal().save(src)
            name = d / "doc.pdf"
            make_pdf(name, 2)
            seal = sp.load_seal(src)
            cfg = sp.SealSettings(template="{index}_{name}", opacity=1.0)
            result = sp.stamp_pdf(name, seal, cfg, d / "out", index=5)
            self.assertEqual(result.name, "5_doc.pdf")

    def test_same_dir_no_overwrite_source(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "seal.png"
            make_seal().save(src)
            name = d / "doc.pdf"
            make_pdf(name, 1)
            seal = sp.load_seal(src)
            # 模板让输出名与源文件同名 -> 应自动加 _1
            cfg = sp.SealSettings(template="{name}")
            result = sp.stamp_pdf(name, seal, cfg, d)
            self.assertEqual(result.name, "doc_1.pdf")
            self.assertTrue(name.exists())


if __name__ == "__main__":
    unittest.main()
