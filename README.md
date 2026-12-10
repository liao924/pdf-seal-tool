# PDF 电子骑缝章

把一张印章图片沿横向均分成 N 条（N = 页数），第 i 页在页边贴第 i 条，
所有页的印章位置、大小完全一致。翻页时各页窄条拼合成完整印章。

包含两个入口：

- **桌面客户端** `seal_gui.py`（已打包为 `dist\PDF骑缝章.exe`，双击即用）
- **命令行** `seal_pdf.py`（可脚本化、批量处理）

![界面截图](docs/screenshot.png)

## 一、客户端

双击 `PDF骑缝章.exe`（或 `python seal_gui.py`）：

1. 点「选择印章图片…」选图（透明 PNG 最好，白底/照片章可自动抠图）；
2. 点「添加文件」或「添加目录」加入 PDF，也可以**直接把 PDF、文件夹或印章图片拖进窗口**；
3. 左侧调位置 / 直径 / 距边 / 垂直位置 / 分组，右侧实时预览；
4. 点「开始盖章」。

默认输出到每份 PDF 所在文件夹；也可勾选「输出到指定目录」。设置会自动记住
（保存在 `%APPDATA%\PDF骑缝章`）。

也可以运行安装版 `PDF-Seal-Setup-v1.2.0.exe`，按向导安装，自动创建桌面和
开始菜单快捷方式，支持卸载。

### 印章自动抠图

「印章背景」下拉框决定如何处理印章图片：

| 选项 | 适用场景 |
| --- | --- |
| 自动去白底 | 白底/扫描的章会自动变透明（默认，已经是透明 PNG 时不变） |
| 去白底 | 强制把接近白色的底变透明 |
| 仅保留红色 | 照片里带灰底、阴影、黑字的章，只留下红色笔画并统一为标准红 |
| 不处理 | 保持原图 |

### 输出文件名模板

「文件名」文本框支持占位符，可用下拉框选择预设或自行编辑：

| 占位符 | 含义 |
| --- | --- |
| `{name}` | 原文件名（不含扩展名） |
| `{date}` | 当天日期，如 `20261210` |
| `{index}` | 序号（当前文件在列表中的位置） |
| `{seal}` | 印章图片名 |

例如 `{name}_已盖章_{date}`。

### 多枚印章

不同文件想盖不同的章：在列表里选中一个或多个 PDF，点「为选中指定印章…」，
选定后该行会出现 `✱ 单独印章` 标记；点「恢复默认章」可撤销。

### 参数方案

把常用参数（位置、直径、距边、垂直位置、分组、不透明度、模板）存成方案：
在「盖章设置」右侧下拉框命名后点「保存方案」，下次直接选择即可套用，点「删除」移除。

### 失败清单

批量处理中若有文件失败，结束后会列出失败原因，并可把清单导出为 txt。

### 参数说明

| 参数 | 说明 |
| --- | --- |
| 位置 | 骑缝章贴右侧还是左侧页边 |
| 直径 | 印章直径（毫米），公章一般 40~42 |
| 距边 | 印章离页边的距离（毫米），打印怕裁切时填 3~5 |
| 垂直位置 | 印章在页面上的上下位置，50% 为居中 |
| 分组 | 每 N 页共用一枚章；0 = 整份文件一组。长文档建议 10~30 |
| 不透明度 | 印章深浅 |
| 反转分条顺序 | 页序与章序相反时使用 |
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

:: 白底章自动抠图 + 自定义输出文件名
python seal_pdf.py 合同.pdf -s 白底章.png --remove-bg auto --name-template "{name}_已盖章_{date}"

:: 带密码的 PDF
python seal_pdf.py 加密.pdf -s 公章.png --password 123456
```

参数：`--side` `--size` `--margin` `--pos` `--group` `--reverse`
`--opacity` `--suffix` `--name-template` `--remove-bg` `--password` `--outdir`。

## 三、注意

1. 印章图片四周不要留太多空白，否则分条会偏。
2. 页数很多时每页只能分到很窄的一条，建议用 `--group`（或客户端「分组」）分批。
3. 双面打印时，偶数页的装订边在另一侧，可对奇数页/偶数页分别处理。
4. 本工具是在页面上叠加印章**图片**，用于版面和存档；如果需要具备
   法律效力、可验签、防篡改的电子印章，请使用基于 CA 证书的电子签章
   平台（e签宝、法大大、契约锁、WPS 电子签等）或给 PDF 加数字签名。
5. 部分杀毒软件可能对 PyInstaller 打包的 exe 误报，属正常现象；也可直接
   运行 `python seal_gui.py`。

## 四、开发 / 打包

依赖：

```bat
pip install -r requirements.txt        :: 运行依赖
pip install -r requirements-dev.txt    :: 额外包含 pyinstaller
```

运行测试：

```bat
python -m unittest discover -s tests -v
```

打包（一条命令同时生成便携版与安装版）：

```bat
python build.py            :: 两个都打
python build.py onefile    :: 只打便携版 dist\PDF骑缝章.exe
python build.py onedir     :: 只打安装版 dist\onedir\PDF骑缝章\
```

> 安装版用 onedir（启动快），便携版用 onefile（单文件）。若设置了环境变量
> `UPX_DIR` 指向 [UPX](https://upx.github.io/) 目录，会自动压缩以减小体积。

生成安装向导（需安装 [Inno Setup](https://jrsoftware.org/isinfo.php)，
且先执行 `python build.py onedir`）：

```bat
ISCC.exe installer.iss
```

打 tag 推送到 GitHub 后，`.github/workflows/release.yml` 会在 Windows 上
自动跑测试、打包并发布 Release（便携版 `PDF-Seal-v*.exe` 与安装版
`PDF-Seal-Setup-v*.exe`）。
