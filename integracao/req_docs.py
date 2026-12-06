"""Anexos privados da requisição. Promoção idempotente para o compartilhamento oficial."""
import hashlib
import os
import re
import time
import uuid
from pathlib import Path, PureWindowsPath
from contextlib import contextmanager, ExitStack
from starlette.background import BackgroundTask
from uuid import UUID
from urllib.parse import unquote
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from . import requisicao as rq
from .db import transaction, conflict, event
STAGE=Path(os.getenv('REQ_TEMP','/var/lib/requisicoes'))
LIMIT=100*1024*1024

def media(b):
    if b.startswith(b'%PDF-'): return 'application/pdf','pdf'
    if b.startswith(b'\x89PNG\r\n\x1a\n'): return 'image/png','png'
    if b.startswith(b'\xff\xd8\xff'): return 'image/jpeg','jpg'
    if b[:6] in (b'GIF87a',b'GIF89a'): return 'image/gif','gif'
    if b[:4]==b'RIFF' and b[8:12]==b'WEBP': return 'image/webp','webp'
    if b[4:8]==b'ftyp' and b[8:12] in (b'isom',b'iso2',b'avc1',b'mp41',b'mp42',b'M4V '): return 'video/mp4','mp4'
    if b[4:12]==b'ftypqt  ': return 'video/quicktime','mov'
    if b.startswith(b'\x1aE\xdf\xa3') and b'webm' in b[:4096]: return 'video/webm','webm'
    raise HTTPException(415,'Use PDF, JPEG, PNG, GIF, WebP, MP4, MOV ou WebM.')

@rq.router.post('/requisicoes/api/pedidos/{key}/anexos')
async def upload(key:int,request:Request):
    def metadata(name):
        return unquote(request.headers.get('x-requisicao-'+name,''),errors='replace').strip()
    nome=metadata('nome');descricao=metadata('descricao');categoria=metadata('tipo')
    if categoria not in ('Outros Exames','Laudo imagem','Tomografia','Ressonância','Raio-X','Outros'):
        raise HTTPException(422,'Selecione o tipo do documento.')
    if not (0<len(nome.strip())<=180 and 0<len(descricao.strip())<=240): raise HTTPException(422,'Confira o nome e a descrição.')
    with transaction() as c: rq.owned(c,rq.identity(c,request),key)
    did=uuid.uuid4(); path=STAGE/str(did); total=0; h=hashlib.sha256();header=b''
    try:
        with path.open('xb') as f:
            async for chunk in request.stream():
                total+=len(chunk)
                if total>LIMIT: raise HTTPException(413,'Limite de 100 MiB por documento.')
                header+=chunk[:4096-len(header)]
                h.update(chunk);f.write(chunk)
            f.flush();os.fsync(f.fileno())
        mime,_=media(header)
        with transaction() as c:
            u=rq.identity(c,request);rq.owned(c,u,key,True)
            if c.execute('SELECT COUNT(*) FROM dbo.IntegradorReqDoc WHERE pedido=?',key).fetchval()>=100: conflict('Limite de 100 anexos por requisição.')
            c.execute("""INSERT dbo.IntegradorReqDoc(id,pedido,titulo,nome,mime,bytes,hash,autor,categoria) VALUES(?,?,?,?,?,?,?,?,?)""",
                str(did),key,descricao.strip(),nome.strip(),mime,total,h.hexdigest(),str(u.login)[:50],categoria)
    except BaseException:
        path.unlink(missing_ok=True);raise
    return {'id':str(did)}

def smb_config(c):
    # Identificadores vêm exclusivamente do catálogo e são delimitados. Valores nunca entram no log.
    cols={str(r[0]).lower():str(r[0]) for r in c.execute("SELECT name FROM sys.columns WHERE object_id=OBJECT_ID('dbo.t_config_geral')")}
    def pick(env,names):
        choices=[os.environ[env]] if os.getenv(env) else names
        for x in choices:
            if x.lower() in cols:return '['+cols[x.lower()].replace(']',']]')+']'
        raise RuntimeError('Coluna ausente: '+env)
    names=[pick('REQ_COL_PATH',['path_documentos']),pick('REQ_COL_USER',['usuario_documentos','user_documentos','usuario_path_documentos','path_documentos_usuario','usuario_documento','user_path_documentos','path_documentos_user','usr_documentos']),
           pick('REQ_COL_PASS',['senha_documentos','senha_path_documentos','path_documentos_senha','senha_documento','pass_documentos','path_documentos_pass','password_documentos'])]
    rows=c.execute('SELECT TOP(2) '+','.join(names)+' FROM dbo.t_config_geral WHERE '+names[0]+' IS NOT NULL').fetchall()
    if len(rows)!=1:raise RuntimeError('Configuração UNC ambígua ou ausente')
    base,user,pwd=rows[0];base=PureWindowsPath(str(base).strip())
    if not base.drive.startswith('\\\\') or '..' in base.parts or not user or not pwd: raise RuntimeError('Configuração UNC inválida')
    return base, str(user).strip(), str(pwd)

def target(base,exam,did,ext):
    if not re.fullmatch('[A-Z][0-9]{7,8}',exam):raise ValueError('Exame inválido')
    return base/exam[1:3]/exam[0]/exam/(str(UUID(str(did)))+'.'+ext)

@contextmanager
def share(config):
    import smbclient
    base,user,pwd=config
    cache={}; server=base.drive.split('\\')[2]
    try:
        smbclient.register_session(server,username=user,password=pwd,connection_cache=cache,connection_timeout=10)
        yield smbclient,dict(connection_cache=cache)
    finally:smbclient.reset_connection_cache(connection_cache=cache,fail_on_error=False)

def checksum(stream):
    h=hashlib.sha256()
    while chunk:=stream.read(1024*1024):h.update(chunk)
    return h.hexdigest()

def promote(c,r,config):
    path=STAGE/str(r.id).lower()
    with path.open('rb') as f:
        mime,ext=media(f.read(4096));f.seek(0)
        if mime!=r.mime or checksum(f)!=r.hash:raise RuntimeError('Anexo temporário inconsistente')
        f.seek(0);dest=target(config[0],r.exame,r.id,ext)
        with share(config) as (s,kw):
            s.makedirs(str(dest.parent),exist_ok=True,**kw)
            if not s.path.exists(str(dest),**kw):
                tmp=str(dest)+'.part'
                with s.open_file(tmp,'wb',**kw) as out:
                    while chunk:=f.read(1024*1024):out.write(chunk)
                s.rename(tmp,str(dest),**kw)
            with s.open_file(str(dest),'rb',**kw) as remote:
                if checksum(remote)!=r.hash:raise RuntimeError('Arquivo oficial inconsistente')
    docid=c.execute("""DECLARE @d TABLE(id numeric(18)); INSERT dbo.t_documentos(id_exame,path,data,tipo,ult_resp,Descricao)
        OUTPUT inserted.id_doc INTO @d VALUES(?,?,CONVERT(datetime,(CAST(? AS datetime2) AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time'),?,?,?);
        SELECT id FROM @d""",r.exame,str(dest),r.criado,r.categoria,r.autor,r.titulo).fetchval()
    c.execute('INSERT dbo.IntegradorDocDestino(doc,exame,id_doc) VALUES(?,?,?)',str(r.id),r.exame,docid)
    c.execute('UPDATE dbo.IntegradorReqDoc SET id_doc=COALESCE(id_doc,?),oficial=COALESCE(oficial,?),copiado=SYSUTCDATETIME(),erro=NULL,tentativa=NULL WHERE id=?',docid,str(dest),str(r.id))
    rq.audit(c,r.pedido,'IMPORTA DOCUMENTO','SISTEMA',f'Documento {docid} · {r.autor}')
    return path

def process(key=None):
    did=None
    try:
        with transaction() as c:
            q="""SELECT TOP(1) d.*,m.exame,r.origem FROM dbo.IntegradorReqDoc d WITH(UPDLOCK,ROWLOCK)
                JOIN dbo.IntegradorReq r WITH(HOLDLOCK) ON d.pedido=r.id
                JOIN dbo.IntegradorMaterialManual m ON m.pedido=r.id AND m.ativo=1 AND m.exame IS NOT NULL
                WHERE NOT EXISTS(SELECT 1 FROM dbo.IntegradorDocDestino x WHERE x.doc=d.id AND x.exame=m.exame) AND r.conferido=r.paciente AND r.conferido>0"""
            if key is None:q+=" AND (d.tentativa IS NULL OR d.tentativa<DATEADD(minute,-5,SYSUTCDATETIME()))"
            else:q+=' AND d.pedido=? AND d.erro IS NULL'
            r=c.execute(q+' ORDER BY d.criado,d.id,m.seq',*(() if key is None else (key,))).fetchone()
            if not r:return False
            did=str(r.id);path=promote(c,r,smb_config(c))
            remaining=c.execute('''SELECT 1 FROM dbo.IntegradorMaterialManual m WHERE m.ativo=1 AND m.pedido=?
                AND NOT EXISTS(SELECT 1 FROM dbo.IntegradorDocDestino x WHERE x.doc=? AND x.exame=m.exame)''',r.pedido,did).fetchone()
        if not remaining:path.unlink(missing_ok=True)
        return True
    except Exception:
        if did:
            with transaction() as c:c.execute("UPDATE dbo.IntegradorReqDoc SET erro=N'Falha na cópia. Confira configuração, acesso UNC e arquivo temporário.',tentativa=SYSUTCDATETIME() WHERE id=?",did)
        raise

def preview(c,key,did,request):
    r=c.execute('SELECT * FROM dbo.IntegradorReqDoc WITH(HOLDLOCK) WHERE pedido=? AND id=?',key,str(did)).fetchone()
    if not r:raise HTTPException(404,'Anexo não encontrado.')
    headers={'Content-Disposition':'inline','Accept-Ranges':'bytes'}
    path=STAGE/str(did).lower()
    config=smb_config(c) if r.oficial else None
    if config and PureWindowsPath(r.oficial).parent.parent.parent.parent!=config[0]:conflict('O diretório oficial mudou.')
    start,end=0,r.bytes-1;partial=request.headers.get('range')
    if partial:
        m=re.fullmatch(r'bytes=(\d*)-(\d*)',partial)
        if not m or not any(m.groups()):raise HTTPException(416)
        if m[1]:start=int(m[1]);end=min(end,int(m[2])) if m[2] else end
        else:start=max(0,r.bytes-int(m[2]))
        if start>end:raise HTTPException(416,headers={'Content-Range':f'bytes */{r.bytes}'})
        headers['Content-Range']=f'bytes {start}-{end}/{r.bytes}'
    headers['Content-Length']=str(end-start+1)
    # Abre antes de liberar a transação, inclusive se o worker estiver promovendo o arquivo.
    stack=ExitStack()
    try:
        if config:
            s,kw=stack.enter_context(share(config));f=stack.enter_context(s.open_file(r.oficial,'rb',**kw))
        else:f=stack.enter_context(path.open('rb'))
        f.seek(start)
    except Exception:
        stack.close();raise HTTPException(503,'O arquivo está indisponível. Confira o armazenamento de documentos.')
    def chunks():
        try:
            left=end-start+1
            while left:
                block=f.read(min(left,1024*1024))
                if not block:break
                left-=len(block);yield block
        finally:stack.close()
    return StreamingResponse(chunks(),status_code=206 if partial else 200,media_type=r.mime,headers=headers,background=BackgroundTask(stack.close))


@rq.router.get('/requisicoes/api/pedidos/{key}/anexos/{did}')
def portal_doc(key:int,did:UUID,request:Request):
    with transaction() as c:
        rq.owned(c,rq.identity(c,request),key)
        return preview(c,key,did,request)

if __name__=='__main__':
    import logging
    while True:
        try:
            if process():continue
        except Exception as exc:logging.warning('Importação de documento pendente (%s).',type(exc).__name__)
        time.sleep(20)
