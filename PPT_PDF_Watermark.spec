# Reproducible Windows one-file build. Run through build.cmd or PyInstaller.
from pathlib import Path

project = Path(SPECPATH)
analysis = Analysis(
    [str(project / "watermark_gui.py")],
    pathex=[str(project)],
    binaries=[],
    datas=[(str(project / "assets"), "assets")],
    hiddenimports=["win32timezone"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "numpy", "pandas", "scipy", "IPython", "pytest",
              "tkinter", "PIL.ImageQt"],
    noarchive=False,
    optimize=0,
)

# Qt expects Windows' unversioned ICU API. A different ICU library on PATH
# (e.g. from Poppler / Conda) may have incompatible, version-suffixed exports.
# Use the Windows-provided ICU instead of redistributing a PATH candidate.
analysis.binaries = [item for item in analysis.binaries
    if not (Path(item[0]).name.lower().startswith("icu") and item[0].lower().endswith(".dll"))]

archive = PYZ(analysis.pure)
executable = EXE(archive, analysis.scripts, analysis.binaries, analysis.datas, [],
    name="PPT_PDF_Watermark", debug=False, bootloader_ignore_signals=False,
    strip=False, upx=True, console=False, disable_windowed_traceback=False,
    icon=str(project / "assets/watermark.ico"))
