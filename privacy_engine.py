"""Local provenance inspection and custom watermark writing."""
from __future__ import annotations
import io, json, os, re, tempfile
from pathlib import Path
from hidden_marks import native_mark,payload,unpack,dct_codec,text_decode
from export_naming import output_name as normalize_output_name, numbered_name

EXTENSIONS={'.png','.jpg','.jpeg','.webp','.avif','.heic','.heif','.bmp','.gif','.tif','.tiff',
    '.svg','.pdf','.docx','.xlsx','.pptx','.epub','.odt','.txt','.md','.markdown','.html','.htm',
    '.mp4','.mov','.m4a','.m4v','.wav','.mp3','.flac'}
ALIASES={'.jpg':'jpeg','.jpeg':'jpeg','.tif':'tiff','.tiff':'tiff','.heif':'heic',
    '.txt':'text','.markdown':'md','.htm':'html'}
IMAGE_FORMATS={'png','jpeg','webp','avif','heic','bmp','gif','tiff'}
AV_FORMATS={'mp4','mov','m4a','m4v','wav','mp3','flac'}
SOURCE_LABELS=[('OpenAI / ChatGPT',r'openai|chatgpt|dall[· -]?e|gpt[-_ ]?image'),
    ('Google / Gemini / Imagen',r'google|gemini|imagen|nano[ -]?banana'),
    ('Midjourney',r'midjourney'),('Adobe / Firefly',r'firefly'),
    ('Stable Diffusion',r'stable[ _-]?diffusion|automatic1111|sdxl|stability[.]ai'),
    ('ComfyUI 工作流',r'comfyui'),('FLUX',r'\bflux\b'),('xAI / Grok',r'\bgrok\b|\bxai\b')]

def check_file(path):
    path=Path(path)
    if not path.is_file():raise ValueError('请选择一个文件')
    if path.suffix.lower() not in EXTENSIONS:raise ValueError('新板块支持图片、PDF / Office 文档、EPUB / ODT、文字与常见音视频')
    if path.stat().st_size>256<<20:raise ValueError('新板块单文件上限为 256 MB，请先拆分较大的文件')
    return path

def upstream():
    from vendor.wr import image_meta,container_meta,av_meta,text_unicode,format_dispatch
    # Completely disable model scoring even if the host has related env vars.
    image_meta.run_synthid_score=lambda *args,**kwargs:None
    return image_meta,container_meta,av_meta,text_unicode,format_dispatch

def format_of(path):
    image,container,av,unicode,dispatch=upstream()
    data=path.read_bytes();suffix=path.suffix.lower()
    if suffix in {'.md','.markdown','.html','.htm','.txt','.svg'}:
        fmt=ALIASES.get(suffix,suffix[1:])
        if fmt=='svg':
            if not re.search(rb'<(?:[\w.-]+:)?svg[\s>]',data[:16384]):raise ValueError('SVG 内容无效')
        elif fmt in ('text','md','html'):text_decode(data)
        return fmt,data
    kind=dispatch.classify(path)
    if kind=='image':fmt=image.detect_format(data)
    elif kind=='av':
        fmt=av.detect_av_format(data)
        if fmt=='mp4':fmt=suffix[1:]
    elif kind=='container':fmt=container.detect_container_format(path,data)
    else:raise ValueError('文件内容与所选格式不匹配，无法处理')
    declared=ALIASES.get(suffix,suffix[1:])
    if fmt!=declared:raise ValueError(f'文件内容识别为 {fmt}，扩展名为 {declared}，请先修正文件格式')
    return fmt,data

def metadata_strings(path,fmt,data,report):
    """Source labels come from metadata surfaces, never from pixel style guesses."""
    chunks=[json.dumps(report.get('findings',[]),ensure_ascii=False),
            json.dumps(report.get('details',{}),ensure_ascii=False)]
    if fmt in IMAGE_FORMATS:
        try:
            from PIL import Image
            if fmt in ('heic','avif'):
                import pillow_heif;pillow_heif.register_heif_opener()
            with Image.open(io.BytesIO(data)) as image:
                chunks.extend(str(value)[:65536] for key,value in image.info.items()
                    if key not in ('icc_profile','transparency','duration','loop'))
                chunks.extend(str(value)[:65536] for value in image.getexif().values())
        except (OSError,ValueError):pass
    elif fmt in ('docx','xlsx','pptx','odt','epub'):
        import zipfile
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for item in archive.infolist():
                if item.file_size<=2<<20 and (item.filename.startswith('docProps/') or
                    item.filename=='meta.xml' or item.filename.endswith('.opf')):
                    chunks.append(archive.read(item).decode('utf-8',errors='replace'))
    elif fmt=='pdf':
        import pymupdf
        with pymupdf.open(stream=data,filetype='pdf') as document:
            chunks.extend(str(value) for value in document.metadata.values())
            chunks.append(document.get_xml_metadata()[:65536])
    elif fmt in AV_FORMATS:
        # The upstream parser reports matching metadata keys/frames/boxes.
        chunks.extend(str(value) for value in report.get('findings',[]))
    elif fmt in ('md','html','svg'):
        patterns=(rb'^---\s*[\s\S]*?\n---|<!--[\s\S]*?-->|<meta\b[^>]+>',
            rb'<(?:[\w.-]+:)?metadata\b[\s\S]*?</(?:[\w.-]+:)?metadata>')
        chunks.append('\n'.join(match.group(0).decode('utf-8',errors='replace') for match in
            re.finditer(patterns[1 if fmt=='svg' else 0],data,re.I)))
    return '\n'.join(chunks)

def inspect(path,password='',pixel=False):
    path=check_file(path);fmt,data=format_of(path)
    image,container,av,unicode,dispatch=upstream()
    if fmt in IMAGE_FORMATS:
        report=image.inspect_image(path,data=data,run_synthid=False,include_exiftool=False).to_dict()
    elif fmt in AV_FORMATS:report=av.inspect_av(path,data=data).to_dict()
    elif fmt=='text':report={'format':'text','has_c2pa':False,'has_ai_metadata':False,
        'unicode':unicode.inspect_text(text_decode(data)[0]).to_dict(),'findings':[]}
    else:report=container.inspect_container(path,data=data).to_dict()
    # Explicit fields keep metadata, native marks and pixel marks distinct.
    marks=[];mark_error=''
    try:
        for raw in native_mark(data,fmt,False):
            value=unpack(raw,password)
            if value:marks.append(value)
    except Exception as error:mark_error=str(error)
    source=metadata_strings(path,fmt,data,report)
    candidates=[name for name,pattern in SOURCE_LABELS if re.search(pattern,source,re.I)]
    for match in re.finditer(r'"text"\s*:\s*"[^"]*"',source):source=source.replace(match[0],'')
    pixel_result=None;pixel_error=''
    if pixel:
        if fmt not in IMAGE_FORMATS:pixel_error='该文件不是位图，未运行像素水印检测'
        else:
            try:pixel_result=dct_codec(path,password=password)
            except Exception as error:pixel_error=str(error)
    readable=len(marks)+bool(pixel_result)
    if readable:conclusion=f'读取到 {readable} 个本工具隐形标记'
    elif report.get('has_c2pa') or report.get('has_ai_metadata'):conclusion='发现来源记录或内容凭证结构'
    elif report.get('unicode',{}).get('suspicious_total'):conclusion='发现文字隐形字符线索'
    else:conclusion='未读到支持的隐形标记，来源记录无法确定'
    return {'file':str(path),'format':fmt,'sources':candidates,'conclusion':conclusion,
        'has_c2pa':bool(report.get('has_c2pa')),'c2pa_validation':'未校验签名和颁发机构',
        'has_ai_metadata':bool(report.get('has_ai_metadata')),
        'marks':marks,'mark_error':mark_error,'pixel':pixel_result,'pixel_error':pixel_error,
        'detail':report,'limits':['来源记录可被修改；未检出标记不代表是真实照片。',
            '可读取的隐形水印仅限本工具文件标记与本工具 DCT 方案；C2PA、来源记录和隐形字符属于结构或字符线索。']}

def atomic_write(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.wms_',delete=False) as stream:
        temporary=Path(stream.name);stream.write(data)
    try:os.replace(temporary,path)
    finally:
        if temporary.exists():temporary.unlink()

def unique_output(folder,source,label,suffix=None,output_name=''):
    stem=output_name or source.stem+'_'+label
    folder=Path(folder).expanduser().resolve();folder.mkdir(parents=True,exist_ok=True)
    suffix=suffix or source.suffix
    target=folder/(stem+suffix);counter=2
    while target.exists() or target.resolve()==source.resolve():
        target=folder/(stem+f'_{counter}'+suffix);counter+=1
    return target


def add(path,folder,text,password='',file_mark=True,pixel=False,strength=24,output_name=''):
    output_name=normalize_output_name(output_name)
    path=check_file(path);fmt,original=format_of(path)
    if not text.strip():raise ValueError('请输入水印内容')
    if len(text.encode('utf-8'))>1024:raise ValueError('水印内容最多 1024 字节')
    if not file_mark and not pixel:raise ValueError('至少选择一种水印方式')
    data=original;outfmt=fmt;suffix=None
    if pixel:
        if fmt not in IMAGE_FORMATS:raise ValueError('像素水印只支持位图；其他格式请选择文件标记')
        data=dct_codec(path,text=text,password=password,strength=strength)
        outfmt='png';suffix='.png'
    if file_mark:data=native_mark(data,outfmt,payload(text,password))
    output=unique_output(folder,path,'隐形水印',suffix,output_name)
    atomic_write(output,data)
    # Re-read the actual saved file and verify the payload, not just the encoder.
    result=inspect(output,password,pixel)
    if file_mark and not any(mark.get('text')==text for mark in result['marks']):
        raise RuntimeError('输出文件未通过自定义文件标记复检')
    if pixel and (not result['pixel'] or result['pixel'].get('text')!=text):
        raise RuntimeError('输出图片未通过像素水印复检')
    result.update({'output':str(output),'operation':'添加隐形水印','conclusion':'已添加水印并通过内容复检'})
    if pixel:result['actions']=['像素处理以 PNG 导出；会改变像素，并可能重写原文件的其他信息。']
    return result



def execute(operation,paths,options,progress=None,cancel=None):
    if operation not in ('inspect','add'):
        raise ValueError('仅支持添加水印或检测；该操作不可用')
    results=[];paths=list(paths)
    for index,path in enumerate(paths):
        if cancel and cancel.is_set():break
        if progress:progress(f'{index+1}/{len(paths)} · {Path(path).name}')
        try:
            if operation=='inspect':result=inspect(path,options.get('password',''),options.get('pixel',False))
            elif operation == 'add':
                arguments=dict(options);arguments['folder']=arguments.get('folder') or str(Path(path).parent)
                if len(paths)>1:
                    name=normalize_output_name(arguments.get('output_name',''))
                    arguments['output_name']=numbered_name(name,index+1,len(paths))
                result=add(path,**arguments)
            else:raise ValueError('仅支持添加水印或检测；该操作不可用')
            result['ok']=True
        except Exception as error:result={'file':str(path),'ok':False,'error':str(error)}
        results.append(result)
    return results
