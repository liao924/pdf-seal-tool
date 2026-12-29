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


class TestParsePages(unittest.TestCase):
    def test_empty_means_all(self):
        self.assertEqual(sp.parse_pages("", 4), [0, 1, 2, 3])
        self.assertEqual(sp.parse_pages("全部", 3), [0, 1, 2])

    def test_ranges_and_list(self):
        self.assertEqual(sp.parse_pages("1-3,5", 8), [0, 1, 2, 4])
        self.assertEqual(sp.parse_pages("2，4、6", 8), [1, 3, 5])
        self.assertEqual(sp.parse_pages("8-", 10), [7, 8, 9])
        self.assertEqual(sp.parse_pages("-3", 5), [0, 1, 2])

    def test_out_of_range_clamped(self):
        self.assertEqual(sp.parse_pages("2-9", 4), [1, 2, 3])
        self.assertEqual(sp.parse_pages("9", 4), [])

    def test_invalid(self):
        for bad in ("abc", "0", "3-1", "1-2-x"):
            with self.assertRaises(ValueError):
                sp.parse_pages(bad, 5)

    def test_groups_on_selected_pages(self):
        self.assertEqual(sp.page_groups(10, 3, [0, 1, 2, 5, 6]),
                         [[0, 1, 2], [5, 6]])
        self.assertEqual(sp.page_groups(10, 0, [0, 2]), [[0, 2]])
        self.assertEqual(sp.page_groups(10, 0, []), [])


class TestMakeRoundSeal(unittest.TestCase):
    def test_generates_transparent_round_seal(self):
        img = sp.make_round_seal("示例科技有限公司", "合同专用章", size=300)
        self.assertEqual(img.size, (300, 300))
        self.assertEqual(img.mode, "RGBA")
        alpha = img.getchannel("A")
        self.assertEqual(alpha.getpixel((2, 2)), 0)          # 四角透明
        self.assertGreater(alpha.getextrema()[1], 200)       # 有实色笔画
        # 红色通道明显高于绿色/蓝色
        r, g, b, _ = img.getpixel((150, 150))
        self.assertGreater(r, g + 60)
        self.assertGreater(r, b + 60)

    def test_custom_color_and_empty_subtitle(self):
        img = sp.make_round_seal("示例公司", "", size=160,
                                 color=(28, 64, 160))
        r, g, b, _ = img.getpixel((80, 80))
        self.assertGreater(b, r + 60)
        self.assertEqual(img.size, (160, 160))

    def test_invalid_args(self):
        with self.assertRaises(ValueError):
            sp.make_round_seal("")
        with self.assertRaises(ValueError):
            sp.make_round_seal("示例公司", size=60)

    def test_seal_can_be_processed_and_trimmed(self):
        img = sp.make_round_seal("示例科技有限公司", "合同专用章", size=500)
        sealed = sp.prepare_seal(img, mode="auto", trim=True)
        self.assertEqual(sealed.mode, "RGBA")
        # 裁边后应比原图小（四周透明被裁掉）
        self.assertLess(max(sealed.size), 500)

    def test_cli_make_seal(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "sub" / "myseal.png"
            argv = sys.argv
            sys.argv = ["seal_pdf.py", "--make-seal", "示例科技有限公司",
                        "--make-seal-sub", "财务专用章", "--make-seal-size",
                        "300", "--make-seal-color", "blue",
                        "--make-seal-out", str(out)]
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    sp.main()
            finally:
                sys.argv = argv
            self.assertTrue(out.is_file())
            img = Image.open(out)
            self.assertEqual(img.size, (300, 300))
            self.assertEqual(img.mode, "RGBA")
            r, g, b, _ = img.convert("RGBA").getpixel((150, 150))
            self.assertGreater(b, r + 60)

    def test_cli_requires_seal_or_make_seal(self):
        import contextlib
        import io
        argv = sys.argv
        sys.argv = ["seal_pdf.py"]
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    sp.main()
        finally:
            sys.argv = argv


class TestEncryptedPdf(unittest.TestCase):
    def _setup(self, d):
        src = d / "seal.png"
        make_seal().save(src)
        pdf = d / "locked.pdf"
        doc = pymupdf.open()
        for _ in range(2):
            doc.new_page(width=595, height=842)
        doc.save(pdf, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                 owner_pw="owner-pw", user_pw="secret")
        doc.close()
        return pdf, sp.load_seal(src)

    def test_needs_password(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pdf, _ = self._setup(d)
            self.assertTrue(sp.pdf_needs_password(pdf))
            plain = d / "plain.pdf"
            make_pdf(plain, 1)
            self.assertFalse(sp.pdf_needs_password(plain))

    def test_stamp_with_password(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pdf, seal = self._setup(d)
            out = sp.stamp_pdf(pdf, seal, sp.SealSettings(), d / "out",
                               password="secret")
            doc = pymupdf.open(out)
            try:
                self.assertFalse(doc.needs_pass)
                self.assertEqual(doc.page_count, 2)
                counts = [len(doc[i].get_images()) for i in range(2)]
            finally:
                doc.close()
            self.assertEqual(counts, [1, 1])

    def test_stamp_without_password_raises(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pdf, seal = self._setup(d)
            with self.assertRaises(RuntimeError):
                sp.stamp_pdf(pdf, seal, sp.SealSettings(), d / "out")

    def test_stamp_wrong_password_raises(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pdf, seal = self._setup(d)
            with self.assertRaises(RuntimeError):
                sp.stamp_pdf(pdf, seal, sp.SealSettings(), d / "out",
                             password="wrong")


class TestV13Features(unittest.TestCase):
    def _setup(self, d, pages=4):
        src = d / "seal.png"
        make_seal().save(src)
        name = d / "doc.pdf"
        make_pdf(name, pages)
        return name, sp.load_seal(src)

    def test_pages_selected_only(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name, seal = self._setup(d, 4)
            cfg = sp.SealSettings(pages="2-3")
            out = sp.stamp_pdf(name, seal, cfg, d / "out")
            doc = pymupdf.open(out)
            counts = [len(doc[i].get_images()) for i in range(4)]
            doc.close()
            self.assertEqual(counts, [0, 1, 1, 0])

    def test_pages_no_match_raises(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name, seal = self._setup(d, 2)
            with self.assertRaises(RuntimeError):
                sp.stamp_pdf(name, seal, sp.SealSettings(pages="5"), d / "out")

    def test_duplex_alternates_side(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name, seal = self._setup(d, 4)
            cfg = sp.SealSettings(size=40, duplex=True, side="right")
            out = sp.stamp_pdf(name, seal, cfg, d / "out")
            doc = pymupdf.open(out)
            width = doc[0].rect.width
            rects = []
            for i in range(4):
                img = doc[i].get_images()[0]
                rects.append(doc[i].get_image_rects(img[0])[0])
            doc.close()
            # 第 1、3 页贴右边；第 2、4 页自动换到左边
            self.assertAlmostEqual(rects[0].x1, width, delta=1)
            self.assertAlmostEqual(rects[2].x1, width, delta=1)
            self.assertAlmostEqual(rects[1].x0, 0, delta=1)
            self.assertAlmostEqual(rects[3].x0, 0, delta=1)

    def test_on_exists_rename(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name, seal = self._setup(d, 1)
            cfg = sp.SealSettings()
            first = sp.stamp_pdf(name, seal, cfg, d / "out")
            second = sp.stamp_pdf(name, seal, cfg, d / "out")
            third = sp.stamp_pdf(name, seal, cfg, d / "out")
            self.assertEqual([first.name, second.name, third.name],
                             ["doc_骑缝章.pdf", "doc_骑缝章_1.pdf",
                              "doc_骑缝章_2.pdf"])

    def test_on_exists_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name, seal = self._setup(d, 1)
            out = d / "out"
            out.mkdir()
            target = out / "doc_骑缝章.pdf"
            target.write_bytes(b"old")
            res = sp.stamp_pdf(name, seal,
                               sp.SealSettings(on_exists="overwrite"), out)
            self.assertEqual(res, target)
            self.assertGreater(target.stat().st_size, 100)

    def test_on_exists_skip(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name, seal = self._setup(d, 1)
            out = d / "out"
            sp.stamp_pdf(name, seal, sp.SealSettings(), out)
            with self.assertRaises(sp.SealSkipped):
                sp.stamp_pdf(name, seal, sp.SealSettings(on_exists="skip"),
                             out)
            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["doc_骑缝章.pdf"])

    def test_skip_never_touches_source(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name, seal = self._setup(d, 1)
            with self.assertRaises(sp.SealSkipped):
                sp.stamp_pdf(name, seal,
                             sp.SealSettings(template="{name}",
                                             on_exists="skip"), d)
            self.assertTrue(name.exists())


class TestTrim(unittest.TestCase):
    def test_trim_transparent_padding(self):
        img = Image.new("RGBA", (200, 80), (0, 0, 0, 0))
        for x in range(50, 150):
            for y in range(20, 60):
                img.putpixel((x, y), (200, 30, 30, 255))
        out = sp.trim_seal(img)
        self.assertEqual(out.size, (100, 40))

    def test_trim_white_padding(self):
        out = sp.trim_seal(make_seal())  # 白底 200x80，红色内容 100x40
        self.assertEqual(out.size, (100, 40))

    def test_trim_full_content_unchanged(self):
        img = Image.new("RGBA", (100, 50), (200, 30, 30, 255))
        self.assertEqual(sp.trim_seal(img).size, (100, 50))

    def test_trim_all_transparent_unchanged(self):
        img = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
        self.assertEqual(sp.trim_seal(img).size, (60, 60))

    def test_prepare_seal_with_trim(self):
        out = sp.prepare_seal(make_seal(), "white", trim=True)
        self.assertEqual(out.size, (100, 40))


class TestCollectRecursive(unittest.TestCase):
    def test_subdirs(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            make_pdf(p / "top.pdf")
            (p / "sub").mkdir()
            make_pdf(p / "sub" / "inner.pdf")
            flat = {f.name for f in sp.collect_pdfs([str(p)])}
            deep = {f.name for f in sp.collect_pdfs([str(p)], recursive=True)}
            self.assertEqual(flat, {"top.pdf"})
            self.assertEqual(deep, {"top.pdf", "inner.pdf"})


class TestRotatedPages(unittest.TestCase):
    def test_stamp_on_rotated_pages_uses_visual_position(self):
        """旋转页（/Rotate 90/180/270）应按显示出来的位置盖章。"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "seal.png"
            make_seal().save(src)
            name = d / "rot.pdf"
            doc = pymupdf.open()
            for rot in (90, 180, 270):
                page = doc.new_page(width=595, height=842)
                page.set_rotation(rot)
            doc.save(name)
            doc.close()
            seal = sp.load_seal(src)
            # group=1：每页单独一组，每页贴完整印章，便于按整章位置核对
            out = sp.stamp_pdf(name, seal, sp.SealSettings(size=40, group=1),
                               d / "out")
            doc = pymupdf.open(out)
            try:
                for i, rot in enumerate((90, 180, 270)):
                    page = doc[i]
                    self.assertEqual(page.rotation, rot)
                    vw, vh = page.rect.width, page.rect.height
                    seal_h = 40 * sp.MM
                    seal_w = seal_h * 200 / 80  # make_seal 是 200x80
                    ex0 = vw - seal_w * 0.75
                    ex1 = vw - seal_w * 0.25
                    ey0 = (vh - seal_h) / 2 + seal_h * 0.25
                    ey1 = (vh - seal_h) / 2 + seal_h * 0.75
                    pix = page.get_pixmap(dpi=72, alpha=False)
                    xs, ys = [], []
                    for y in range(pix.height):
                        for x in range(pix.width):
                            r, g, b = pix.pixel(x, y)[:3]
                            if r > 150 and g < 110 and b < 110:
                                xs.append(x)
                                ys.append(y)
                    self.assertTrue(xs, f"rot={rot} 页面上没有印章")
                    for got, exp in ((min(xs), ex0), (max(xs), ex1),
                                     (min(ys), ey0), (max(ys), ey1)):
                        self.assertAlmostEqual(got, exp, delta=3,
                                               msg=f"rot={rot} 印章位置不对")
            finally:
                doc.close()


class TestPlacements(unittest.TestCase):
    def _red_bbox(self, page):
        pix = page.get_pixmap(dpi=72, alpha=False)
        xs, ys = [], []
        for y in range(pix.height):
            for x in range(pix.width):
                r, g, b = pix.pixel(x, y)[:3]
                if r > 150 and g < 110 and b < 110:
                    xs.append(x)
                    ys.append(y)
        return (min(xs), min(ys), max(xs), max(ys)) if xs else None

    def test_placement_on_rotated_pages(self):
        """单页签章在 /Rotate 0/90/180/270 上按视觉中心与宽高比放置且保持正立。"""
        img = make_seal()  # 200x80，中心红块 100x40
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name = d / "rot.pdf"
            doc = pymupdf.open()
            for rot in (0, 90, 180, 270):
                page = doc.new_page(width=595, height=842)
                page.set_rotation(rot)
            doc.save(name)
            doc.close()
            pls = [sp.Placement(image=img, page=i, x=0.5, y=0.5, width=100)
                   for i in range(4)]
            out = sp.stamp_pdf(name, None,
                               sp.SealSettings(suffix="_签章", placements=pls),
                               d / "out")
            doc = pymupdf.open(out)
            try:
                for i, rot in enumerate((0, 90, 180, 270)):
                    page = doc[i]
                    self.assertEqual(page.rotation, rot)
                    bbox = self._red_bbox(page)
                    self.assertTrue(bbox, f"rot={rot} 页面上没有签章")
                    x0, y0, x1, y1 = bbox
                    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                    self.assertAlmostEqual(cx, page.rect.width / 2, delta=3,
                                           msg=f"rot={rot} 水平中心不对")
                    self.assertAlmostEqual(cy, page.rect.height / 2, delta=3,
                                           msg=f"rot={rot} 垂直中心不对")
                    # 100mm 宽、200x80 图 → 红块约 141.7 x 56.7 pt
                    self.assertAlmostEqual(x1 - x0, 100 * sp.MM * 0.5, delta=4,
                                           msg=f"rot={rot} 宽度/方向不对")
                    self.assertAlmostEqual(y1 - y0, 100 * sp.MM * 0.2, delta=4,
                                           msg=f"rot={rot} 高度/方向不对")
            finally:
                doc.close()

    def test_placement_skips_missing_page(self):
        img = make_seal()
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            name = d / "one.pdf"
            make_pdf(name, pages=1)
            pls = [sp.Placement(image=img, page=3, x=0.5, y=0.5, width=40)]
            out = sp.stamp_pdf(name, None,
                               sp.SealSettings(suffix="_签章", placements=pls),
                               d / "out")
            doc = pymupdf.open(out)
            try:
                self.assertEqual(doc.page_count, 1)
                self.assertIsNone(self._red_bbox(doc[0]))
            finally:
                doc.close()

    def test_parse_placement_spec(self):
        img = make_seal()
        p = sp.parse_placement_spec("2:0.8, 0.3:40", img)
        self.assertEqual((p.page, p.x, p.y, p.width), (1, 0.8, 0.3, 40.0))
        for bad in ("2:0.8,0.3", "0:0.5,0.5:40", "1:1.2,0.5:40",
                    "1:0.5,0.5:0", "x"):
            with self.assertRaises(ValueError):
                sp.parse_placement_spec(bad, img)

    def test_make_text_signature(self):
        img = sp.make_text_signature("张三")
        self.assertEqual(img.mode, "RGBA")
        self.assertGreater(img.width, img.height)
        alpha = img.getchannel("A")
        self.assertEqual(alpha.getextrema()[1], 255)
        with self.assertRaises(ValueError):
            sp.make_text_signature("  ")
        font = next((p for p in sp._SIGN_FONT_CANDIDATES
                     if Path(p).is_file()), None)
        if font:
            custom = sp.make_text_signature("李四", font_path=font)
            self.assertGreater(custom.width, 10)

    def test_signature_font_choice(self):
        fonts = sp.available_sign_fonts()
        if not fonts:
            # 无中文字体的环境（如 CI）：用默认字体仍能生成，未知字体名报错
            self.assertGreater(sp.make_text_signature("张三").width, 10)
            with self.assertRaises(ValueError):
                sp.make_text_signature("张三", font="不存在的字体")
            return
        key, label, path = fonts[0]
        by_key = sp.make_text_signature("张三", font=key)
        by_label = sp.make_text_signature("张三", font=label)
        by_path = sp.make_text_signature("张三", font=path)
        self.assertEqual(by_key.tobytes(), by_label.tobytes())
        self.assertEqual(by_key.tobytes(), by_path.tobytes())
        if len(fonts) > 1:
            other = sp.make_text_signature("张三", font=fonts[1][0])
            self.assertNotEqual(by_key.size, other.size) if \
                by_key.size != other.size else \
                self.assertNotEqual(by_key.tobytes(), other.tobytes())
        with self.assertRaises(ValueError):
            sp.make_text_signature("张三", font="不存在的字体")

    def test_cli_stamp_and_sign(self):
        import contextlib
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            make_pdf(d / "a.pdf", pages=1)
            make_seal().save(d / "seal.png")
            out_dir = d / "out"
            argv = sys.argv
            sys.argv = ["seal_pdf.py", str(d / "a.pdf"), "-o", str(out_dir),
                        "--stamp", f"{d / 'seal.png'}@1:0.5,0.7:60",
                        "--sign", "张三@1:0.5,0.3:50"]
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    sp.main()
            finally:
                sys.argv = argv
            out = out_dir / "a_已签章.pdf"
            self.assertTrue(out.is_file())
            doc = pymupdf.open(out)
            try:
                # 印章红块 + 签名黑字都应在第 1 页
                pix = doc[0].get_pixmap(dpi=72, alpha=False)
                has_red = has_dark = False
                for y in range(0, pix.height, 2):
                    for x in range(0, pix.width, 2):
                        r, g, b = pix.pixel(x, y)[:3]
                        if r > 150 and g < 110 and b < 110:
                            has_red = True
                        if r < 80 and g < 80 and b < 80:
                            has_dark = True
                self.assertTrue(has_red)
                self.assertTrue(has_dark)
            finally:
                doc.close()


if __name__ == "__main__":
    unittest.main()
