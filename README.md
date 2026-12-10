# PDF 电子骑缝章

把一张印章图片沿横向均分成 N 条（N = 页数），第 i 页在页边贴第 i 条，
所有页的印章位置、大小完全一致。翻页时各页窄条拼合成完整印章。

包含两个入口：

- **桌面客户端** `seal_gui.py`（已打包为 `dist\PDF骑缝章.exe`，双击即用）
- **命令行** `seal_pdf.py`（可脚本化、批量处理）

![界面截图](docs/screenshot.png)

## 一、客户端

双击 `PDF骑缝章.exe`（或 `python seal_gui.py`）：

1. 点「选择印章图片…」，选透明背景 PNG；
2. 点「添加文件」或「添加目录」加入 PDF，也可以**直接把 PDF、文件夹或印章图片拖进窗口**；
3. 左侧调位置 / 直径 / 距边 / 垂直位置 / 分组，右侧实时预览；
4. 点「开始盖章」。

默认输出到每份 PDF 所在文件夹，文件名加 `_骑缝章` 后缀；也可勾选
「输出到指定目录」。设置会自动记住（保存在 `%APPDATA%\PDF骑缝章`）。

也可以运行安装版 `PDF-Seal-Setup-v1.1.0.exe`，按向导安装，自动创建
桌面和开始菜单快捷方式，支持卸载。

### 参数说明

| 参数 | 说明 |
| --- | --- |
| 位置 | 骑缝章贴右侧还是左侧页边 |
| 直径 | 印章直径（毫米），公章一般 40~42 |
| 距边 | 印章离页边的距离（毫米），打印怕裁切时填 3~5 |
| 垂直位置 | 印章在页面上的上下位置，50% 为居中 |
| 分组 | 每 N 页共用一枚章；0 = 整份文件一组。长文档建议 10~30 |
| 不透明度 | 印章深浅 |
| 输出到指定目录 | 不勾选则与源文件同目录 |

## 二、命令行

```bat
:: 单份 / 多份
python seal_pdf.py 合同1.pdf 合同2.pdf -s 公章.png

:: 整个文件夹批量
python seal_pdf.py D:\合同 -s 公章.png -o D:\已盖章

:: 40mm 章、靠右、垂直 35%、每 20 页一组
python seal_pdf.py 标书.pdf -s 公章.png --size 40 --pos 0.35 --group 20

:: 左侧装订、页序与章序相反
python seal_pdf.py 文件.pdf -s 公章.png --side left --reverse
```

参数：`--side` `--size` `--margin` `--pos` `--group` `--reverse`
`--opacity` `--suffix` `--outdir`。

## 三、注意

1. 印章图片四周不要留太多空白，否则分条会偏。
2. 页数很多时每页只能分到很窄的一条，建议用 `--group`（或客户端「分组」）分批。
3. 双面打印时，偶数页的装订边在另一侧，可对奇数页/偶数页分别处理。
4. 本工具是在页面上叠加印章**图片**，用于版面和存档；如果需要具备
   法律效力、可验签、防篡改的电子印章，请使用基于 CA 证书的电子签章
   平台（e签宝、法大大、契约锁、WPS 电子签等）或给 PDF 加数字签名。
5. 部分杀毒软件可能对 PyInstaller 打包的 exe 误报，属正常现象；也可直接
   运行 `python seal_gui.py`。

## 四、开发 / 重新打包

依赖：

```bat
pip install pymupdf pillow pyinstaller tkinterdnd2
```

打包 exe：

```bat
pyinstaller --noconfirm --onefile --windowed --name "PDF骑缝章" ^
  --icon app.ico --add-data "app.ico;." ^
  --collect-all tkinterdnd2 seal_gui.py
```

打包安装向导（需安装 [Inno Setup](https://jrsoftware.org/isinfo.php)）：

```bat
ISCC.exe installer.iss
```
