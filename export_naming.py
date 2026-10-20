"""Shared file-name handling for visible and invisible watermark exports."""
import re
from pathlib import Path


EXTENSIONS = {'.pdf', '.png', '.jpg', '.jpeg', '.webp', '.avif', '.heic', '.heif',
              '.bmp', '.gif', '.tif', '.tiff', '.svg', '.docx', '.xlsx', '.pptx',
              '.epub', '.odt', '.txt', '.md', '.markdown', '.html', '.htm',
              '.mp4', '.mov', '.m4a', '.m4v', '.wav', '.mp3', '.flac'}
RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'} | {
    prefix + str(index) for prefix in ('COM', 'LPT') for index in range(1, 10)}


def output_name(value):
    """Accept a base name or a name with a supported file extension."""
    name = value.strip()
    if not name:
        return ''
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        raise ValueError('文件名不能包含 \\ / : * ? " < > |；保存目录请填写在路径栏。')
    if name.endswith('.'):
        raise ValueError('文件名不能以句点结尾。')
    extension = Path(name).suffix
    if extension.lower() in EXTENSIONS:
        name = name[:-len(extension)]
    if not name or name.endswith(('.', ' ')):
        raise ValueError('请输入有效的文件名。')
    if name.split('.')[0].upper() in RESERVED:
        raise ValueError('该文件名为 Windows 保留名称，请更换文件名。')
    if len(name.encode('utf-16-le')) // 2 > 200:
        raise ValueError('文件名过长，请缩短到 200 个字符以内。')
    return name


def numbered_name(name, index, count):
    return f'{name}_{index:03d}' if name and count > 1 else name
