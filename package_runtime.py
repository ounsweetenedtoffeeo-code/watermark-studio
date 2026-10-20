"""Bundle official CPython with the dependencies collected by PyInstaller.

The installer launches the signed interpreter with the GUI script as an argument.
No interpreter executable, signature, or Windows policy is modified.
"""
import argparse,ast,compileall,hashlib,json,shutil,zipfile
from pathlib import Path


def package(project,dist,toc,python_zip,output):
    project,dist,toc,python_zip,output=map(Path,(project,dist,toc,python_zip,output))
    output.mkdir(parents=True,exist_ok=True)
    runtime=output/'runtime';runtime.mkdir(exist_ok=True)
    with zipfile.ZipFile(python_zip) as archive:archive.extractall(runtime)
    internal=output/'_internal'
    shutil.copytree(dist/'_internal',internal,dirs_exist_ok=True)
    source=output/'源码'
    shutil.copytree(project,source,dirs_exist_ok=True,
        ignore=shutil.ignore_patterns('__pycache__','*.pyc','.venv','build','dist','*.exe'))
    # Preserve package/module locations, including the pure-Python wrappers
    # of PIL, NumPy, Qt and pywin32. Stdlib comes from the official runtime.
    modules=ast.literal_eval(toc.read_text(encoding='utf-8'))[1]
    copied=[]
    for name,filename,kind in modules:
        if not filename or 'site-packages' not in filename or name.startswith('_pyi_'):continue
        original=Path(filename)
        if original.suffix!='.py':continue
        parts=name.split('.')
        target=internal.joinpath(*parts,'__init__.py') if original.name=='__init__.py' else internal.joinpath(*parts).with_suffix('.py')
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(original,target);copied.append(name)
    # Isolate the interpreter from machine Python installations and PATH.
    (runtime/'python312._pth').write_text('python312.zip\n.\n../_internal\n../_internal/win32\n../_internal/pythonwin\n../_internal/pywin32_system32\n../源码\nimport site\n',encoding='utf-8')
    (internal/'sitecustomize.py').write_text('''"""DLL/plugin paths for this application-local CPython distribution."""
import os
from pathlib import Path
_root=Path(__file__).resolve().parent
_dll_handles=[]
if hasattr(os,'add_dll_directory'):
    for _relative in ('','PySide6','shiboken6','pywin32_system32','win32','numpy.libs'):
        _directory=_root/_relative
        if _directory.is_dir():_dll_handles.append(os.add_dll_directory(str(_directory)))
os.environ.setdefault('QT_PLUGIN_PATH',str(_root/'PySide6'/'plugins'))
''',encoding='utf-8')
    for name in ('新版使用说明.txt','转换列表.txt','LICENSE.txt','THIRD_PARTY_NOTICES.txt'):
        shutil.copy2(project/name,output/name)
    shutil.copytree(project/'licenses',output/'licenses',dirs_exist_ok=True)
    shutil.copy2(project/'assets/watermark.ico',output/'水印工具.ico')
    (output/'启动水印工具.cmd').write_text('@echo off\r\nchcp 65001 >nul\r\nstart "" /D "%~dp0" "%~dp0runtime\\pythonw.exe" "%~dp0源码\\watermark_gui.py" %*\r\n',encoding='utf-8')
    compileall.compile_dir(str(source),quiet=1)
    compileall.compile_dir(str(internal),quiet=1)
    (output/'runtime_manifest.json').write_text(json.dumps({'runtime':'CPython 3.12.10 official embeddable AMD64',
        'archive_sha256':hashlib.sha256(python_zip.read_bytes()).hexdigest(),'python_modules':copied},indent=2),encoding='utf-8')
    print('Packaged signed runtime and %d Python modules: %s'%(len(copied),output),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('project','dist','toc','python-zip','output'):parser.add_argument('--'+name,required=True)
    args=parser.parse_args()
    package(args.project,args.dist,args.toc,args.python_zip,args.output)
