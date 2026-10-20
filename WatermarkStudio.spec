from pathlib import Path
project=Path(SPECPATH)
analysis=Analysis([str(project/'watermark_gui.py')],pathex=[str(project)],
    binaries=[],datas=[(str(project/'assets'),'assets'),(str(project/'docs'),'docs')],
    hiddenimports=['win32timezone','privacy_panel','privacy_engine','hidden_marks',
        'PIL.PngImagePlugin','PIL.JpegImagePlugin','PIL.GifImagePlugin','PIL.WebPImagePlugin',
        'PIL.TiffImagePlugin','PIL.BmpImagePlugin','PIL.AvifImagePlugin'],
    hookspath=[],hooksconfig={},runtime_hooks=[],
    excludes=['torch','transformers','diffusers','onnx','onnxruntime','tensorflow',
        'cv2','scipy','matplotlib','pandas','IPython','pytest','tkinter','PIL.ImageQt','openpyxl','docx'],
    noarchive=False,optimize=0)
analysis.binaries=[item for item in analysis.binaries if not
    (Path(item[0]).name.lower().startswith('icu') and item[0].lower().endswith('.dll'))]
archive=PYZ(analysis.pure)
exe=EXE(archive,analysis.scripts,[],exclude_binaries=True,name='WatermarkStudio',
    debug=False,bootloader_ignore_signals=False,strip=False,upx=False,console=False,
    icon=str(project/'assets/watermark.ico'),version=str(project/'version_info.txt'))
bundle=COLLECT(exe,analysis.binaries,analysis.datas,strip=False,upx=False,name='WatermarkStudio')
