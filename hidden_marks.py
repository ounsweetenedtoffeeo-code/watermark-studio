"""Model-free native file marks, authenticated payloads and block-DCT image marks."""
from __future__ import annotations
import base64, hashlib, hmac, io, json, re, struct, uuid, zipfile, zlib
from pathlib import Path
import xml.etree.ElementTree as ET

NAME = 'WatermarkStudio'
UUID = bytes.fromhex('32d4d963d5c349ea96589a1a1a5e5501')
START, END = '\u2063\u2060\u2063', '\u2063\u2060\u2060'
COMMENT = re.compile(rb'<!--WatermarkStudio:([A-Za-z0-9+/=]+)-->')
TEXT_MARK = re.compile(START+'([\u200b\u200c]+)'+END)

def payload(text, password=''):
    body = json.dumps({'v':1,'id':uuid.uuid4().hex,'text':text}, ensure_ascii=False,
        separators=(',',':')).encode('utf-8')
    return json.dumps({'body':base64.b64encode(body).decode(),
        'crc':f'{zlib.crc32(body):08x}',
        'mac':hmac.new(password.encode(), body, hashlib.sha256).hexdigest() if password else ''},
        separators=(',',':')).encode()

def unpack(raw, password=''):
    try:
        envelope=json.loads(raw); body=base64.b64decode(envelope['body'],validate=True)
        if envelope['crc'] != f'{zlib.crc32(body):08x}':return None
        result=json.loads(body)
        mac=envelope.get('mac')
        result['verification']='无需密钥'
        if mac:
            valid=hmac.compare_digest(mac,hmac.new(password.encode(),body,hashlib.sha256).hexdigest())
            result['verification']='密钥校验通过' if valid else '未通过密钥校验'
        return result
    except (ValueError,KeyError,TypeError,UnicodeError):return None

def text_decode(data):
    if data.startswith(b'\xff\xfe'):return data[2:].decode('utf-16-le'),'utf-16-le',b'\xff\xfe'
    if data.startswith(b'\xfe\xff'):return data[2:].decode('utf-16-be'),'utf-16-be',b'\xfe\xff'
    if data.startswith(b'\xef\xbb\xbf'):return data[3:].decode('utf-8'),'utf-8',b'\xef\xbb\xbf'
    try:return data.decode('utf-8'),'utf-8',b''
    except UnicodeError:return data.decode('gb18030'),'gb18030',b''

def png_chunks(data):
    offset=8
    while offset+12<=len(data):
        length=struct.unpack_from('>I',data,offset)[0]; end=offset+12+length
        if end>len(data):raise ValueError('PNG 块不完整')
        yield data[offset+4:offset+8],data[offset+8:end-4],data[offset:end]
        offset=end
        if data[offset-length-8:offset-length-4]==b'IEND':break

def png_chunk(kind,body):
    return struct.pack('>I',len(body))+kind+body+struct.pack('>I',zlib.crc32(kind+body))

def boxes(data):
    offset=0
    while offset+8<=len(data):
        length,kind=struct.unpack_from('>I4s',data,offset);header=8
        if length==1:
            if offset+16>len(data):raise ValueError('媒体扩展块不完整')
            length=struct.unpack_from('>Q',data,offset+8)[0];header=16
        if length==0:length=len(data)-offset
        if length<header or offset+length>len(data):raise ValueError('媒体块不完整')
        yield kind,data[offset+header:offset+length],data[offset:offset+length]
        offset+=length
    if offset!=len(data):raise ValueError('媒体尾部不完整，拒绝修改')

def riff_chunks(data):
    offset=12
    while offset+8<=len(data):
        kind=data[offset:offset+4];length=struct.unpack_from('<I',data,offset+4)[0]
        end=offset+8+length+(length&1)
        if end>len(data):raise ValueError('RIFF 块不完整')
        yield kind,data[offset+8:offset+8+length],data[offset:end]
        offset=end
    if offset!=len(data):raise ValueError('RIFF 尾部不完整')

def riff_chunk(kind,body):
    return kind+struct.pack('<I',len(body))+body+(b'\0' if len(body)&1 else b'')

def tiff_mark(data,raw):
    endian='<' if data[:2]==b'II' else '>'
    magic=struct.unpack_from(endian+'H',data,2)[0]
    big=magic==43
    if magic not in (42,43):raise ValueError('无效 TIFF')
    numfmt,offfmt,entrysize,rootpos=('Q','Q',20,8) if big else ('H','I',12,4)
    size=8 if big else 4; countsize=8 if big else 2
    root=struct.unpack_from(endian+offfmt,data,rootpos)[0]
    count=struct.unpack_from(endian+numfmt,data,root)[0]
    if count>65535 or root+countsize+count*entrysize+size>len(data):raise ValueError('TIFF IFD 不完整')
    entries=[];found=[];original_info=None
    for index in range(count):
        entry=data[root+countsize+index*entrysize:root+countsize+(index+1)*entrysize]
        tag,kind=struct.unpack_from(endian+'HH',entry)
        if tag==65000 and kind==2:
            length=struct.unpack_from(endian+offfmt,entry,4)[0]
            position=4+size
            offset=struct.unpack_from(endian+offfmt,entry,position)[0]
            content=entry[position:position+length] if length<=size else data[offset:offset+length]
            if unpack(content.rstrip(b'\0')) is not None:
                if length>size and offset>=24 and data[offset-24:offset-16]==b'WMSIFD1\0':
                    oldroot,oldlength=struct.unpack_from('<QQ',data,offset-16)
                    if oldlength<=len(data) and oldroot<oldlength:original_info=(oldroot,oldlength)
                found.append(content.rstrip(b'\0'));continue
        entries.append(entry)
    if raw is False:return found
    if original_info is not None:
        oldroot,oldlength=original_info
        restored=bytearray(data[:oldlength]);struct.pack_into(endian+offfmt,restored,rootpos,oldroot)
        return bytes(restored) if raw is None else tiff_mark(bytes(restored),raw)
    if raw is None and not found:return data
    output=bytearray(data)
    if len(output)&1:output+=b'\0'
    if raw is not None:
        output+=b'WMSIFD1\0'+struct.pack('<QQ',root,len(data))
        value=raw+b'\0';offset=len(output);output+=value
        entry=struct.pack(endian+'HH'+offfmt,65000,2,len(value))
        entry+=value.ljust(size,b'\0') if len(value)<=size else struct.pack(endian+offfmt,offset)
        entries.append(entry)
    if len(output)&1:output+=b'\0'
    newroot=len(output)
    entries.sort(key=lambda entry:struct.unpack_from(endian+'H',entry)[0])
    nextoffset=data[root+countsize+count*entrysize:root+countsize+count*entrysize+size]
    output+=struct.pack(endian+numfmt,len(entries))+b''.join(entries)+nextoffset
    struct.pack_into(endian+offfmt,output,rootpos,newroot)
    return bytes(output)

def zip_mark(data,fmt,raw):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist())>512<<20:raise ValueError('文档解压内容过大')
        members={item.filename:archive.read(item) for item in archive.infolist()}
        infos={item.filename:item for item in archive.infolist()}
    if fmt in ('docx','xlsx','pptx'):
        path='docProps/custom.xml';namespace='http://schemas.openxmlformats.org/officeDocument/2006/custom-properties'
        vt='http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes'
        root=ET.fromstring(members[path]) if path in members else ET.Element('{'+namespace+'}Properties')
        found=[node[0].text.encode() for node in root if node.get('name')==NAME and len(node)]
        if raw is False:return found
        for node in list(root):
            if node.get('name')==NAME:root.remove(node)
        if raw is not None:
            pid=max([int(node.get('pid','1')) for node in root]+[1])+1
            node=ET.SubElement(root,'{'+namespace+'}property',{'fmtid':'{D5CDD505-2E9C-101B-9397-08002B2CF9AE}',
                'pid':str(pid),'name':NAME})
            ET.SubElement(node,'{'+vt+'}lpwstr').text=raw.decode()
        # Leave an empty custom part in place: links and content types stay valid.
        members[path]=ET.tostring(root,encoding='utf-8',xml_declaration=True)
        cn='http://schemas.openxmlformats.org/package/2006/content-types'
        ct=ET.fromstring(members['[Content_Types].xml'])
        if not any(node.get('PartName')=='/'+path for node in ct):
            ET.SubElement(ct,'{'+cn+'}Override',{'PartName':'/'+path,
                'ContentType':'application/vnd.openxmlformats-officedocument.custom-properties+xml'})
        members['[Content_Types].xml']=ET.tostring(ct,encoding='utf-8',xml_declaration=True)
        rn='http://schemas.openxmlformats.org/package/2006/relationships'
        rel=ET.fromstring(members['_rels/.rels'])
        if not any(node.get('Target','').lstrip('/')==path for node in rel):
            identifiers={node.get('Id') for node in rel};index=1
            while 'rIdWMS'+str(index) in identifiers:index+=1
            ET.SubElement(rel,'{'+rn+'}Relationship',{'Id':'rIdWMS'+str(index),'Target':path,
                'Type':'http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties'})
        members['_rels/.rels']=ET.tostring(rel,encoding='utf-8',xml_declaration=True)
    elif fmt=='odt':
        path='meta.xml';root=ET.fromstring(members[path]);ns='urn:oasis:names:tc:opendocument:xmlns:meta:1.0'
        meta=next((node for node in root.iter() if node.tag.endswith('}meta')),None)
        if meta is None:raise ValueError('ODT 缺少元数据节点')
        found=[node.text.encode() for node in meta if node.get('{'+ns+'}name')==NAME and node.text]
        if raw is False:return found
        for node in list(meta):
            if node.get('{'+ns+'}name')==NAME:meta.remove(node)
        if raw is not None:ET.SubElement(meta,'{'+ns+'}user-defined',{'{'+ns+'}name':NAME}).text=raw.decode()
        members[path]=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    elif fmt=='epub':
        container=ET.fromstring(members['META-INF/container.xml'])
        path=next(node.get('full-path') for node in container.iter() if node.tag.endswith('}rootfile'))
        root=ET.fromstring(members[path]);meta=next(node for node in root if node.tag.endswith('}metadata'))
        found=[base64.b64decode(node.get('content','')) for node in meta if node.get('name')==NAME]
        if raw is False:return found
        for node in list(meta):
            if node.get('name')==NAME:meta.remove(node)
        if raw is not None:ET.SubElement(meta,'{http://www.idpf.org/2007/opf}meta',{'name':NAME,
            'content':base64.b64encode(raw).decode()})
        members[path]=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    else:raise ValueError('不支持这种 ZIP 文档')
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as archive:
        # EPUB/ODT mimetype must remain first and uncompressed.
        for path,content in members.items():
            item=infos.get(path,zipfile.ZipInfo(path))
            archive.writestr(item,content)
    return output.getvalue()

def native_mark(data,fmt,raw):
    """raw=False reads, None removes our own mark, bytes replaces/adds it."""
    reading=raw is False;found=[]
    if fmt=='png':
        chunks=list(png_chunks(data));output=data[:8]
        for kind,body,original in chunks:
            own=kind==b'iTXt' and body.startswith(NAME.encode()+b'\0\0\0\0\0')
            if own:found.append(body[len(NAME)+5:])
            if not own:
                if kind==b'IEND' and raw not in (None,False):output+=png_chunk(b'iTXt',NAME.encode()+b'\0\0\0\0\0'+raw)
                output+=original
    elif fmt=='jpeg':
        offset=2;output=b'\xff\xd8'
        prefix=b'http://ns.adobe.com/xap/1.0/\0'
        while offset<len(data):
            if data[offset:offset+2] in (b'\xff\xda',b'\xff\xd9'):break
            if data[offset]!=255:raise ValueError('JPEG 段无效')
            length=struct.unpack_from('>H',data,offset+2)[0];end=offset+2+length
            if length<2 or end>len(data):raise ValueError('JPEG 段不完整')
            segment=data[offset:end];match=COMMENT.search(segment) if segment.startswith(b'\xff\xe1') else None
            if match:found.append(base64.b64decode(match[1]))
            else:output+=segment
            offset=end
        if raw not in (None,False):
            # A valid XMP packet; the payload is carried by a private namespace.
            encoded=base64.b64encode(raw)
            body=prefix+b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'+b'<!--WatermarkStudio:'+encoded+b'-->'+b'</x:xmpmeta>'
            output+=b'\xff\xe1'+struct.pack('>H',len(body)+2)+body
        output+=data[offset:]
    elif fmt in ('webp','wav'):
        output=data[8:12];chunks=list(riff_chunks(data))
        for kind,body,original in chunks:
            own=kind==b'wmst'
            if own:found.append(body)
            else:output+=original
        if raw not in (None,False):output+=riff_chunk(b'wmst',raw)
        output=b'RIFF'+struct.pack('<I',len(output))+output
    elif fmt in ('avif','heic','mp4','mov','m4v','m4a'):
        output=b''
        for kind,body,original in boxes(data):
            if kind==b'uuid' and body.startswith(UUID):found.append(body[16:])
            else:
                # Size zero extends to EOF; materialize it before appending a box.
                if original[:4]==b'\0\0\0\0':original=struct.pack('>I',len(original))+original[4:]
                output+=original
        if raw not in (None,False):output+=struct.pack('>I4s',24+len(raw),b'uuid')+UUID+raw
    elif fmt=='bmp':
        prefix=b'WMSBMP1\0';match=data.rfind(prefix)
        if match>=54:
            length=struct.unpack_from('<I',data,match+8)[0]
            if match+12+length==len(data):found.append(data[match+12:]);data=data[:match]
        output=data
        if raw not in (None,False):output+=prefix+struct.pack('<I',len(raw))+raw
        output=output[:2]+struct.pack('<I',len(output))+output[6:]
    elif fmt=='gif':
        # Comment extensions can occur between any image/control blocks.
        pattern=re.compile(rb'\x21\xfe(?:[^\0][\s\S]*?)\0')
        # Parse the complete stream, rather than matching compressed pixel bytes.
        offset=13+(3*(2**((data[10]&7)+1)) if data[10]&128 else 0);output=data[:offset]
        def subblocks(pos):
            start=pos;value=b''
            while True:
                if pos>=len(data):raise ValueError('GIF 子块不完整')
                size=data[pos];pos+=1
                if not size:break
                if pos+size>len(data):raise ValueError('GIF 子块越界')
                value+=data[pos:pos+size];pos+=size
            return pos,value
        while offset<len(data):
            start=offset;tag=data[offset];offset+=1;own=False
            if tag==0x3b:
                if raw not in (None,False):
                    value=NAME.encode()+b':'+raw
                    output+=b'\x21\xfe'+b''.join(bytes([len(value[i:i+255])])+value[i:i+255] for i in range(0,len(value),255))+b'\0'
                output+=data[start:];break
            if tag==0x21:
                label=data[offset];offset,value=subblocks(offset+1)
                if label==0xfe and value.startswith(NAME.encode()+b':'):found.append(value[len(NAME)+1:]);own=True
            elif tag==0x2c:
                if offset+9>len(data):raise ValueError('GIF 图像头不完整')
                flags=data[offset+8];offset+=9
                if flags&128:offset+=3*(2**((flags&7)+1))
                offset,_=subblocks(offset+1)
            else:raise ValueError('GIF 标记无效')
            if not own:output+=data[start:offset]
    elif fmt=='tiff':return tiff_mark(data,raw)
    elif fmt in ('docx','xlsx','pptx','odt','epub'):return zip_mark(data,fmt,raw)
    elif fmt=='pdf':
        import pymupdf
        with pymupdf.open(stream=data,filetype='pdf') as document:
            if document.needs_pass:raise ValueError('加密 PDF 请先使用可视水印板块导出解密副本')
            kind,value=document.xref_get_key(-1,'Info')
            info=int(value.split()[0]) if kind=='xref' else 0
            if info:
                kind,value=document.xref_get_key(info,NAME)
                if kind=='string':found.append(value.encode())
            if reading:return found
            if not info:
                info=document.get_new_xref();document.update_object(info,'<<>>')
                document.xref_set_key(-1,'Info',f'{info} 0 R')
            document.xref_set_key(info,NAME,pymupdf.get_pdf_str(raw.decode()) if raw else 'null')
            output=document.tobytes(garbage=4,deflate=True)
    elif fmt in ('mp3','flac'):
        if fmt=='mp3':
            from mutagen.id3 import ID3,TXXX,ID3NoHeaderError
            buffer=io.BytesIO(data)
            try:tags=ID3(buffer)
            except ID3NoHeaderError:tags=ID3()
            found=[str(frame.text[0]).encode() for frame in tags.getall('TXXX') if frame.desc==NAME and frame.text]
            if reading:return found
            for key in list(tags.keys()):
                if key=='TXXX:'+NAME:del tags[key]
            if raw is not None:tags.add(TXXX(encoding=3,desc=NAME,text=[raw.decode()]))
            buffer.seek(0);tags.save(buffer,v2_version=4,padding=lambda _:0);output=buffer.getvalue()
        else:
            from mutagen.flac import FLAC
            buffer=io.BytesIO(data);tags=FLAC(buffer);found=[value.encode() for value in tags.get(NAME,[])]
            if reading:return found
            if NAME in tags:del tags[NAME]
            if raw is not None:tags[NAME]=[raw.decode()]
            buffer.seek(0);tags.save(buffer,padding=lambda _:0);output=buffer.getvalue()
    elif fmt in ('text','md','html','svg','tex'):
        if fmt=='text':
            text,encoding,bom=text_decode(data)
            for match in TEXT_MARK.finditer(text):
                bits=''.join('1' if char=='\u200c' else '0' for char in match[1])
                if len(bits)%8==0:found.append(bytes(int(bits[i:i+8],2) for i in range(0,len(bits),8)))
            text=TEXT_MARK.sub('',text)
            if raw not in (None,False):
                text+=START+''.join('\u200c' if bit=='1' else '\u200b' for byte in raw for bit in f'{byte:08b}')+END
            try:output=bom+text.encode(encoding)
            except UnicodeError:raise ValueError('该文字编码不支持零宽水印，请另存为 UTF-8 后添加')
        else:
            found=[base64.b64decode(match[1]) for match in COMMENT.finditer(data)]
            output=COMMENT.sub(b'',data)
            if raw not in (None,False):
                mark=b'<!--WatermarkStudio:'+base64.b64encode(raw)+b'-->'
                if fmt=='svg':
                    # XML permits comments after the declaration, before the root.
                    match=re.match(rb'(?:\xef\xbb\xbf)?\s*<\?xml[^?]*\?>',output)
                    position=match.end() if match else (3 if output.startswith(b'\xef\xbb\xbf') else 0)
                    output=output[:position]+mark+output[position:]
                elif fmt=='tex':output+=b'\n% '+mark+b'\n'
                else:output+=b'\n'+mark+b'\n'
    else:raise ValueError('此格式无法添加自定义标记')
    return found if reading else output

def dct_codec(path, text=None, password='', strength=24):
    """Pair-coefficient block DCT, repeated CRC-framed UTF-8 payload. No ML weights."""
    import numpy as np
    import pillow_heif
    from PIL import Image,ImageOps
    pillow_heif.register_heif_opener()
    with Image.open(path) as source:
        if getattr(source,'n_frames',1)>1:raise ValueError('像素水印请使用单帧图片；动画可使用文件标记')
        picture=ImageOps.exif_transpose(source).convert('RGBA')
    pixels=np.array(picture);h,w=pixels.shape[:2];bh,bw=h//8,w//8
    if bh*bw<768:raise ValueError('图片太小，像素水印需要约 256 × 256 像素或更大')
    plane=pixels[:bh*8,:bw*8,2].astype(np.float64)
    blocks=plane.reshape(bh,8,bw,8).transpose(0,2,1,3).reshape(-1,8,8)
    k=np.arange(8)[:,None];n=np.arange(8)[None,:]
    matrix=np.cos(np.pi*(2*n+1)*k/16)*.5;matrix[0]/=np.sqrt(2)
    coefficients=matrix@blocks@matrix.T
    seed=int.from_bytes(hashlib.sha256(('WMS-DCT-1:'+password).encode()).digest()[:8],'big')
    order=np.random.default_rng(seed).permutation(len(blocks))
    def read_bits(count):
        if count*3>len(order):return None
        positions=order[:count*3].reshape(count,3)
        values=coefficients[positions,2,3]>coefficients[positions,3,2]
        return (values.sum(axis=1)>=2).astype(np.uint8)
    def read_bytes(count):
        values=read_bits(count*8)
        return None if values is None else np.packbits(values).tobytes()
    if text is None:
        header=read_bytes(8)
        if not header or header[:6]!=b'WMSD01':return None
        length=int.from_bytes(header[6:8],'big')
        if length>1024:return None
        packet=read_bytes(8+length+4)
        if not packet:return None
        body=packet[8:-4]
        if zlib.crc32(body)!=int.from_bytes(packet[-4:],'big'):return None
        try:return {'text':body.decode('utf-8'),'verification':'CRC 校验通过','scheme':'DCT 像素水印'}
        except UnicodeError:return None
    body=text.encode('utf-8');packet=b'WMSD01'+len(body).to_bytes(2,'big')+body+zlib.crc32(body).to_bytes(4,'big')
    bits=np.unpackbits(np.frombuffer(packet,dtype=np.uint8))
    if len(bits)*3>len(order):raise ValueError('水印文字超出图片容量，请缩短文字或选择更大图片')
    positions=order[:len(bits)*3];targets=np.repeat(bits,3)
    a,b=coefficients[positions,2,3],coefficients[positions,3,2]
    difference=a-b;desired=np.where(targets,strength,-strength)
    correction=np.where((difference*desired)<strength*strength,(desired-difference)/2,0)
    coefficients[positions,2,3]+=correction;coefficients[positions,3,2]-=correction
    restored=matrix.T@coefficients@matrix
    plane=restored.reshape(bh,bw,8,8).transpose(0,2,1,3).reshape(bh*8,bw*8)
    pixels[:bh*8,:bw*8,2]=np.clip(np.rint(plane),0,255).astype(np.uint8)
    result=io.BytesIO();Image.fromarray(pixels).save(result,format='PNG')
    return result.getvalue()
