# 水印工具 · Watermark Studio

Windows 桌面水印工具，当前源码版本 **v2.4.4**。采用 PySide6 玻璃风格界面，文件均在本机处理。

## 下载安装

**[下载 Windows 安装包 v2.4.4](https://github.com/ounsweetenedtoffeeo-code/watermark-studio/releases/download/v2.4.4/WatermarkStudio-v2.4.4-Setup.exe)** · [查看所有版本](https://github.com/ounsweetenedtoffeeo-code/watermark-studio/releases)

下载后双击 EXE，按提示安装；无需另装 Python。也可从右侧 **Releases** 进入，在 **Assets** 中选择 `WatermarkStudio-v2.4.4-Setup.exe`。`Source code` 压缩包是源码，不是安装程序。仓库为私有，下载时需要登录有访问权限的 GitHub 账号。

## 功能

- 拖入 PPT / PPTX、PDF 和常见图片；演示文稿自动转为 PDF。
- 文字、图片、玻璃模糊长条和摩尔纹水印；逐页预览和拖动编辑。
- 支持排列、密度、旋转、单页应用范围、命名样式、撤销与重做。
- 自定义导出文件名、输出目录；导出 PDF、PNG、JPG、WebP，批量自动编号。
- 添加自定义文件隐形标记和本工具 DCT 像素水印，并读取支持的标记与来源记录。

详细按钮说明见 [使用说明](docs/user_guide.html) 和 [转换列表](docs/conversion_matrix.html)。

## 从源码运行

推荐 Windows 10 / 11 x64、Python 3.12。进入仓库目录后运行：

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe watermark_gui.py
```

也可双击 `start.cmd`。首次安装依赖需要联网。PPT / PPTX 转 PDF 需要本机安装 Microsoft PowerPoint 或 LibreOffice；PDF 和图片处理无需 Office。

## 构建

双击 `build.cmd`，或在已安装依赖的虚拟环境中运行：

```powershell
.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --distpath dist --workpath build WatermarkStudio.spec
```

日常开发使用 `WatermarkStudio.spec`；`PPT_PDF_Watermark.spec` 为早期单文件构建配置。

正式安装版使用 `package_runtime.py` 将官方 CPython 运行环境与收集的依赖、源码组装到本地目录，再通过 Inno Setup 6 生成安装程序。准备官方 `python-3.12.10-embed-amd64.zip` 后：

```powershell
.venv\Scripts\python.exe package_runtime.py --project . --dist dist/WatermarkStudio --toc build/WatermarkStudio/PYZ-00.toc --python-zip python-3.12.10-embed-amd64.zip --output dist/WatermarkStudio-Runtime
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /Q "/DBundleDir=$PWD\dist\WatermarkStudio-Runtime" 安装包.iss
```

运行环境压缩包、依赖二进制和 EXE 安装包不纳入 Git；构建产物保存在 `build/`、`dist/`。

## 主要文件

| 文件 | 用途 |
| --- | --- |
| `watermark_gui.py` | 主界面、导入导出与编辑交互 |
| `watermark_engine.py`、`effect_layers.py` | 文档处理和水印渲染 |
| `watermark_canvas.py`、`paged_preview.py` | 画布和分页预览 |
| `privacy_panel.py`、`privacy_engine.py`、`hidden_marks.py` | 隐形标记添加与支持类型检测 |
| `export_naming.py` | 文件名验证与批量命名 |
| `glass_theme.py`、`assets/` | 界面主题和原始图标资源 |
| `vendor/`、`licenses/` | 使用的第三方源码及许可证 |

## 许可证

保留项目已有的 [GNU AGPL v3](LICENSE.txt) 和 [第三方声明](THIRD_PARTY_NOTICES.txt)。第三方模块适用其各自许可证。

## 后续更新到 GitHub

在本仓库目录修改源码后运行：

```powershell
git add .
git commit -m "说明本次修改"
git push
```

本仓库使用 `main` 分支。首次在其他电脑开发时，先登录 GitHub 并克隆私有仓库。
