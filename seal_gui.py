#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PDF 电子骑缝章 · 桌面客户端（tkinter）。"""

import json
import os
import queue
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

import pymupdf
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DND = True
except Exception:
    DND = False

from PIL import Image, ImageDraw, ImageTk

import seal_pdf
import update_check
from seal_pdf import SealSettings

APP_NAME = "PDF 骑缝章"
APP_VERSION = "1.6.0"
BG = "#eef1f5"
CARD = "#ffffff"
TEXT = "#202533"
MUTED = "#78808f"
LINE = "#e2e6ec"
ACCENT = "#b8302a"
ACCENT_DARK = "#9c2722"
FONT = ("Microsoft YaHei UI", 9)
FONT_B = ("Microsoft YaHei UI", 9, "bold")
FONT_H = ("Microsoft YaHei UI", 13, "bold")

CONFIG_DIR = Path(os.getenv("APPDATA") or Path.home()) / "PDF骑缝章"
CONFIG_FILE = CONFIG_DIR / "config.json"


def resource_path(name):
    base = getattr(sys, "_MEIPASS", str(Path(__file__).resolve().parent))
    return Path(base) / name


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


class PasswordCancelled(Exception):
    """用户取消了输入 PDF 打开密码。"""


class PasswordRequired(RuntimeError):
    """PDF 已加密但尚未解锁。"""


class SealMakerDialog(tk.Toplevel):
    """印章制作小工具：输入单位名称，生成圆形电子印章 PNG。"""

    COLORS = {"红色": (186, 32, 27), "蓝色": (28, 64, 160)}

    def __init__(self, parent, on_use=None):
        super().__init__(parent)
        self.parent = parent
        self.on_use = on_use
        self.title("印章制作小工具")
        self.configure(bg=CARD)
        self.resizable(False, False)
        self.transient(parent)
        self._img = None
        self._photo = None
        self._job = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._schedule()

    def _build(self):
        pad = 16
        tk.Label(self, text="印章制作小工具", bg=CARD, fg=TEXT,
                 font=FONT_B).grid(row=0, column=0, columnspan=2, sticky="w",
                                   padx=pad, pady=(pad, 2))
        tk.Label(self, text="仅用于生成示意图；正式使用请以真实备案印章为准。",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).grid(
            row=1, column=0, columnspan=2, sticky="w", padx=pad, pady=(0, 8))

        form = tk.Frame(self, bg=CARD)
        form.grid(row=2, column=0, sticky="nw", padx=(pad, 8))
        tk.Label(form, text="单位名称", bg=CARD, fg=TEXT, font=FONT).grid(
            row=0, column=0, sticky="w", pady=4)
        self.v_name = tk.StringVar(value="示例科技有限公司")
        name_entry = ttk.Entry(form, textvariable=self.v_name, width=24)
        name_entry.grid(row=0, column=1, sticky="w", padx=(8, 0), pady=4)
        tk.Label(form, text="下方文字", bg=CARD, fg=TEXT, font=FONT).grid(
            row=1, column=0, sticky="w", pady=4)
        self.v_sub = tk.StringVar(value="合同专用章")
        ttk.Entry(form, textvariable=self.v_sub, width=24).grid(
            row=1, column=1, sticky="w", padx=(8, 0), pady=4)
        tk.Label(form, text="印章颜色", bg=CARD, fg=TEXT, font=FONT).grid(
            row=2, column=0, sticky="w", pady=4)
        self.v_color = tk.StringVar(value="红色")
        ttk.Combobox(form, textvariable=self.v_color, state="readonly",
                     values=list(self.COLORS), width=22).grid(
            row=2, column=1, sticky="w", padx=(8, 0), pady=4)
        tk.Label(form, text="导出尺寸", bg=CARD, fg=TEXT, font=FONT).grid(
            row=3, column=0, sticky="w", pady=4)
        self.v_size = tk.StringVar(value="600")
        ttk.Combobox(form, textvariable=self.v_size, state="readonly",
                     values=["400", "600", "800", "1000"], width=22).grid(
            row=3, column=1, sticky="w", padx=(8, 0), pady=4)
        for var in (self.v_name, self.v_sub, self.v_color, self.v_size):
            var.trace_add("write", lambda *_: self._schedule())

        pbox = tk.Frame(self, bg="#f6f7fa", width=208, height=208,
                        highlightbackground=LINE, highlightthickness=1)
        pbox.grid(row=2, column=1, sticky="n", padx=(4, pad))
        pbox.grid_propagate(False)
        self.preview = tk.Label(pbox, bg="#f6f7fa", text="输入名称后预览",
                                fg=MUTED, font=FONT, bd=0)
        self.preview.place(relx=0.5, rely=0.5, anchor="center")
        self.msg = tk.Label(self, text="", bg=CARD, fg=MUTED,
                            font=("Microsoft YaHei UI", 8), wraplength=420,
                            justify="left")
        self.msg.grid(row=3, column=0, columnspan=2, sticky="w", padx=pad,
                      pady=(8, 0))
        btns = tk.Frame(self, bg=CARD)
        btns.grid(row=4, column=0, columnspan=2, sticky="e", padx=pad,
                  pady=(8, pad))
        ttk.Button(btns, text="保存为 PNG…", style="Tool.TButton",
                   command=self.save_png).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="应用到当前窗口", style="Tool.TButton",
                   command=self.use_now).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="关闭", style="Tool.TButton",
                   command=self.destroy).pack(side="left")
        self.bind("<Escape>", lambda _e: self.destroy())

    def _schedule(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.after(180, self.generate)

    def generate(self):
        self._job = None
        name = self.v_name.get().strip()
        if not name:
            self._img = None
            self.preview.config(image="", text="请输入单位名称")
            self.preview.image = None
            return None
        try:
            size = int(self.v_size.get())
            color = self.COLORS.get(self.v_color.get(), self.COLORS["红色"])
            img = seal_pdf.make_round_seal(name, self.v_sub.get().strip(),
                                           size=size, color=color)
        except Exception as e:
            self._img = None
            self.preview.config(image="", text="生成失败")
            self.preview.image = None
            self.msg.config(text=f"生成失败：{e}")
            return None
        self._img = img
        thumb = img.copy()
        thumb.thumbnail((196, 196), Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(thumb)
        self.preview.config(image=self._photo, text="")
        self.preview.image = self._photo
        self.msg.config(text=f"已生成 {size}×{size} 像素透明 PNG")
        return img

    def _ensure_image(self):
        if self._img is None:
            return self.generate()
        return self._img

    def save_png(self):
        img = self._ensure_image()
        if img is None:
            messagebox.showinfo("印章制作", "请先填写单位名称。", parent=self)
            return None
        default = seal_pdf.sanitize_filename("印章_" + self.v_name.get().strip())
        path = filedialog.asksaveasfilename(
            parent=self, title="保存印章图片", defaultextension=".png",
            initialfile=default + ".png", filetypes=[("PNG 图片", "*.png")])
        if not path:
            return None
        try:
            img.save(path)
        except Exception as e:
            messagebox.showerror("保存失败", str(e), parent=self)
            return None
        self.msg.config(text=f"已保存：{path}")
        if self.on_use:
            self.on_use(path)
        return path

    def use_now(self):
        img = self._ensure_image()
        if img is None:
            messagebox.showinfo("印章制作", "请先填写单位名称。", parent=self)
            return None
        seals_dir = CONFIG_DIR / "seals"
        try:
            seals_dir.mkdir(parents=True, exist_ok=True)
            name = seal_pdf.sanitize_filename(
                "印章_" + self.v_name.get().strip())
            path = seals_dir / (name + ".png")
            img.save(path)
        except Exception as e:
            messagebox.showerror("保存失败", str(e), parent=self)
            return None
        if self.on_use:
            self.on_use(str(path))
        self.msg.config(text=f"已应用印章：{path}")
        return str(path)


class App:
    def __init__(self, root):
        self.root = root
        self.pdfs = []
        self.page_counts = {}
        self.pdf_passwords = {}    # 文件 key -> 打开密码（不写入配置）
        self._drag_idx = None
        self._drag_start_y = 0
        self._drag_moved = False
        self.seal_path = None
        self.seal_img = None
        self.seal_assign = {}      # pdf Path -> 印章路径
        self.assign_imgs = {}      # 印章路径 -> 已处理的 RGBA
        self.presets = {}          # 方案名 -> 参数字典
        self.seal_cache = {}
        self.strip_cache = {}
        self.sel_idx = 0
        self.page_idx = 0
        # 单页签章 / 签名
        self.placements = []
        self._sel_place = None
        self._place_mode = None   # 'seal' | 'sign' | None
        self._sign_btn = "pad"    # 'pad' 手写 / 'type' 输入姓名
        self._sign_font_key = None
        self._sign_img = None
        self._preview_geom = None
        self._drag_place = None
        self._drag_origin = None
        self.running = False
        self.stop_flag = False
        self.q = queue.Queue()
        self.update_q = queue.Queue()
        self._update_checking = False
        self._update_prompted = set()
        self._self_test = "--self-test" in sys.argv
        self._no_update_check = self._self_test
        self._guide_seen = False
        self._guide_win = None
        self._maker_win = None
        self.v_topmost = tk.BooleanVar(value=False)
        self._photo = None
        self._preview_job = None
        self._thumb_photo = None
        self.outputs = []
        self.failures = []

        self._setup_style()
        self._build_ui()
        self._setup_dnd()
        self._load_config()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(300, self.render_preview)
        self.root.after(600, self._maybe_show_guide)
        self.root.after(1500, self._auto_check_update)

    # ---------------- 样式 ----------------
    def _setup_style(self):
        s = ttk.Style()
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        s.configure(".", font=FONT, background=BG, foreground=TEXT)
        s.configure("TFrame", background=BG)
        s.configure("Card.TFrame", background=CARD)
        s.configure("TLabel", background=CARD, foreground=TEXT)
        s.configure("Muted.TLabel", background=CARD, foreground=MUTED)
        s.configure("Hint.TLabel", background=CARD, foreground=MUTED,
                    font=("Microsoft YaHei UI", 8))
        s.configure("TButton", padding=(10, 5))
        s.configure("Tool.TButton", padding=(8, 4), background="#f4f6f9",
                    bordercolor=LINE, relief="flat")
        s.map("Tool.TButton", background=[("active", "#e8ecf2")])
        s.configure("Accent.TButton", background=ACCENT, foreground="white",
                    font=("Microsoft YaHei UI", 10, "bold"), padding=(18, 9),
                    bordercolor=ACCENT, relief="flat")
        s.map("Accent.TButton",
              background=[("active", ACCENT_DARK), ("disabled", "#d9b3b0")],
              foreground=[("disabled", "#ffffff")])
        s.configure("Stop.TButton", background="#6b7280", foreground="white",
                    font=("Microsoft YaHei UI", 10, "bold"), padding=(18, 9),
                    bordercolor="#6b7280", relief="flat")
        s.map("Stop.TButton", background=[("active", "#565d69")])
        s.configure("TCheckbutton", background=CARD, foreground=TEXT)
        s.configure("Head.TCheckbutton", background=BG, foreground=TEXT)
        s.map("Head.TCheckbutton", background=[("active", BG)])
        s.configure("TCombobox", padding=3)
        s.configure("TSpinbox", padding=3)
        s.configure("TScale", background=CARD)
        s.configure("TRadiobutton", background=CARD, foreground=TEXT)
        s.configure("Horizontal.TProgressbar", troughcolor="#e6e9ef",
                    background=ACCENT, bordercolor="#e6e9ef", lightcolor=ACCENT,
                    darkcolor=ACCENT, thickness=8)

    # ---------------- 界面 ----------------
    def _card(self, parent, **kw):
        f = tk.Frame(parent, bg=CARD, highlightbackground=LINE,
                     highlightthickness=1, bd=0, **kw)
        return f

    def _build_ui(self):
        root = self.root
        root.title(f"{APP_NAME} v{APP_VERSION} · 批量电子骑缝章")
        root.configure(bg=BG)
        root.geometry("1120x800")
        root.minsize(960, 620)

        # 顶部
        head = tk.Frame(root, bg=BG)
        head.pack(fill="x", padx=20, pady=(14, 6))
        tk.Label(head, text="PDF 电子骑缝章", bg=BG, fg=TEXT,
                 font=FONT_H).pack(side="left")
        tk.Label(head, text="  批量按页数均分印章，翻页即合为一枚完整的章",
                 bg=BG, fg=MUTED, font=FONT).pack(side="left", pady=(4, 0))
        ttk.Button(head, text="检查更新", style="Tool.TButton",
                   command=lambda: self._check_update(manual=True)).pack(
            side="right")
        ttk.Button(head, text="使用引导", style="Tool.TButton",
                   command=self.show_guide).pack(side="right", padx=(0, 6))
        ttk.Button(head, text="印章制作", style="Tool.TButton",
                   command=self.open_seal_maker).pack(side="right",
                                                       padx=(0, 6))
        ttk.Checkbutton(head, text="窗口置顶", variable=self.v_topmost,
                        style="Head.TCheckbutton",
                        command=self.apply_topmost).pack(side="right",
                                                         padx=(0, 10))

        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True, padx=20, pady=(4, 8))
        body.columnconfigure(0, weight=0, minsize=400)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=CARD, width=400)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_propagate(False)

        canvas = tk.Canvas(left, bg=CARD, highlightthickness=0, width=384)
        vsb = ttk.Scrollbar(left, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        inner = tk.Frame(canvas, bg=CARD, width=380)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>",
                   lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfigure(win, width=e.width))

        def on_wheel(e):
            if inner.winfo_reqheight() > canvas.winfo_height():
                canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
        for w in (canvas, inner):
            w.bind("<MouseWheel>", on_wheel)

        self._build_left(inner)

        right = self._card(body)
        right.grid(row=0, column=1, sticky="nsew")
        self._build_right(right)

        # 底部状态栏
        foot = tk.Frame(root, bg=BG)
        foot.pack(fill="x", padx=20, pady=(0, 14))
        self.status = tk.Label(foot, text="就绪", bg=BG, fg=MUTED, font=FONT,
                               anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(foot, mode="determinate", length=240)
        self.progress.pack(side="left", padx=(10, 14))
        self.start_btn = ttk.Button(foot, text="开始盖章",
                                    style="Accent.TButton",
                                    command=self.start_stamp)
        self.start_btn.pack(side="right")

    def _build_left(self, parent):
        pad = 16

        # ---- 印章 ----
        tk.Label(parent, text="印章图片", bg=CARD, fg=TEXT,
                 font=FONT_B).pack(anchor="w", padx=pad, pady=(14, 6))
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", padx=pad)
        self.seal_box = tk.Label(row, bg="#f6f7fa", width=9, height=5,
                                 text="未选择", fg=MUTED, font=FONT,
                                 bd=0, highlightbackground=LINE,
                                 highlightthickness=1)
        self.seal_box.pack(side="left")
        col = tk.Frame(row, bg=CARD)
        col.pack(side="left", fill="x", expand=True, padx=(12, 0))
        ttk.Button(col, text="选择印章图片…", style="Tool.TButton",
                   command=self.choose_seal).pack(anchor="w")
        self.seal_tip = tk.Label(col, text="推荐透明背景 PNG，直径 40~42mm",
                                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8),
                                 wraplength=220, justify="left")
        self.seal_tip.pack(anchor="w", pady=(6, 0))

        bgrow = tk.Frame(parent, bg=CARD)
        bgrow.pack(fill="x", padx=pad, pady=(8, 0))
        tk.Label(bgrow, text="印章背景", bg=CARD, fg=TEXT, font=FONT).pack(
            side="left")
        self.v_seal_bg = tk.StringVar(value="自动去白底")
        bgcb = ttk.Combobox(bgrow, textvariable=self.v_seal_bg, state="readonly",
                            width=11,
                            values=["自动去白底", "去白底", "仅保留红色", "不处理"])
        bgcb.pack(side="left", padx=(8, 0))
        bgcb.bind("<<ComboboxSelected>>", self.on_seal_bg)
        tk.Label(bgrow, text="（白底/照片章可自动变透明）", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(side="left", padx=(6, 0))

        self.v_trim = tk.BooleanVar(value=True)
        ttk.Checkbutton(parent, text="自动裁掉印章四周空白（避免分条偏移）",
                        variable=self.v_trim,
                        command=self.on_seal_bg).pack(anchor="w", padx=pad,
                                                      pady=(6, 0))

        ttk.Separator(parent, orient="horizontal").pack(fill="x", padx=pad,
                                                        pady=12)

        # ---- 文件 ----
        hdr = tk.Frame(parent, bg=CARD)
        hdr.pack(fill="x", padx=pad)
        tk.Label(hdr, text="PDF 文件", bg=CARD, fg=TEXT,
                 font=FONT_B).pack(side="left")
        self.file_count = tk.Label(hdr, text="0 份", bg=CARD, fg=MUTED,
                                   font=FONT)
        self.file_count.pack(side="right")

        lb_frame = tk.Frame(parent, bg=CARD)
        lb_frame.pack(fill="both", expand=True, padx=pad, pady=(6, 0))
        self.listbox = tk.Listbox(lb_frame, activestyle="none", bd=0,
                                  height=7,
                                  highlightthickness=1,
                                  highlightbackground=LINE,
                                  highlightcolor=LINE, bg="#fbfcfe",
                                  selectbackground="#f4e3e1",
                                  selectforeground=TEXT, font=FONT,
                                  exportselection=False)
        sb = ttk.Scrollbar(lb_frame, orient="vertical",
                           command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self.on_select)
        self.listbox.bind("<Double-Button-1>", lambda e: self.render_preview())
        self.listbox.bind("<ButtonPress-1>", self._on_drag_start)
        self.listbox.bind("<B1-Motion>", self._on_drag_motion)
        self.listbox.bind("<ButtonRelease-1>", self._on_drag_end)

        btns = tk.Frame(parent, bg=CARD)
        btns.pack(fill="x", padx=pad, pady=(8, 0))
        for text, cmd in (("添加文件", self.add_files),
                          ("添加目录", self.add_folder),
                          ("移除", self.remove_selected),
                          ("清空", self.clear_files)):
            ttk.Button(btns, text=text, style="Tool.TButton",
                       width=7, command=cmd).pack(side="left", padx=(0, 6))
        btns2 = tk.Frame(parent, bg=CARD)
        btns2.pack(fill="x", padx=pad, pady=(6, 0))
        ttk.Button(btns2, text="为选中指定印章…", style="Tool.TButton",
                   command=self.assign_seal).pack(side="left")
        ttk.Button(btns2, text="恢复默认章", style="Tool.TButton",
                   command=self.clear_assign).pack(side="left", padx=(6, 0))
        ttk.Button(btns2, text="输入密码…", style="Tool.TButton",
                   command=self.ask_password_selected).pack(side="left",
                                                             padx=(6, 0))
        tk.Label(parent, text="拖入 PDF/文件夹/印章图片即可添加；拖动列表可调整顺序",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8),
                 wraplength=330, justify="left").pack(
            anchor="w", padx=pad, pady=(6, 0))

        ttk.Separator(parent, orient="horizontal").pack(fill="x", padx=pad,
                                                        pady=12)

        # ---- 参数 ----
        phdr = tk.Frame(parent, bg=CARD)
        phdr.pack(fill="x", padx=pad)
        tk.Label(phdr, text="盖章设置", bg=CARD, fg=TEXT,
                 font=FONT_B).pack(side="left")
        ttk.Button(phdr, text="删除", style="Tool.TButton", width=4,
                   command=self.del_preset).pack(side="right")
        ttk.Button(phdr, text="保存方案", style="Tool.TButton", width=7,
                   command=self.save_preset).pack(side="right", padx=(0, 4))
        self.v_preset = tk.StringVar()
        self.preset_cb = ttk.Combobox(phdr, textvariable=self.v_preset,
                                      state="readonly", width=12)
        self.preset_cb.pack(side="right", padx=(0, 6))
        self.preset_cb.bind("<<ComboboxSelected>>", self.apply_preset)
        grid = tk.Frame(parent, bg=CARD)
        grid.pack(fill="x", padx=pad, pady=(8, 0))
        grid.columnconfigure(2, weight=1)

        self.v_side = tk.StringVar(value="右侧")
        self.v_size = tk.StringVar(value="42")
        self.v_margin = tk.StringVar(value="0")
        self.v_pos = tk.DoubleVar(value=0.5)
        self.v_group = tk.StringVar(value="0")
        self.v_opacity = tk.DoubleVar(value=1.0)
        self.v_reverse = tk.BooleanVar(value=False)
        self.v_pages = tk.StringVar(value="")
        self.v_duplex = tk.BooleanVar(value=False)
        self.v_exists = tk.StringVar(value="自动重命名")

        def lab(r, c, t, pad=0):
            tk.Label(grid, text=t, bg=CARD, fg=TEXT, font=FONT).grid(
                row=r, column=c, sticky="w", pady=4, padx=(pad, 5))

        def unit(r, c, t):
            tk.Label(grid, text=t, bg=CARD, fg=MUTED, font=FONT).grid(
                row=r, column=c, sticky="w", padx=(4, 0))

        lab(0, 0, "位置")
        cb = ttk.Combobox(grid, textvariable=self.v_side, values=["右侧", "左侧"],
                          state="readonly", width=8)
        cb.grid(row=0, column=1, sticky="w")
        cb.bind("<<ComboboxSelected>>", self.schedule_preview)

        lab(0, 3, "直径", pad=16)
        sp = ttk.Spinbox(grid, from_=15, to=90, increment=1, width=6,
                         textvariable=self.v_size, command=self.schedule_preview)
        sp.grid(row=0, column=4, sticky="w")
        sp.bind("<KeyRelease>", self.schedule_preview)
        unit(0, 5, "mm")

        lab(1, 0, "距边")
        sp = ttk.Spinbox(grid, from_=0, to=40, increment=1, width=6,
                         textvariable=self.v_margin, command=self.schedule_preview)
        sp.grid(row=1, column=1, sticky="w")
        sp.bind("<KeyRelease>", self.schedule_preview)
        unit(1, 2, "mm")

        lab(1, 3, "分组", pad=16)
        sp = ttk.Spinbox(grid, from_=0, to=999, increment=1, width=6,
                         textvariable=self.v_group, command=self.schedule_preview)
        sp.grid(row=1, column=4, sticky="w")
        sp.bind("<KeyRelease>", self.schedule_preview)
        unit(1, 5, "页/组")

        # 垂直位置
        prow = tk.Frame(grid, bg=CARD)
        prow.grid(row=2, column=0, columnspan=5, sticky="ew", pady=(6, 2))
        tk.Label(prow, text="垂直位置", bg=CARD, fg=TEXT, font=FONT).pack(
            side="left")
        self.pos_lab = tk.Label(prow, text="50%", bg=CARD, fg=MUTED, font=FONT,
                                width=4, anchor="e")
        self.pos_lab.pack(side="right")
        sc = ttk.Scale(prow, from_=0, to=1, variable=self.v_pos,
                       command=self.on_pos)
        sc.pack(side="left", fill="x", expand=True, padx=(8, 8))

        # 不透明度
        orow = tk.Frame(grid, bg=CARD)
        orow.grid(row=3, column=0, columnspan=5, sticky="ew", pady=(2, 2))
        tk.Label(orow, text="不透明度", bg=CARD, fg=TEXT, font=FONT).pack(
            side="left")
        self.op_lab = tk.Label(orow, text="100%", bg=CARD, fg=MUTED, font=FONT,
                               width=4, anchor="e")
        self.op_lab.pack(side="right")
        sc = ttk.Scale(orow, from_=0.4, to=1.0, variable=self.v_opacity,
                       command=self.on_opacity)
        sc.pack(side="left", fill="x", expand=True, padx=(8, 8))

        ttk.Checkbutton(parent, text="反转分条顺序（页序与章序相反时使用）",
                        variable=self.v_reverse,
                        command=self.schedule_preview).pack(anchor="w",
                                                            padx=pad, pady=(6, 0))

        # 页码范围
        pgrow = tk.Frame(parent, bg=CARD)
        pgrow.pack(fill="x", padx=pad, pady=(8, 0))
        tk.Label(pgrow, text="页码范围", bg=CARD, fg=TEXT, font=FONT).pack(
            side="left")
        self.pages_entry = ttk.Entry(pgrow, textvariable=self.v_pages, width=16)
        self.pages_entry.pack(side="left", padx=(8, 0))
        self.pages_entry.bind("<KeyRelease>", self.schedule_preview)
        tk.Label(parent, text="留空 = 全部页；多个范围用逗号分隔，如 1-3,5,8-",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(
            anchor="w", padx=pad, pady=(4, 0))

        ttk.Checkbutton(parent, text="双面打印（偶数页自动贴到对侧页边）",
                        variable=self.v_duplex,
                        command=self.schedule_preview).pack(anchor="w",
                                                            padx=pad,
                                                            pady=(6, 0))

        exrow = tk.Frame(parent, bg=CARD)
        exrow.pack(fill="x", padx=pad, pady=(6, 0))
        tk.Label(exrow, text="同名文件", bg=CARD, fg=TEXT, font=FONT).pack(
            side="left")
        self.exists_cb = ttk.Combobox(
            exrow, textvariable=self.v_exists, state="readonly", width=10,
            values=["自动重命名", "直接覆盖", "跳过"])
        self.exists_cb.pack(side="left", padx=(8, 0))

        # ---- 输出 ----
        tk.Label(parent, text="输出目录", bg=CARD, fg=TEXT,
                 font=FONT_B).pack(anchor="w", padx=pad, pady=(10, 4))
        self.v_custom_out = tk.BooleanVar(value=False)
        ttk.Checkbutton(parent, text="输出到指定目录（默认与源文件同目录）",
                        variable=self.v_custom_out,
                        command=self.on_outmode).pack(anchor="w", padx=pad)
        orow = tk.Frame(parent, bg=CARD)
        orow.pack(fill="x", padx=pad, pady=(6, 0))
        self.v_outdir = tk.StringVar()
        self.out_entry = ttk.Entry(orow, textvariable=self.v_outdir)
        self.out_entry.pack(side="left", fill="x", expand=True)
        self.browse_btn = ttk.Button(orow, text="浏览…", style="Tool.TButton",
                                     command=self.pick_outdir)
        self.browse_btn.pack(side="left", padx=(6, 0))
        self.out_entry.state(["disabled"])
        self.browse_btn.state(["disabled"])

        # ---- 文件名模板 ----
        trow = tk.Frame(parent, bg=CARD)
        trow.pack(fill="x", padx=pad, pady=(10, 0))
        tk.Label(trow, text="文件名", bg=CARD, fg=TEXT, font=FONT).pack(
            side="left")
        self.v_template = tk.StringVar(value="{name}_骑缝章")
        self.tmpl_cb = ttk.Combobox(
            trow, textvariable=self.v_template, width=22,
            values=["{name}_骑缝章", "{name}_已盖章", "{name}_已盖章_{date}",
                    "{index}_{name}", "{name}_{seal}"])
        self.tmpl_cb.pack(side="left", padx=(8, 0), fill="x", expand=True)
        tk.Label(parent, text="占位符：{name} 原名  {date} 日期  "
                              "{index} 序号  {seal} 印章名",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(
            anchor="w", padx=pad, pady=(4, 0))

    def _build_right(self, parent):
        bar = tk.Frame(parent, bg=CARD)
        bar.pack(fill="x", padx=14, pady=(12, 6))
        ttk.Button(bar, text="◀", width=3, style="Tool.TButton",
                   command=lambda: self.flip_page(-1)).pack(side="left")
        ttk.Button(bar, text="▶", width=3, style="Tool.TButton",
                   command=lambda: self.flip_page(1)).pack(side="left",
                                                          padx=(4, 0))
        self.page_lab = tk.Label(bar, text="第 0 / 0 页", bg=CARD, fg=MUTED,
                                 font=FONT)
        self.page_lab.pack(side="left", padx=10)
        tk.Label(bar, text="预览", bg=CARD, fg=MUTED,
                 font=FONT).pack(side="right")

        tools = tk.Frame(parent, bg=CARD)
        tools.pack(fill="x", padx=14, pady=(0, 6))

        def tool_btn(text, cmd):
            b = tk.Button(tools, text=text, command=cmd, relief="flat",
                          bg="#f4f6f9", fg=TEXT, activebackground="#e8ecf2",
                          activeforeground=TEXT, font=FONT, padx=10, pady=4,
                          bd=0, cursor="hand2")
            b.pack(side="left", padx=(0, 6))
            return b

        self.btn_place_seal = tool_btn("放置印章", self.toggle_place_seal)
        self.btn_place_sign = tool_btn("手写签名", self.open_sign_pad)
        self.btn_type_sign = tool_btn("输入签名", self.place_typed_sign)
        tk.Label(tools, text="宽", bg=CARD, fg=MUTED,
                 font=FONT).pack(side="left", padx=(6, 2))
        self.v_place_w = tk.StringVar(value="")
        self.place_w_entry = tk.Entry(tools, textvariable=self.v_place_w,
                                      width=5, font=FONT, justify="center",
                                      relief="solid", bd=1,
                                      highlightthickness=0)
        self.place_w_entry.pack(side="left")
        self.place_w_entry.bind("<Return>", self.apply_place_width)
        self.place_w_entry.bind("<FocusOut>", self.apply_place_width)
        tk.Label(tools, text="mm", bg=CARD, fg=MUTED,
                 font=FONT).pack(side="left", padx=(3, 0))
        self.btn_place_del = tk.Button(
            tools, text="删除所选", command=self.delete_selected_place,
            relief="flat", bg="#f4f6f9", fg=ACCENT,
            activebackground="#e8ecf2", activeforeground=ACCENT, font=FONT,
            padx=10, pady=4, bd=0, cursor="hand2")
        self.btn_place_del.pack(side="right")
        self._sync_place_controls()

        wrap = tk.Frame(parent, bg="#dfe3ea")
        wrap.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self.canvas = tk.Canvas(wrap, bg="#dfe3ea", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.schedule_preview())
        self.canvas.bind("<Button-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._on_canvas_release())

        self.hint = tk.Label(parent, text="添加 PDF 后在此预览盖章效果",
                             bg=CARD, fg=MUTED, font=FONT)
        self.hint.place(relx=0.5, rely=0.5, anchor="center")

    # ---------------- 配置 ----------------
    def _load_config(self):
        try:
            cfg = json.loads(CONFIG_FILE.read_text("utf-8"))
        except Exception:
            return
        self.v_side.set(cfg.get("side", "右侧"))
        self.v_size.set(str(cfg.get("size", 42)))
        self.v_margin.set(str(cfg.get("margin", 0)))
        self.v_pos.set(cfg.get("pos", 0.5))
        self.pos_lab.config(text=f"{int(self.v_pos.get() * 100)}%")
        self.v_group.set(str(cfg.get("group", 0)))
        self.v_opacity.set(cfg.get("opacity", 1.0))
        self.op_lab.config(text=f"{int(self.v_opacity.get() * 100)}%")
        self.v_reverse.set(cfg.get("reverse", False))
        self.v_pages.set(cfg.get("pages", ""))
        self.v_duplex.set(bool(cfg.get("duplex", False)))
        self.v_exists.set(cfg.get("on_exists", "自动重命名"))
        if self.v_exists.get() not in ("自动重命名", "直接覆盖", "跳过"):
            self.v_exists.set("自动重命名")
        self.v_seal_bg.set(cfg.get("seal_bg", "自动去白底"))
        self.v_trim.set(bool(cfg.get("trim", True)))
        self.v_template.set(cfg.get("template", "{name}_骑缝章"))
        self.presets = cfg.get("presets", {}) or {}
        self._refresh_preset_list()
        self.v_outdir.set(cfg.get("outdir", ""))
        self.v_custom_out.set(bool(cfg.get("outdir")))
        if cfg.get("outdir"):
            self.out_entry.state(["!disabled"])
            self.browse_btn.state(["!disabled"])
        self._guide_seen = bool(cfg.get("guide_seen", False))
        self.v_topmost.set(bool(cfg.get("topmost", False)))
        self.apply_topmost()

    def _save_config(self):
        outdir = self.v_outdir.get().strip() if self.v_custom_out.get() else ""
        cfg = dict(side=self.v_side.get(), size=self.v_size.get(),
                   margin=self.v_margin.get(), pos=self.v_pos.get(),
                   group=self.v_group.get(), opacity=self.v_opacity.get(),
                   reverse=self.v_reverse.get(),
                   pages=self.v_pages.get(),
                   duplex=self.v_duplex.get(),
                   on_exists=self.v_exists.get(),
                   seal_bg=self.v_seal_bg.get(),
                   trim=self.v_trim.get(),
                   template=self.v_template.get(),
                   presets=self.presets,
                   outdir=outdir,
                   topmost=bool(self.v_topmost.get()),
                   guide_seen=bool(self._guide_seen))
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                                   "utf-8")
        except Exception:
            pass

    # ---------------- 方案 ----------------
    def _refresh_preset_list(self):
        self.preset_cb["values"] = sorted(self.presets)

    def _collect_params(self):
        return dict(side=self.v_side.get(), size=self.v_size.get(),
                    margin=self.v_margin.get(), pos=self.v_pos.get(),
                    group=self.v_group.get(), opacity=self.v_opacity.get(),
                    reverse=self.v_reverse.get(),
                    pages=self.v_pages.get(),
                    duplex=self.v_duplex.get(),
                    on_exists=self.v_exists.get(),
                    template=self.v_template.get())

    def save_preset(self):
        name = simpledialog.askstring("保存方案", "方案名称：", parent=self.root)
        if not name:
            return
        name = name.strip()
        if not name:
            return
        self.presets[name] = self._collect_params()
        self._refresh_preset_list()
        self.v_preset.set(name)
        self._save_config()
        self.status.config(text=f"已保存方案「{name}」")

    def del_preset(self):
        name = self.v_preset.get()
        if not name or name not in self.presets:
            messagebox.showinfo("提示", "请先在下拉框中选择要删除的方案。")
            return
        if not messagebox.askyesno("删除方案", f"确定删除方案「{name}」？"):
            return
        self.presets.pop(name, None)
        self.v_preset.set("")
        self._refresh_preset_list()
        self._save_config()
        self.status.config(text=f"已删除方案「{name}」")

    def apply_preset(self, _=None):
        name = self.v_preset.get()
        p = self.presets.get(name)
        if not p:
            return
        self.v_side.set(p.get("side", self.v_side.get()))
        self.v_size.set(str(p.get("size", self.v_size.get())))
        self.v_margin.set(str(p.get("margin", self.v_margin.get())))
        self.v_pos.set(float(p.get("pos", self.v_pos.get())))
        self.pos_lab.config(text=f"{int(float(self.v_pos.get()) * 100)}%")
        self.v_group.set(str(p.get("group", self.v_group.get())))
        self.v_opacity.set(float(p.get("opacity", self.v_opacity.get())))
        self.op_lab.config(text=f"{int(float(self.v_opacity.get()) * 100)}%")
        self.v_reverse.set(bool(p.get("reverse", False)))
        self.v_pages.set(str(p.get("pages", "")))
        self.v_duplex.set(bool(p.get("duplex", False)))
        if p.get("on_exists") in ("自动重命名", "直接覆盖", "跳过"):
            self.v_exists.set(p["on_exists"])
        if p.get("template"):
            self.v_template.set(p["template"])
        self.schedule_preview()
        self.status.config(text=f"已应用方案「{name}」")

    # ---------------- 事件 ----------------
    def on_pos(self, _=None):
        self.pos_lab.config(text=f"{int(float(self.v_pos.get()) * 100)}%")
        self.schedule_preview()

    def on_opacity(self, _=None):
        self.op_lab.config(text=f"{int(float(self.v_opacity.get()) * 100)}%")
        self.schedule_preview()

    def on_outmode(self):
        if self.v_custom_out.get():
            self.out_entry.state(["!disabled"])
            self.browse_btn.state(["!disabled"])
            if not self.v_outdir.get().strip():
                self.pick_outdir()
        else:
            self.out_entry.state(["disabled"])
            self.browse_btn.state(["disabled"])

    def pick_outdir(self):
        d = filedialog.askdirectory(title="选择输出目录")
        if d:
            self.v_outdir.set(d)
        elif not self.v_outdir.get().strip():
            self.v_custom_out.set(False)
            self.out_entry.state(["disabled"])
            self.browse_btn.state(["disabled"])

    def on_select(self, _=None):
        sel = self.listbox.curselection()
        if sel:
            self.sel_idx = sel[0]
            self.page_idx = 0
            self.schedule_preview()

    def flip_page(self, d):
        if not self.pdfs:
            return
        n = self.page_counts.get(self.pdfs[self.sel_idx], 1)
        self.page_idx = max(0, min(self.page_idx + d, n - 1))
        self.render_preview()

    # ---------------- 文件 ----------------
    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="选择 PDF 文件", filetypes=[("PDF 文件", "*.pdf")])
        self._add_paths([Path(p) for p in paths])

    def add_folder(self):
        d = filedialog.askdirectory(title="选择包含 PDF 的文件夹")
        if not d:
            return
        self._add_paths(sorted(p for p in Path(d).iterdir()
                               if p.suffix.lower() == ".pdf"))

    # ---------------- 密码与打开 ----------------
    @staticmethod
    def _key(p):
        return str(Path(p).resolve()).lower()

    def _check_pdf_password(self, p, pw):
        doc = pymupdf.open(p)
        try:
            return (not doc.needs_pass) or bool(doc.authenticate(pw))
        finally:
            doc.close()

    def _ask_password(self, p):
        retry = False
        while True:
            msg = (f"密码不正确，请重新输入「{p.name}」的打开密码："
                   if retry else f"「{p.name}」已加密，请输入打开密码：")
            pw = simpledialog.askstring("需要密码", msg, show="*",
                                        parent=self.root)
            if pw is None:
                return None
            if self._check_pdf_password(p, pw):
                return pw
            retry = True

    def _open_pdf(self, p, ask=False):
        """打开 PDF；加密时用已记住的密码解锁，ask 为真则弹窗询问。"""
        key = self._key(p)
        doc = pymupdf.open(p)
        if not doc.needs_pass:
            return doc, self.pdf_passwords.get(key)
        pw = self.pdf_passwords.get(key)
        if pw is not None and doc.authenticate(pw):
            return doc, pw
        doc.close()
        if not ask:
            raise PasswordRequired("该 PDF 已加密，需要输入密码")
        pw = self._ask_password(p)
        if pw is None:
            raise PasswordCancelled()
        doc = pymupdf.open(p)
        if doc.needs_pass and not doc.authenticate(pw):
            doc.close()
            raise PasswordRequired("PDF 密码不正确")
        self.pdf_passwords[key] = pw
        return doc, pw

    def ask_password_selected(self):
        if not self.pdfs:
            return
        sel = list(self.listbox.curselection())
        if not sel:
            messagebox.showinfo("提示", "请先在列表中选择加密的 PDF 文件。")
            return
        targets = []
        for i in sel:
            p = self.pdfs[i]
            try:
                if seal_pdf.pdf_needs_password(p):
                    targets.append(p)
            except Exception:
                continue
        if not targets:
            messagebox.showinfo("提示", "所选 PDF 没有加密，无需输入密码。")
            return
        changed = 0
        for p in targets:
            pw = self._ask_password(p)
            if pw is None:
                continue
            self.pdf_passwords[self._key(p)] = pw
            try:
                doc = pymupdf.open(p)
                try:
                    if doc.needs_pass and doc.authenticate(pw):
                        self.page_counts[p] = doc.page_count
                finally:
                    doc.close()
            except Exception:
                pass
            changed += 1
        if changed:
            self._refresh_list_labels()
            self.status.config(text=f"已解锁 {changed} 个加密 PDF")
            self.schedule_preview()

    def _add_paths(self, paths):
        existing = {self._key(p) for p in self.pdfs}
        added = 0
        for p in paths:
            key = self._key(p)
            if key in existing:
                continue
            try:
                doc, pw = self._open_pdf(p, ask=True)
            except PasswordCancelled:
                continue
            except Exception:
                continue
            try:
                n = doc.page_count
            finally:
                doc.close()
            if pw is not None:
                self.pdf_passwords[key] = pw
            existing.add(key)
            self.pdfs.append(p)
            self.page_counts[p] = n
            self.listbox.insert("end", self._list_label(p))
            added += 1
        if added:
            self.sel_idx = len(self.pdfs) - 1 if not self.listbox.curselection() \
                else self.sel_idx
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(self.sel_idx)
            self.page_idx = 0
            self.schedule_preview()
        self._update_count()
        return added

    def remove_selected(self):
        sel = list(self.listbox.curselection())
        for i in reversed(sel):
            p = self.pdfs.pop(i)
            key = self._key(p)
            self.page_counts.pop(p, None)
            self.seal_assign.pop(key, None)
            self.pdf_passwords.pop(key, None)
            self.listbox.delete(i)
        if self.pdfs:
            self.sel_idx = min(self.sel_idx, len(self.pdfs) - 1)
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(self.sel_idx)
            self.page_idx = 0
        self._update_count()
        self.schedule_preview()

    def clear_files(self):
        self.pdfs.clear()
        self.page_counts.clear()
        self.seal_assign.clear()
        self.pdf_passwords.clear()
        self.listbox.delete(0, "end")
        self._update_count()
        self.schedule_preview()

    def _list_label(self, p):
        n = self.page_counts.get(p, 0)
        key = self._key(p)
        lock = "  ·  加密" if key in self.pdf_passwords else ""
        mark = "  ✱ 单独印章" if key in self.seal_assign else ""
        return f"  {p.name}    ·  {n} 页{lock}{mark}"

    # ---------------- 拖动排序 ----------------
    def _on_drag_start(self, event):
        if not self.pdfs:
            self._drag_idx = None
            return
        self._drag_idx = self.listbox.nearest(event.y)
        self._drag_start_y = event.y
        self._drag_moved = False

    def _on_drag_motion(self, event):
        if self._drag_idx is None or len(self.pdfs) < 2:
            return
        if abs(event.y - self._drag_start_y) < 6 and not self._drag_moved:
            return
        h = self.listbox.winfo_height()
        if event.y < 12:
            self.listbox.yview_scroll(-1, "units")
        elif event.y > h - 12:
            self.listbox.yview_scroll(1, "units")
        if event.y < 0 or event.y > h:
            return "break"
        target = self.listbox.nearest(event.y)
        if target != self._drag_idx:
            self._move_pdf(self._drag_idx, target)
            self._drag_idx = target
            self._drag_moved = True
            self.status.config(
                text=f"调整顺序：{self.pdfs[target].name} 第 {target + 1} 位")
        return "break"

    def _on_drag_end(self, event):
        if self._drag_idx is None:
            return
        moved = self._drag_moved
        idx = self._drag_idx
        self._drag_idx = None
        self._drag_moved = False
        if moved and self.pdfs:
            self.sel_idx = max(0, min(idx, len(self.pdfs) - 1))
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(self.sel_idx)
            self.listbox.activate(self.sel_idx)
            self.page_idx = 0
            self.schedule_preview()
            return "break"

    def _move_pdf(self, src, dst):
        if src == dst or not (0 <= src < len(self.pdfs)) \
                or not (0 <= dst < len(self.pdfs)):
            return
        self.pdfs.insert(dst, self.pdfs.pop(src))
        label = self.listbox.get(src)
        self.listbox.delete(src)
        self.listbox.insert(dst, label)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(dst)
        self.listbox.activate(dst)
        self.listbox.see(dst)
        self.sel_idx = dst

    def _refresh_list_labels(self):
        for i, p in enumerate(self.pdfs):
            self.listbox.delete(i)
            self.listbox.insert(i, self._list_label(p))
        if self.pdfs:
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(min(self.sel_idx, len(self.pdfs) - 1))

    def assign_seal(self):
        sel = list(self.listbox.curselection())
        if not sel:
            messagebox.showinfo("提示", "请先在列表中选择要指定印章的 PDF。")
            return
        path = filedialog.askopenfilename(
            title="选择该文件使用的印章",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff"),
                       ("所有文件", "*.*")])
        if not path:
            return
        try:
            seal_pdf.load_seal(path)
        except Exception as e:
            messagebox.showerror("无法读取图片", str(e))
            return
        for i in sel:
            self.seal_assign[str(self.pdfs[i].resolve()).lower()] = path
        self._refresh_list_labels()
        self.strip_cache.clear()
        self.status.config(text=f"已为 {len(sel)} 个文件指定印章：{Path(path).name}")
        self.schedule_preview()

    def clear_assign(self):
        sel = list(self.listbox.curselection())
        if not sel:
            self.seal_assign.clear()
            self.status.config(text="已恢复所有文件使用默认印章")
        else:
            for i in sel:
                self.seal_assign.pop(str(self.pdfs[i].resolve()).lower(), None)
            self.status.config(text="已恢复所选文件使用默认印章")
        self._refresh_list_labels()
        self.strip_cache.clear()
        self.schedule_preview()

    def _update_count(self):
        self.file_count.config(text=f"{len(self.pdfs)} 份")

    # ---------------- 拖拽 ----------------
    def _setup_dnd(self):
        if not DND or not hasattr(self.root, "drop_target_register"):
            return
        stack = [self.root]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self.on_drop)
            except Exception:
                pass
        for w in (self.listbox, self.canvas):
            w.dnd_bind("<<DropEnter>>", lambda e: self.set_drop_glow(True))
            w.dnd_bind("<<DropLeave>>", lambda e: self.set_drop_glow(False))

    def set_drop_glow(self, on):
        self.listbox.config(highlightbackground=ACCENT if on else LINE,
                            highlightcolor=ACCENT if on else LINE)
        self.canvas.config(bg="#ece0dd" if on else "#dfe3ea")
        if on:
            self.status.config(text="松开鼠标即可添加")

    def on_drop(self, event):
        self.set_drop_glow(False)
        try:
            paths = [Path(p) for p in self.root.tk.splitlist(event.data)]
        except Exception:
            paths = [Path(p.strip("{}")) for p in str(event.data).split()]

        pdfs, imgs = [], []
        for p in paths:
            if p.is_dir():
                pdfs.extend(sorted(q for q in p.iterdir()
                                   if q.is_file()
                                   and q.suffix.lower() == ".pdf"))
            elif p.suffix.lower() == ".pdf":
                pdfs.append(p)
            elif p.suffix.lower() in self.IMG_EXTS:
                imgs.append(p)

        added = self._add_paths(pdfs) if pdfs else 0
        if imgs:
            self.set_seal(str(imgs[0]))

        if pdfs or imgs:
            parts = []
            if added:
                parts.append(f"已添加 {added} 个 PDF")
            if imgs:
                parts.append(f"印章：{imgs[0].name}")
            self.status.config(text="，".join(parts) or "没有可添加的新文件")
        else:
            self.status.config(text="只支持 PDF 文件、文件夹或印章图片")

    # ---------------- 印章 ----------------
    IMG_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")

    def choose_seal(self):
        path = filedialog.askopenfilename(
            title="选择印章图片",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff"),
                       ("所有文件", "*.*")])
        if path:
            self.set_seal(path)

    def set_seal(self, path):
        try:
            seal_pdf.load_seal(path)
        except Exception as e:
            messagebox.showerror("无法读取图片", str(e))
            return
        self.seal_path = str(path)
        self.seal_img = True
        self.seal_cache.clear()
        self.strip_cache.clear()
        img = self.current_seal()
        self._show_thumb(img)
        self.seal_tip.config(text=self._seal_caption(str(path), img))
        self.schedule_preview()

    BG_MODES = {"自动去白底": "auto", "去白底": "white",
                "仅保留红色": "red", "不处理": "none"}

    def _seal_mode(self):
        return self.BG_MODES.get(self.v_seal_bg.get(), "auto")

    def on_seal_bg(self, _=None):
        self.seal_cache.clear()
        self.strip_cache.clear()
        if self.seal_path:
            img = self.current_seal()
            self._show_thumb(img)
            self.seal_tip.config(text=self._seal_caption(self.seal_path, img))
        self.schedule_preview()

    def _processed(self, path, opacity=None):
        """加载并处理（背景/裁边/不透明度）印章图片，带缓存。"""
        if opacity is None:
            opacity = round(float(self.v_opacity.get()), 2)
        mode = self._seal_mode()
        trim = bool(self.v_trim.get())
        key = (str(path), mode, opacity, trim)
        if key not in self.seal_cache:
            if len(self.seal_cache) > 16:
                self.seal_cache.clear()
                self.strip_cache.clear()
            img = seal_pdf.prepare_seal(seal_pdf.load_seal(path), mode=mode,
                                        trim=trim)
            if opacity < 1.0:
                a = img.getchannel("A").point(lambda v: int(v * opacity))
                img.putalpha(a)
            self.seal_cache[key] = img
        return self.seal_cache[key]

    def _seal_caption(self, path, img):
        name = Path(path).name
        if len(name) > 26:
            name = name[:23] + "…"
        parts = []
        if self._seal_mode() != "none":
            parts.append(self.v_seal_bg.get())
        if self.v_trim.get():
            parts.append("已裁边")
        extra = ("\n" + " · ".join(parts)) if parts else ""
        return f"{name}\n{img.width} × {img.height}{extra}"

    def _show_thumb(self, img):
        t = img.copy()
        t.thumbnail((86, 86), Image.LANCZOS)
        bg = Image.new("RGBA", t.size, (255, 255, 255, 255))
        bg.alpha_composite(t)
        self._thumb_photo = ImageTk.PhotoImage(bg.convert("RGB"))
        self.seal_box.config(image=self._thumb_photo, text="", width=0, height=0)

    def current_seal(self):
        """按当前背景处理与不透明度返回默认印章图片。"""
        if not self.seal_path:
            return None
        return self._processed(self.seal_path)

    def seal_for(self, pdf):
        """返回某份 PDF 应使用的印章图片（优先单独指定）。"""
        sp = self.seal_assign.get(str(Path(pdf).resolve()).lower())
        if sp:
            return self._processed(sp)
        return self.current_seal()

    # ---------------- 单页签章 / 手写签名 ----------------
    def _update_place_ui(self):
        for btn, on in (
                (self.btn_place_seal, self._place_mode == "seal"),
                (self.btn_place_sign,
                 self._place_mode == "sign" and self._sign_btn == "pad"),
                (self.btn_type_sign,
                 self._place_mode == "sign" and self._sign_btn == "type")):
            btn.config(bg=ACCENT if on else "#f4f6f9",
                       fg="white" if on else TEXT,
                       activebackground=ACCENT_DARK if on else "#e8ecf2",
                       activeforeground="white" if on else TEXT)

    def _sync_place_controls(self):
        p = self._sel_place
        has = p is not None and p in self.placements
        self.place_w_entry.config(state="normal" if has else "disabled")
        self.btn_place_del.config(state="normal" if has else "disabled")
        try:
            focused = self.root.focus_get()
        except Exception:
            focused = None
        if has and focused is not self.place_w_entry:
            self.v_place_w.set(f"{p.width:g}")

    def toggle_place_seal(self):
        if self._place_mode == "seal":
            self._place_mode = None
            self._update_place_ui()
            return
        if not self.pdfs:
            messagebox.showinfo("提示", "请先添加要处理的 PDF 文件。")
            return
        if not self.seal_path and not self.seal_assign:
            messagebox.showinfo("提示", "请先选择印章图片。")
            return
        self._place_mode = "seal"
        self._update_place_ui()
        self.status.config(text="点击预览页上的位置放置整枚印章，可拖动调整")

    def _accept_sign(self, img, tip, source):
        self._sign_img = img
        self._sign_btn = source
        self._place_mode = "sign"
        self._update_place_ui()
        self.status.config(text=tip)

    def open_sign_pad(self):
        if not self.pdfs:
            messagebox.showinfo("提示", "请先添加要处理的 PDF 文件。")
            return
        win = tk.Toplevel(self.root)
        win.title("手写签名")
        win.configure(bg=CARD)
        win.transient(self.root)
        win.resizable(False, False)
        tk.Label(win, text="用鼠标在下方空白处书写姓名", bg=CARD, fg=MUTED,
                 font=FONT).pack(anchor="w", padx=14, pady=(12, 6))
        cw, chh = 560, 200
        pad = tk.Canvas(win, width=cw, height=chh, bg="white",
                        highlightthickness=1, highlightbackground=LINE,
                        cursor="pencil")
        pad.pack(padx=14)
        strokes = []
        cur = []

        def down(e):
            cur.clear()
            cur.append((e.x, e.y))
            strokes.append(cur)

        def move(e):
            if not cur:
                return
            cur.append((e.x, e.y))
            pad.create_line(cur[-2], cur[-1], fill="#141414", width=4,
                            capstyle="round", joinstyle="round")

        def clear():
            strokes.clear()
            cur.clear()
            pad.delete("all")

        pad.bind("<Button-1>", down)
        pad.bind("<B1-Motion>", move)
        pad.bind("<ButtonRelease-1>", lambda e: cur.clear())

        def ok():
            if not any(len(s) >= 2 for s in strokes):
                messagebox.showinfo("提示", "请先书写签名。", parent=win)
                return
            k = 2
            img = Image.new("RGBA", (cw * k, chh * k), (0, 0, 0, 0))
            dr = ImageDraw.Draw(img)
            for s in strokes:
                pts = [(x * k, y * k) for x, y in s]
                if len(pts) == 1:
                    x, y = pts[0]
                    dr.ellipse((x - 4, y - 4, x + 4, y + 4),
                               fill=(20, 20, 20, 255))
                else:
                    dr.line(pts, fill=(20, 20, 20, 255), width=8,
                            joint="curve")
            img = seal_pdf.trim_seal(img)
            win.destroy()
            self._accept_sign(img, "点击预览页上的位置放置签名，可拖动调整", "pad")

        btns = tk.Frame(win, bg=CARD)
        btns.pack(fill="x", padx=14, pady=12)
        ttk.Button(btns, text="清除", style="Tool.TButton",
                   command=clear).pack(side="left")
        ttk.Button(btns, text="确定", style="Accent.TButton",
                   command=ok).pack(side="right")
        ttk.Button(btns, text="取消", style="Tool.TButton",
                   command=win.destroy).pack(side="right", padx=(0, 8))

    def place_typed_sign(self):
        if not self.pdfs:
            messagebox.showinfo("提示", "请先添加要处理的 PDF 文件。")
            return
        fonts = seal_pdf.available_sign_fonts()
        if not fonts:
            name = simpledialog.askstring("输入签名", "请输入姓名：",
                                          parent=self.root)
            if name is None:
                return
            try:
                img = seal_pdf.make_text_signature(name)
            except Exception as e:
                messagebox.showerror("无法生成签名", str(e))
                return
            self._accept_sign(img, "签名已生成：点击预览页上的位置放置", "type")
            return
        keys = [k for k, _l, _p in fonts]
        labels = [l for _k, l, _p in fonts]
        win = tk.Toplevel(self.root)
        win.title("输入签名")
        win.configure(bg=CARD)
        win.transient(self.root)
        win.resizable(False, False)
        row = tk.Frame(win, bg=CARD)
        row.pack(fill="x", padx=14, pady=(12, 0))
        tk.Label(row, text="姓名", bg=CARD, fg=MUTED,
                 font=FONT).pack(side="left")
        name_var = tk.StringVar()
        ent = tk.Entry(row, textvariable=name_var, font=FONT, width=14,
                       relief="solid", bd=1, highlightthickness=0)
        ent.pack(side="left", padx=(6, 12))
        tk.Label(row, text="字体", bg=CARD, fg=MUTED,
                 font=FONT).pack(side="left")
        font_var = tk.StringVar()
        default_label = next(
            (l for k, l in zip(keys, labels) if k == self._sign_font_key),
            labels[0])
        font_var.set(default_label)
        cb = ttk.Combobox(row, textvariable=font_var, values=labels,
                          state="readonly", width=10, font=FONT)
        cb.pack(side="left", padx=(6, 0))
        pv = tk.Canvas(win, width=360, height=110, bg="#fffaf7",
                       highlightthickness=1, highlightbackground=LINE)
        pv.pack(padx=14, pady=(10, 0))

        def current_key():
            return keys[labels.index(font_var.get())] \
                if font_var.get() in labels else keys[0]

        def refresh(*_):
            pv.delete("all")
            name = name_var.get().strip()
            if not name:
                pv.create_text(180, 55, text="输入姓名后这里预览签名字体",
                               fill=MUTED, font=FONT)
                return
            try:
                img = seal_pdf.make_text_signature(name, font=current_key())
            except Exception as e:
                pv.create_text(180, 55, text=str(e), fill=ACCENT, font=FONT,
                               width=330)
                return
            t = img.copy()
            t.thumbnail((336, 98), Image.LANCZOS)
            bg = Image.new("RGBA", t.size, (255, 255, 255, 255))
            bg.alpha_composite(t)
            self._sign_prev_img = ImageTk.PhotoImage(bg.convert("RGB"))
            pv.create_image(180, 55, image=self._sign_prev_img,
                            anchor="center")

        name_var.trace_add("write", refresh)
        font_var.trace_add("write", refresh)

        def ok():
            name = name_var.get().strip()
            if not name:
                messagebox.showinfo("提示", "请输入姓名。", parent=win)
                return
            try:
                img = seal_pdf.make_text_signature(name, font=current_key())
            except Exception as e:
                messagebox.showerror("无法生成签名", str(e), parent=win)
                return
            self._sign_font_key = current_key()
            label = font_var.get()
            win.destroy()
            self._accept_sign(
                img, f"签名（{label}）已生成：点击预览页上的位置放置", "type")

        btns = tk.Frame(win, bg=CARD)
        btns.pack(fill="x", padx=14, pady=12)
        ttk.Button(btns, text="确定", style="Accent.TButton",
                   command=ok).pack(side="right")
        ttk.Button(btns, text="取消", style="Tool.TButton",
                   command=win.destroy).pack(side="right", padx=(0, 8))
        ent.bind("<Return>", lambda e: ok())
        refresh()
        ent.focus_set()

    def _place_bbox(self, p):
        g = self._preview_geom
        if not g or p.page != self.page_idx:
            return None
        scale = g["w"] / g["page_w"]
        w = p.width * seal_pdf.MM * scale
        h = w * p.image.height / max(1, p.image.width)
        cx = g["x0"] + p.x * g["w"]
        cy = g["y0"] + p.y * g["h"]
        return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)

    def _on_canvas_press(self, e):
        g = self._preview_geom
        if not g:
            return
        hit = None
        for p in reversed(self.placements):
            b = self._place_bbox(p)
            if b and b[0] <= e.x <= b[2] and b[1] <= e.y <= b[3]:
                hit = p
                break
        if hit is not None:
            self._sel_place = hit
            self._drag_place = hit
            self._drag_origin = (e.x, e.y, hit.x, hit.y)
            self.render_preview()
            return
        if self._place_mode is None:
            if self._sel_place is not None:
                self._sel_place = None
                self.render_preview()
            return
        fx = (e.x - g["x0"]) / g["w"]
        fy = (e.y - g["y0"]) / g["h"]
        if not (0 <= fx <= 1 and 0 <= fy <= 1):
            self.status.config(text="请点击页面内的位置")
            return
        if self._place_mode == "seal":
            pdf = self.pdfs[min(self.sel_idx, len(self.pdfs) - 1)]
            img = self.seal_for(pdf)
            if img is None:
                messagebox.showinfo("提示", "请先选择印章图片。")
                return
            width = max(10.0, self.build_cfg().size)
            kind = "seal"
        else:
            img = self._sign_img
            if img is None:
                self.status.config(text="请先手写或输入签名")
                return
            width = 45.0
            kind = "sign"
        p = seal_pdf.Placement(image=img, page=self.page_idx, x=fx, y=fy,
                               width=width, kind=kind)
        self.placements.append(p)
        self._sel_place = p
        self.render_preview()
        self.status.config(text="已放置，可拖动调整位置，或修改宽度后删除")

    def _on_canvas_drag(self, e):
        g = self._preview_geom
        if not self._drag_place or not self._drag_origin or not g:
            return
        ox, oy, px, py = self._drag_origin
        p = self._drag_place
        p.x = min(1.0, max(0.0, px + (e.x - ox) / g["w"]))
        p.y = min(1.0, max(0.0, py + (e.y - oy) / g["h"]))
        self.render_preview()

    def _on_canvas_release(self):
        self._drag_place = None
        self._drag_origin = None

    def apply_place_width(self, _=None):
        p = self._sel_place
        if p is None or p not in self.placements:
            return
        try:
            v = float(self.v_place_w.get())
        except ValueError:
            self.v_place_w.set(f"{p.width:g}")
            return
        if not (5 <= v <= 400):
            self.v_place_w.set(f"{p.width:g}")
            return
        if abs(v - p.width) > 1e-9:
            p.width = v
            self.render_preview()

    def delete_selected_place(self):
        p = self._sel_place
        if p is None or p not in self.placements:
            return
        self.placements.remove(p)
        self._sel_place = None
        self.render_preview()

    # ---------------- 参数 ----------------
    EXISTS_MODES = {"自动重命名": "rename", "直接覆盖": "overwrite",
                    "跳过": "skip"}

    def _template_for_run(self):
        """只贴单页签章/签名而不盖骑缝章时，默认后缀改为 _已签章。"""
        tmpl = self.v_template.get().strip()
        if not self.seal_path and not self.seal_assign and tmpl in (
                "", "{name}_骑缝章", "{name}_骑缝章.pdf"):
            return "{name}_已签章"
        return tmpl

    def build_cfg(self):
        def num(var, default, cast=float):
            try:
                return cast(var.get())
            except Exception:
                return default
        return SealSettings(
            side="right" if self.v_side.get() == "右侧" else "left",
            size=max(10.0, num(self.v_size, 42.0)),
            margin=max(0.0, num(self.v_margin, 0.0)),
            pos=min(1.0, max(0.0, float(self.v_pos.get()))),
            group=max(0, num(self.v_group, 0, int)),
            reverse=bool(self.v_reverse.get()),
            opacity=min(1.0, max(0.0, float(self.v_opacity.get()))),
            template=self._template_for_run(),
            pages=self.v_pages.get().strip(),
            duplex=bool(self.v_duplex.get()),
            on_exists=self.EXISTS_MODES.get(self.v_exists.get(), "rename"),
            placements=list(self.placements),
        )

    # ---------------- 预览 ----------------
    def schedule_preview(self, _=None):
        if self._preview_job:
            self.root.after_cancel(self._preview_job)
        self._preview_job = self.root.after(180, self.render_preview)

    def render_preview(self):
        self._preview_job = None
        c = self.canvas
        c.delete("all")
        self._preview_geom = None
        if not self.pdfs:
            self.hint.place(relx=0.5, rely=0.5, anchor="center")
            self.page_lab.config(text="第 0 / 0 页")
            return

        self.hint.place_forget()
        pdf = self.pdfs[min(self.sel_idx, len(self.pdfs) - 1)]
        try:
            doc, _pw = self._open_pdf(pdf, ask=False)
        except PasswordRequired:
            self._preview_error("该 PDF 已加密，请点击「输入密码…」解锁")
            return
        except Exception as e:
            self._preview_error(str(e))
            return
        try:
            n = doc.page_count
            self.page_idx = max(0, min(self.page_idx, n - 1))
            self.page_lab.config(text=f"第 {self.page_idx + 1} / {n} 页")
            seal = self.seal_for(pdf)
            if seal or any(p.page == self.page_idx
                           for p in self.placements):
                seal_pdf.stamp_single_page(doc, self.page_idx, seal,
                                           self.build_cfg(), self.strip_cache)
            page = doc[self.page_idx]
            cw = max(c.winfo_width(), 100)
            ch = max(c.winfo_height(), 100)
            z = min((cw - 48) / page.rect.width, (ch - 48) / page.rect.height)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            self._photo = ImageTk.PhotoImage(img)
            x0 = (cw - pix.width) / 2
            y0 = (ch - pix.height) / 2
            self._preview_geom = {"x0": x0, "y0": y0, "w": pix.width,
                                  "h": pix.height, "page_w": page.rect.width,
                                  "page_h": page.rect.height}
            c.create_rectangle(x0 - 1, y0 - 1, x0 + pix.width + 1,
                               y0 + pix.height + 1, outline="#c3c9d4")
            c.create_image(x0, y0, image=self._photo, anchor="nw")
            b = self._place_bbox(self._sel_place) \
                if self._sel_place in self.placements else None
            if b:
                c.create_rectangle(*b, outline="#1f6feb", width=2)
            self._sync_place_controls()
        except Exception:
            traceback.print_exc()
            self._preview_error("预览失败")
        finally:
            doc.close()

    def _preview_error(self, msg):
        self._preview_geom = None
        self.canvas.delete("all")
        self.page_lab.config(text="第 0 / 0 页")
        self.hint.config(text=msg)
        self.hint.place(relx=0.5, rely=0.5, anchor="center")

    # ---------------- 盖章 ----------------
    def start_stamp(self):
        if self.running:
            self.stop_flag = True
            self.start_btn.config(text="正在停止…", state="disabled")
            return
        if not self.pdfs:
            messagebox.showinfo("提示", "请先添加要处理的 PDF 文件。")
            return
        if not self.seal_path and not self.seal_assign \
                and not self.placements:
            messagebox.showinfo(
                "提示", "请先选择印章图片，或在预览中用「放置印章 / 手写签名 / "
                        "输入签名」放置单页签章。")
            return
        if self.v_custom_out.get() and not self.v_outdir.get().strip():
            messagebox.showinfo("提示", "请选择输出目录。")
            return

        self.running = True
        self.stop_flag = False
        self.outputs = []
        self.failures = []
        self.progress["value"] = 0
        self.start_btn.config(text="停止", style="Stop.TButton", state="normal")
        self.status.config(text="正在准备…")
        cfg = self.build_cfg()
        outdir = Path(self.v_outdir.get().strip()) \
            if self.v_custom_out.get() else None
        pdfs = list(self.pdfs)
        passwords = dict(self.pdf_passwords)
        threading.Thread(target=self._worker,
                         args=(cfg, pdfs, outdir, passwords),
                         daemon=True).start()
        self.root.after(80, self._poll)

    def _worker(self, cfg, pdfs, outdir, passwords=None):
        passwords = passwords or {}
        ok = fail = skipped = 0
        total = len(pdfs)
        try:
            for i, pdf in enumerate(pdfs):
                if self.stop_flag:
                    break
                self.q.put(("status", f"正在处理 {i + 1}/{total}：{pdf.name}"))
                base = (i / total) * 100

                def prog(d, t, base=base, total=total):
                    self.q.put(("progress", base + (d / max(t, 1)) * (100 / total)))

                try:
                    seal = self.seal_for(pdf)
                    if seal is None and not cfg.placements:
                        raise RuntimeError("未选择印章")
                    key = str(Path(pdf).resolve()).lower()
                    password = passwords.get(key)
                    if password is None and seal_pdf.pdf_needs_password(pdf):
                        raise RuntimeError("PDF 有打开密码，请先点击「输入密码…」")
                    out = seal_pdf.stamp_pdf(
                        pdf, seal, cfg, outdir or pdf.parent,
                        cache=None, progress=prog,
                        should_stop=lambda: self.stop_flag,
                        index=i + 1, seal_name=self._seal_name_for(pdf),
                        password=password)
                    if out:
                        ok += 1
                        self.outputs.append(out)
                        self.q.put(("log", f"完成：{out.name}"))
                    else:
                        self.q.put(("log", f"已取消：{pdf.name}"))
                except seal_pdf.SealSkipped as e:
                    skipped += 1
                    self.q.put(("log", f"跳过：{pdf.name} — {e}"))
                except Exception as e:
                    fail += 1
                    self.failures.append((pdf.name, str(e)))
                    self.q.put(("log", f"失败：{pdf.name} — {e}"))
        except Exception:
            self.q.put(("log", traceback.format_exc()))
            fail += 1
        finally:
            self.q.put(("done", ok, fail, self.stop_flag, list(self.failures),
                        skipped))

    def _seal_name_for(self, pdf):
        return self.seal_assign.get(str(Path(pdf).resolve()).lower()) \
            or self.seal_path or ""

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "status":
                    self.status.config(text=msg[1])
                elif kind == "progress":
                    self.progress["value"] = msg[1]
                elif kind == "log":
                    self.status.config(text=msg[1])
                elif kind == "done":
                    self._finish(msg[1], msg[2], msg[3], msg[4], msg[5])
        except queue.Empty:
            pass
        if self.running:
            self.root.after(80, self._poll)

    def _finish(self, ok, fail, stopped, failures, skipped=0):
        self.running = False
        self.progress["value"] = 100 if not stopped else self.progress["value"]
        self.start_btn.config(text="开始盖章", style="Accent.TButton",
                              state="normal")
        if stopped:
            text = f"已停止，完成 {ok} 份"
            if skipped:
                text += f"，跳过 {skipped} 份"
            self.status.config(text=text)
            return
        extra = (f"，跳过 {skipped} 份" if skipped else "") + \
                (f"，失败 {fail} 份" if fail else "")
        self.status.config(text=f"完成 {ok} 份" + extra)

        if fail:
            self.failures = failures
            self._show_failures(ok)
        elif ok:
            d = self.outputs[0].parent
            msg = f"成功处理 {ok} 份文件。"
            if skipped:
                msg += f"\n另有 {skipped} 份因目标文件已存在被跳过。"
            if messagebox.askyesno("盖章完成", msg + "\n\n是否打开输出目录？"):
                try:
                    os.startfile(d)
                except Exception:
                    pass
        elif skipped:
            messagebox.showinfo(
                "已跳过",
                f"{skipped} 份文件因目标文件已存在被跳过，未生成新文件。")

    def _show_failures(self, ok):
        lines = [f"· {name}：{msg}" for name, msg in self.failures[:15]]
        more = len(self.failures) - 15
        if more > 0:
            lines.append(f"…… 还有 {more} 个")
        detail = "\n".join(lines)
        head = f"成功 {ok} 份，失败 {len(self.failures)} 份。\n\n失败列表：\n{detail}"
        if messagebox.askyesno("部分文件失败", head + "\n\n是否保存失败清单？"):
            path = filedialog.asksaveasfilename(
                title="保存失败清单", defaultextension=".txt",
                initialfile="盖章失败清单.txt",
                filetypes=[("文本文件", "*.txt")])
            if path:
                try:
                    Path(path).write_text(
                        "\n".join(f"{n}\t{m}" for n, m in self.failures),
                        encoding="utf-8")
                    self.status.config(text=f"失败清单已保存：{path}")
                except Exception as e:
                    messagebox.showerror("保存失败", str(e))

    # ---------------- 窗口置顶 / 引导 / 印章制作 ----------------
    def apply_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.v_topmost.get()))
        except Exception:
            pass

    GUIDE_STEPS = (
        ("① 选择印章",
         "点「选择印章图片…」选一张透明 PNG（白底或照片章会自动抠图）；"
         "没有现成图片可点右上角「印章制作」生成圆形电子章。"),
        ("② 添加文件",
         "点「添加文件」或「添加目录」，也可以把 PDF、文件夹、印章图片直接拖进窗口；"
         "带打开密码的 PDF 会弹窗询问密码，只在本次运行中记住。"),
        ("③ 调整效果",
         "在左侧设置页码、双面打印、位置、直径、距边、垂直位置等，右侧实时预览；"
         "预览上方可放置单页印章、手写签名或输入签名，点预览页放置后可拖动；"
         "列表里可按住拖动调整顺序，也可为单个文件指定印章。"),
        ("④ 开始盖章",
         "点右下角「开始盖章」，默认输出到每个 PDF 所在文件夹；"
         "勾选「输出到指定目录」可统一保存，失败的文件可在完成后导出清单。"),
        ("⑤ 窗口置顶",
         "批量执行时如果想边看别的窗口边盯着进度，可勾选右上角「窗口置顶」。"),
    )

    def _maybe_show_guide(self):
        if self._self_test or self._guide_seen:
            return
        self.show_guide(first_run=True)

    def show_guide(self, first_run=False):
        if self._guide_win is not None and self._guide_win.winfo_exists():
            self._guide_win.lift()
            self._guide_win.focus_force()
            return self._guide_win
        win = tk.Toplevel(self.root)
        self._guide_win = win
        win.title("使用引导" if not first_run else "欢迎使用 PDF 电子骑缝章")
        win.configure(bg=CARD)
        win.resizable(False, False)
        win.transient(self.root)
        pad = 20
        tk.Label(win, text="欢迎使用 PDF 电子骑缝章" if first_run
                 else "使用引导", bg=CARD, fg=TEXT, font=FONT_H).pack(
            anchor="w", padx=pad, pady=(pad, 4))
        tk.Label(win, text="把印章沿页边均分到每一页，翻页时拼成一枚完整的骑缝章。",
                 bg=CARD, fg=MUTED, font=FONT).pack(anchor="w", padx=pad,
                                                    pady=(0, 10))
        box = tk.Frame(win, bg="#f6f7fa", highlightbackground=LINE,
                       highlightthickness=1)
        box.pack(fill="x", padx=pad)
        for i, (title, desc) in enumerate(self.GUIDE_STEPS):
            item = tk.Frame(box, bg="#f6f7fa")
            item.pack(fill="x", padx=12, pady=(10 if i == 0 else 4,
                                               4 if i == len(self.GUIDE_STEPS) - 1
                                               else 0))
            tk.Label(item, text=title, bg="#f6f7fa", fg=TEXT, font=FONT_B,
                     anchor="w").pack(anchor="w")
            tk.Label(item, text=desc, bg="#f6f7fa", fg=TEXT, font=FONT,
                     wraplength=425, justify="left").pack(anchor="w",
                                                          padx=(18, 0))
        tk.Label(win, text="以后可随时点右上角「使用引导」再次查看。",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(
            anchor="w", padx=pad, pady=(8, 0))

        def close_guide():
            self._guide_seen = True
            try:
                self._save_config()
            except Exception:
                pass
            win.destroy()

        btns = tk.Frame(win, bg=CARD)
        btns.pack(fill="x", padx=pad, pady=(10, pad))
        ttk.Button(btns, text="开始使用", style="Accent.TButton",
                   command=close_guide).pack(side="right")
        ttk.Button(btns, text="印章制作", style="Tool.TButton",
                   command=lambda: (close_guide(),
                                    self.open_seal_maker())).pack(
            side="right", padx=(0, 6))
        win.protocol("WM_DELETE_WINDOW", close_guide)
        win.bind("<Escape>", lambda _e: close_guide())
        win.update_idletasks()
        try:
            x = self.root.winfo_rootx() + max(
                0, (self.root.winfo_width() - win.winfo_reqwidth()) // 2)
            y = self.root.winfo_rooty() + max(
                0, (self.root.winfo_height() - win.winfo_reqheight()) // 2)
            win.geometry(f"+{x}+{y}")
        except Exception:
            pass
        win.focus_force()
        return win

    def open_seal_maker(self):
        if self._maker_win is not None and self._maker_win.winfo_exists():
            self._maker_win.lift()
            self._maker_win.focus_force()
            return self._maker_win

        def on_use(path):
            self.set_seal(path)
            self.status.config(text="已应用制作的印章，可继续调整或开始盖章")

        win = SealMakerDialog(self.root, on_use=on_use)
        self._maker_win = win
        try:
            win.update_idletasks()
            x = self.root.winfo_rootx() + max(
                0, (self.root.winfo_width() - win.winfo_reqwidth()) // 2)
            y = self.root.winfo_rooty() + max(
                0, (self.root.winfo_height() - win.winfo_reqheight()) // 2)
            win.geometry(f"+{x}+{y}")
        except Exception:
            pass
        win.focus_force()
        return win

    # ---------------- 检查更新 ----------------
    def _auto_check_update(self):
        if self._no_update_check:
            return
        self._check_update(manual=False)

    def _check_update(self, manual=False):
        if self._update_checking:
            return
        self._update_checking = True
        if manual:
            self.status.config(text="正在检查更新…")
        threading.Thread(target=self._update_worker, daemon=True).start()
        self.root.after(150, lambda: self._poll_update(manual))

    def _update_worker(self):
        self.update_q.put(update_check.fetch_latest())

    def _poll_update(self, manual):
        try:
            res = self.update_q.get_nowait()
        except queue.Empty:
            self.root.after(150, lambda: self._poll_update(manual))
            return
        self._update_checking = False
        self._handle_update_result(res, manual)

    def _handle_update_result(self, res, manual):
        if not res or not res.get("ok"):
            if manual:
                reason = (res or {}).get("reason")
                if reason == "unavailable":
                    messagebox.showinfo(
                        "检查更新",
                        "暂时无法从 GitHub 获取版本信息（接口受限或发布页不可用）。\n"
                        "请前往发布页查看最新版本。")
                else:
                    messagebox.showinfo("检查更新", "无法连接更新服务器，请稍后再试。")
            return
        tag, url, _notes = res["tag"], res["url"], res.get("notes", "")
        if update_check.is_newer(tag, APP_VERSION):
            v = update_check.parse_version(tag)
            if not manual and v in self._update_prompted:
                return
            self._update_prompted.add(v)
            self.status.config(text=f"发现新版本 {tag}")
            if messagebox.askyesno(
                    "发现新版本",
                    f"当前版本 v{APP_VERSION}，最新版本 {tag}。\n\n"
                    "是否打开下载页面？"):
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
        elif manual:
            messagebox.showinfo("检查更新",
                                f"当前已是最新版本（v{APP_VERSION}）。")

    # ---------------- 关闭 ----------------
    def on_close(self):
        if self.running:
            if not messagebox.askyesno("正在处理", "任务还在进行，确定要退出吗？"):
                return
            self.stop_flag = True
        self._save_config()
        self.root.destroy()


def main():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    root = None
    if DND:
        try:
            root = TkinterDnD.Tk()
        except Exception:
            root = None
    if root is None:
        root = tk.Tk()
    try:
        root.iconbitmap(default=str(resource_path("app.ico")))
    except Exception:
        pass
    app = App(root)

    self_test = None
    if len(sys.argv) >= 3 and sys.argv[1] == "--self-test":
        folder = Path(sys.argv[2])
        self_test = {"folder": folder, "ok": False}
        if folder.is_dir():
            app._add_paths(sorted(p for p in folder.iterdir()
                                  if p.suffix.lower() == ".pdf"))
            seals = [p for p in folder.iterdir()
                     if p.suffix.lower() == ".png" and p.name != "gui.png"]
            seals.sort(key=lambda p: (("alpha" not in p.name.lower()),
                                      -p.stat().st_size))
            if seals:
                app.set_seal(str(seals[0]))

        def shot():
            root.update()
            try:
                root.attributes("-topmost", True)
                root.update()
                if not (app.seal_img and app.pdfs):
                    raise RuntimeError("未加载到印章或 PDF 示例")
                # 顺带验证单页签章：第 2 页居中放一枚
                app.placements.append(seal_pdf.Placement(
                    image=app.current_seal(), page=1, x=0.5, y=0.5,
                    width=40, kind="sign"))
                out = seal_pdf.stamp_pdf(
                    app.pdfs[0], app.current_seal(), app.build_cfg(),
                    folder / "out_gui",
                    password=app.pdf_passwords.get(app._key(app.pdfs[0])))
                if out is None:
                    raise RuntimeError("盖章未生成输出文件")
                from PIL import ImageGrab
                x, y = root.winfo_rootx(), root.winfo_rooty()
                w, h = root.winfo_width(), root.winfo_height()
                ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(folder / "gui.png")
                self_test["ok"] = True
            except Exception as e:
                print("自检失败", e)
            root.destroy()

        root.after(1200, shot)

    root.mainloop()
    if self_test is not None and not self_test["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
