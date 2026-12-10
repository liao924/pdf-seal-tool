#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打包脚本：生成便携版（onefile）与安装版（onedir）。

用法：
    python build.py            # 两个都打
    python build.py onefile    # 只打便携版
    python build.py onedir     # 只打安装版

可选：设置环境变量 UPX_DIR 指向 upx 目录以启用压缩。
"""
import os
import subprocess
import sys
from pathlib import Path

# 保证在非 UTF-8 控制台（如 CI 的 cp1252）下也能打印中文路径
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
NAME = "PDF骑缝章"

# 用不到的重量级模块，排除以减小体积
EXCLUDES = [
    "numpy", "matplotlib", "scipy", "pandas", "PyQt5", "PyQt6",
    "PySide2", "PySide6", "IPython", "notebook", "jupyter",
    "pytest", "sphinx", "setuptools._distutils",
]


def run(args):
    print(">", " ".join(str(a) for a in args))
    r = subprocess.run([sys.executable, "-m", "PyInstaller", *args])
    if r.returncode != 0:
        sys.exit(f"PyInstaller 失败（返回码 {r.returncode}）")


def common(workpath):
    args = [
        "--noconfirm", "--clean", "--windowed",
        "--icon", str(ROOT / "app.ico"),
        "--add-data", f"{ROOT / 'app.ico'}{os.pathsep}.",
        "--collect-all", "tkinterdnd2",
        "--workpath", str(workpath),
        "--specpath", str(workpath),
    ]
    for m in EXCLUDES:
        args += ["--exclude-module", m]
    upx = os.getenv("UPX_DIR")
    if upx and Path(upx).exists():
        args += ["--upx-dir", upx]
    return args


def build_onefile():
    run(common(BUILD / "onefile") + [
        "--onefile", "--name", NAME, "--distpath", str(DIST),
        str(ROOT / "seal_gui.py"),
    ])
    print(f"[便携版] {DIST / (NAME + '.exe')}")


def build_onedir():
    out = DIST / "onedir"
    run(common(BUILD / "onedir") + [
        "--onedir", "--name", NAME, "--distpath", str(out),
        str(ROOT / "seal_gui.py"),
    ])
    print(f"[安装版] {out / NAME}")


def main():
    targets = sys.argv[1:] or ["onefile", "onedir"]
    for t in targets:
        if t == "onefile":
            build_onefile()
        elif t == "onedir":
            build_onedir()
        else:
            sys.exit(f"未知目标：{t}")
    print("完成。")


if __name__ == "__main__":
    main()
