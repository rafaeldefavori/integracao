"""Portal das clínicas, isolado da sessão interna do laboratório."""
import hashlib
import json
import os
import secrets
from datetime import date
from typing import Literal
from fastapi import Query, APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, field_validator
from . import cadastros_reserva
from .db import transaction, records, conflict, lock_source, one, event

router=APIRouter()
COOKIE='__Host-iap-requisicao'
ACCESS="tipo='ATENDIMENTO' AND ativo=1 AND libera_requisicao_online=1"
USERS='INTERNET.dbo.t_usuarios_internet'
GRANTS="""EXISTS(SELECT 1 FROM INTERNET.dbo.t_usuarios_internet_perm g WHERE g.id_usuario_internet=? AND g.id_origens_pagto=r.origem_pagto)
 AND EXISTS(SELECT 1 FROM INTERNET.dbo.t_usuarios_internet_perm_procedencia g WHERE g.id_usuario_internet=? AND g.id_procedencia=r.procedencia)"""

def same_site(req):
    if req.headers.get('origin')!=os.environ['PUBLIC_ORIGIN']:
        raise HTTPException(403,'Origem da operação inválida.')

def digest(value): return hashlib.sha256(value.encode()).digest()

def identity(c,req):
    if req.method!='GET': same_site(req)
    token=req.cookies.get(COOKIE,'')
    if len(token)!=64: raise HTTPException(401,'Entre com sua conta do Laudo Online.')
    u=c.execute(f"""SELECT no_usuario,login,nome_usuario,libera_cito,libera_anato FROM {USERS} u
        JOIN dbo.IntegradorReqSessao s ON s.titular=u.no_usuario WHERE s.token=? AND s.expira>SYSUTCDATETIME() AND {ACCESS}""",digest(token)).fetchone()
    if not u: raise HTTPException(401,'Sessão expirada ou acesso desabilitado.')
    req.state.usuario=u.login
    return u

class Login(BaseModel):
    login:str=Field(min_length=1,max_length=100)
    senha:str=Field(min_length=1,max_length=200)

@router.get('/requisicoes/')
def home(): return FileResponse(Path(__file__).with_name('static')/'requisicao.html')

@router.post('/requisicoes/api/login')
def login(body:Login,request:Request,response:Response):
    same_site(request)
    request.state.usuario=body.login.strip()
    key=digest(body.login.strip().casefold()); ip=request.headers.get('x-real-ip') or request.client.host
    with transaction() as c:
        c.execute("DELETE dbo.IntegradorReqLogin WHERE em<DATEADD(minute,-10,SYSUTCDATETIME()); DELETE dbo.IntegradorReqSessao WHERE expira<SYSUTCDATETIME()")
        if c.execute("SELECT COUNT(*) FROM dbo.IntegradorReqLogin WITH(UPDLOCK,HOLDLOCK) WHERE chave=? OR ip=?",key,ip[:64]).fetchval()>=30:
            raise HTTPException(429,'Aguarde para tentar novamente.')
        c.execute('INSERT dbo.IntegradorReqLogin(chave,ip) VALUES(?,?)',key,ip[:64])
        users=c.execute(f"SELECT TOP(2) no_usuario FROM {USERS} WHERE {ACCESS} AND login=? AND senha COLLATE Latin1_General_100_BIN2=?",body.login.strip(),body.senha.strip()).fetchall()
        ok=len(users)==1 and body.senha.strip().lower()!='passiap'
        if ok:
            token=secrets.token_hex(32)
            c.execute("INSERT dbo.IntegradorReqSessao VALUES(?,?,DATEADD(hour,8,SYSUTCDATETIME()))",digest(token),users[0][0])
            c.execute('DELETE dbo.IntegradorReqLogin WHERE chave=? AND ip=?',key,ip[:64])
    if not ok: raise HTTPException(401,'Login inválido ou requisição online não liberada.')
    response.set_cookie(COOKIE,token,secure=True,httponly=True,samesite='strict',path='/',max_age=28800)
    return {'autenticado':True}

@router.post('/requisicoes/api/sair')
def logout(request:Request,response:Response):
    same_site(request)
    with transaction() as c:
        identity(c,request)
        c.execute('DELETE dbo.IntegradorReqSessao WHERE token=?',digest(request.cookies.get(COOKIE,'')))
    response.delete_cookie(COOKIE,path='/',secure=True,httponly=True,samesite='strict')
    return {'saiu':True}

def options(c,u):
    return dict(usuario=u.nome_usuario,tipos=[k for k,ok in [('ANATO',u.libera_anato),('CITO',u.libera_cito)] if ok],
        origens=records(c.execute("""SELECT DISTINCT a.Id_Origem_Pagto id,a.Denominacao nome FROM dbo.T_Origens_Pagto a
          JOIN INTERNET.dbo.t_usuarios_internet_perm p ON a.Id_Origem_Pagto=p.id_origens_pagto WHERE p.id_usuario_internet=? ORDER BY nome""",u.no_usuario)),
        procedencias=[i[0] for i in c.execute("""SELECT DISTINCT a.Denominacao FROM dbo.T_Procedencia_Entrega a
          JOIN INTERNET.dbo.t_usuarios_internet_perm_procedencia p ON a.Denominacao=p.id_procedencia WHERE p.id_usuario_internet=? ORDER BY a.Denominacao""",u.no_usuario)])

@router.get('/requisicoes/api/contexto')
def context(request:Request):
    with transaction() as c: return options(c,identity(c,request))

class Material(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    seq:int|None=Field(default=None,ge=1)
    descricao:str=Field(min_length=1,max_length=500)

class Form(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True,extra='forbid')
    tipo:Literal['ANATO','CITO']
    origem:int=Field(gt=0)
    procedencia:str=Field(min_length=1,max_length=50)
    nome:str=Field(min_length=3,max_length=80)
    nascimento:date
    sexo:Literal['F','M','Outro']
    medico:str=Field(min_length=2,max_length=80)
    material:str=Field(default="",max_length=500)
    frascos:list[Material]|None=Field(default=None,min_length=1,max_length=100)
    clinica:str=Field(default='',max_length=3500)
    crm:str=Field(default='',max_length=30)
    cpf:str=Field(default='',max_length=16)
    celular:str=Field(default='',max_length=25)
    convenio:str=Field(default='',max_length=80)
    carteira:str=Field(default='',max_length=80)
    email:str=Field(default='',max_length=180)
    cidade:str=Field(default='',max_length=100)
    data:date
    dados:dict[str,str]=Field(default_factory=dict,max_length=22)
    versao:int=Field(default=0,ge=0)
    @field_validator('nascimento')
    @classmethod
    def dob(cls,v):
        if not date(1900,1,1)<=v<=date.today(): raise ValueError('Nascimento inválido.')
        return v
    @field_validator('dados')
    @classmethod
    def extra_fields(cls,v):
        allowed={'Natureza do material','AP anterior','Diagnóstico anterior','Radioterapia / quimioterapia / cirurgia prévia','Método','Pesquisa','DUM','Gestação / puerpério / menopausa','Citologia anterior','Medicação / DIU','Rádio / quimioterapia prévia','Exame atual','Macroscopia do colo'}
        if set(v)-allowed or any(len(s)>1000 for s in v.values()): raise ValueError('Campo complementar inválido.')
        return v

def audit(c,key,acao,user,detalhe=None):
    c.execute('INSERT dbo.IntegradorReqHistorico(pedido,acao,usuario,detalhe) VALUES(?,?,?,?)',key,acao,user,detalhe)

def payload(body): return json.dumps(body.model_dump(mode='json',exclude={'versao'}),ensure_ascii=False)

def owned(c,u,key,lock=False):
    hint=' WITH(UPDLOCK,HOLDLOCK)' if lock else ''
    row=c.execute(f"""SELECT r.* FROM dbo.IntegradorReq r{hint} WHERE r.id=? AND r.titular=? AND {GRANTS}
        AND ((r.tipo='CITO' AND ?=1) OR (r.tipo='ANATO' AND ?=1))""",key,u.no_usuario,u.no_usuario,u.no_usuario,int(bool(u.libera_cito)),int(bool(u.libera_anato))).fetchone()
    if not row: raise HTTPException(404,'Requisição não localizada.')
    return row

def doclist(c,key):
    return records(c.execute("""SELECT CONVERT(varchar(36),id) id,titulo,nome,categoria,mime,bytes,autor,criado,copiado,
        CASE WHEN erro IS NOT NULL THEN 'A tentar novamente' WHEN id_doc IS NOT NULL AND EXISTS(SELECT 1 FROM dbo.IntegradorMaterialManual m
          WHERE m.ativo=1 AND m.pedido=d.pedido AND NOT EXISTS(SELECT 1 FROM dbo.IntegradorDocDestino x WHERE x.doc=d.id AND x.exame=m.exame))
          THEN 'Parcial · aguardando demais frascos' WHEN id_doc IS NOT NULL THEN 'Importado' ELSE 'Aguardando importação' END situacao
        FROM dbo.IntegradorReqDoc d WHERE pedido=? ORDER BY criado,id""",key))

def materials(c,key):
    return records(c.execute("""SELECT m.seq,m.descricao,m.frasco,m.exame,m.item,n.numero requisicao
        FROM dbo.IntegradorMaterialManual m JOIN dbo.IntegradorNumeroReq n ON n.origem=-1 AND n.pedido=m.pedido
        WHERE m.pedido=? AND m.ativo=1 ORDER BY m.seq""",key))

def sync_materials(c,key,body,imported=None):
    from .rastreio import registrar
    old={m['seq']:m for m in materials(c,key)}
    last=c.execute('SELECT ISNULL(MAX(seq),0) FROM dbo.IntegradorMaterialManual WHERE pedido=?',key).fetchval()
    if body.tipo=='CITO' and body.frascos: conflict('Citologia possui um único material.')
    if not body.frascos and not body.material: conflict('Informe o material coletado.')
    items=body.frascos or [Material(seq=min(old) if old else None,descricao=body.material)]
    keep=set()
    for m in items:
        if m.seq is None:
            last+=1
            _,fid,_=registrar(c,-1,key,last)
            seq=last
            item=key if seq==1 else 1000000000000000+fid
            c.execute('INSERT dbo.IntegradorMaterialManual(pedido,seq,item,frasco,descricao) VALUES(?,?,?,?,?)',key,seq,item,fid,m.descricao)
        else:
            seq=m.seq
            if seq not in old or seq in keep: conflict('A lista de frascos mudou. Atualize a requisição.')
            item=old[seq]['item']
            c.execute('UPDATE dbo.IntegradorMaterialManual SET descricao=? WHERE pedido=? AND seq=?',m.descricao,key,seq)
        keep.add(seq)
        if imported:
            c.execute("""UPDATE dbo.IntegradorPedidoItem SET descricao=? WHERE origem=? AND pedido=? AND item_legado=?;
             IF @@ROWCOUNT=0 INSERT dbo.IntegradorPedidoItem(origem,pedido,codigo_pai,codigo,descricao,item_legado) VALUES(?,?,?,?,?,?)""",
             m.descricao[:100],imported,key,item,imported,key,key,item,m.descricao[:100],item)
    for seq in old.keys()-keep:
        c.execute('UPDATE dbo.IntegradorMaterialManual SET ativo=0 WHERE pedido=? AND seq=?',key,seq)

def detail(c,row):
    pay=c.execute('SELECT Denominacao FROM dbo.T_Origens_Pagto WHERE Id_Origem_Pagto=?',row.origem_pagto).fetchval()
    items=materials(c,row.id)
    return dict(id=row.id,numero=items[0]["requisicao"] if items else None,frascos=items,versao=row.versao,origemNome=pay,form=json.loads(row.dados),travada=bool(row.travada),importado=row.importado,
                exame=row.exame,criado=row.criado,documentos=doclist(c,row.id))

@router.get('/requisicoes/api/pedidos/{key}')
def get(key:int,request:Request):
    with transaction() as c: return detail(c,owned(c,identity(c,request),key))

@router.get('/requisicoes/api/pedidos')
def listing(request:Request,antes:int=9223372036854775807,busca:str=Query('',max_length=100),
            tipo:Literal['ANATO','CITO']|None=None,situacao:Literal['Aguardando recebimento','Recebido','Conferido','Em andamento','Com saída','Cancelado']|None=None,
            inicio:date|None=None,fim:date|None=None):
    from datetime import timedelta
    if inicio and fim and inicio>fim:raise HTTPException(400,'Confira o período.')
    with transaction() as c:
        u=identity(c,request)
        where=[f"r.titular=? AND r.id<? AND {GRANTS} AND ((r.tipo='CITO' AND ?=1) OR (r.tipo='ANATO' AND ?=1))"]
        args=[u.no_usuario,antes,u.no_usuario,u.no_usuario,int(bool(u.libera_cito)),int(bool(u.libera_anato))]
        if tipo:where.append('r.tipo=?');args.append(tipo)
        if situacao:where.append('EXISTS(SELECT 1 FROM dbo.IntegradorPortalSituacao s WHERE s.pedido=r.id AND s.situacao=?)');args.append(situacao)
        for d,op in [(inicio,'>='),(fim+timedelta(days=1) if fim and fim<date.max else None,'<')]:
            if d:where.append("r.criado "+op+" CONVERT(datetime2,(CAST(? AS datetime2) AT TIME ZONE 'E. South America Standard Time') AT TIME ZONE 'UTC')");args.append(d)
        term=busca.strip()
        if term:
            like='%'+term.replace('[','[[]').replace('%','[%]').replace('_','[_]')+'%'
            where.append("""(JSON_VALUE(r.dados,'$.nome') COLLATE Latin1_General_CI_AI LIKE ? OR CONVERT(varchar(20),n.numero)=?
                OR EXISTS(SELECT 1 FROM dbo.IntegradorMaterialManual m WHERE m.pedido=r.id AND m.ativo=1 AND m.exame=?))""")
            args.extend([like,term.upper().removeprefix('R'),term])
        rows=records(c.execute("""SELECT TOP(40) n.numero,r.id,r.tipo,JSON_VALUE(r.dados,'$.nome') nome,r.criado,r.importado,r.exame
            FROM dbo.IntegradorReq r JOIN dbo.IntegradorNumeroReq n ON n.origem=-1 AND n.pedido=r.id WHERE """+' AND '.join(where)+' ORDER BY r.id DESC',*args))
        groups={r['id']:r for r in rows}
        for r in rows:r['materiais']=[]
        if rows:
            for m in records(c.execute('SELECT pedido,seq,exame,saida,situacao FROM dbo.IntegradorPortalSituacao WHERE pedido IN ('+','.join('?' for _ in rows)+') ORDER BY pedido,seq',*groups)):
                groups[m['pedido']]['materiais'].append(m)
        return rows

@router.post('/requisicoes/api/pedidos')
@router.put('/requisicoes/api/pedidos/{key}')
def save(body:Form,request:Request,key:int|None=None):
    with transaction() as c:
        u=identity(c,request); opts=options(c,u)
        if body.tipo not in opts['tipos'] or body.origem not in [i['id'] for i in opts['origens']] or body.procedencia not in opts['procedencias']:
            raise HTTPException(403,'Tipo, origem ou procedência não liberados.')
        imported=None
        if key is None:
            key=c.execute("""INSERT dbo.IntegradorReq(titular,origem_pagto,procedencia,tipo,dados)
                OUTPUT inserted.id VALUES(?,?,?,?,CAST(? AS nvarchar(max)))""",u.no_usuario,body.origem,body.procedencia,body.tipo,payload(body)).fetchval()
        else:
            row=owned(c,u,key,True)
            if row.importado and c.execute("SELECT 1 FROM dbo.IntegradorPedidoCancelado z JOIN dbo.IntegradorMaterialManual m ON m.item=z.item WHERE z.origem=? AND m.pedido=?",row.origem,key).fetchone():
                conflict('Esta requisição está cancelada.')
            if row.travada or row.versao!=body.versao: conflict('A requisição foi reservada ou alterada. Atualize antes de continuar.')
            c.execute("""UPDATE dbo.IntegradorReq SET dados=CAST(? AS nvarchar(max)),tipo=?,origem_pagto=?,procedencia=?,versao=versao+1,
                alterado=SYSUTCDATETIME(),paciente=NULL,conferido=NULL WHERE id=?""",payload(body),body.tipo,body.origem,body.procedencia,key)
            if row.importado:
                c.execute('UPDATE dbo.IntegradorPedido SET nome=?,paciente_conferido=NULL WHERE origem=? AND pedido=?',body.nome,row.origem,key)
                imported=row.origem
        sync_materials(c,key,body,imported)
        audit(c,key,'SALVAR',u.login,f'Revisão {body.versao+1}.')
        return detail(c,owned(c,u,key))

def origin(c):
    ids=c.execute("SELECT id_origem_int FROM dbo.t_config_integracoes WHERE ativo=1 AND NOME_SISTEMA='MANUAL WEB'").fetchall()
    if len(ids)!=1: conflict('Configure uma única origem ativa MANUAL WEB.')
    return ids[0][0]

def verify(c,source):
    if origin(c)!=source: conflict('Selecione a origem de requisições online.')

def receive(c,source,key,user):
    verify(c,source);lock_source(c,source)
    r=one(c.execute('SELECT * FROM dbo.IntegradorReq WITH(UPDLOCK,HOLDLOCK) WHERE id=?',key),'Requisição não encontrada.')
    if r.importado:
        if r.origem!=source: conflict('Requisição já recebida em outra origem.')
        return
    f=json.loads(r.dados)
    c.execute("""INSERT dbo.IntegradorPedido(origem,pedido,atendimento,nome,recebido_utc,importado_por) VALUES(?,?,?,?,?,?)""",
              source,key,key,f['nome'],r.criado,user)
    c.execute('''INSERT dbo.IntegradorPedidoItem(origem,pedido,codigo_pai,codigo,descricao,item_legado)
              SELECT ?,pedido,pedido,item,LEFT(descricao,100),item FROM dbo.IntegradorMaterialManual WHERE ativo=1 AND pedido=?''',source,key)
    c.execute('UPDATE dbo.IntegradorReq SET origem=?,importado=SYSUTCDATETIME() WHERE id=?',source,key)
    audit(c,key,'IMPORTACAO',user)

def patient_row(c,source,key):
    verify(c,source);lock_source(c,source)
    return one(c.execute('SELECT * FROM dbo.IntegradorReq WITH(UPDLOCK,HOLDLOCK) WHERE origem=? AND id=?',source,key),'Requisição não recebida.')

def confirm(c,source,key,previous,patient,reason,user,checked=True):
    r=patient_row(c,source,key);f=json.loads(r.dados)
    if not c.execute('''SELECT 1 FROM dbo.IntegradorMaterialManual m WHERE pedido=? AND ativo=1 AND NOT EXISTS(
        SELECT 1 FROM dbo.IntegradorPedidoCancelado z WHERE z.origem=? AND z.item=m.item)''',key,source).fetchone(): conflict('Requisição cancelada.')
    if r.exame or (r.paciente or 0)!=previous or not checked and r.paciente!=patient:
        conflict('A identificação mudou ou o exame já está reservado.')
    row=one(c.execute("""SELECT CASE WHEN Nome_Paciente COLLATE Latin1_General_CI_AI=? AND CAST(Data_Nascimento AS date)=? THEN 1 ELSE 0 END
        FROM dbo.T_Pacientes WHERE No_Paciente=? AND No_Paciente>0""",f['nome'],date.fromisoformat(f['nascimento']),patient),'Paciente não encontrado.')
    if checked and not row[0] and not reason.strip(): conflict('Justifique a divergência de nome ou nascimento.')
    c.execute('UPDATE dbo.IntegradorReq SET paciente=?,conferido=? WHERE id=?',patient,patient if checked else None,key)
    audit(c,key,'CONFERENCIA' if checked else 'RETIRA CONFERENCIA',user,reason or None)

def reserve(c,source,key,patient,unit,kind,user):
    from .db import unit_ok
    from .tasy_operacao import app_lock
    from .numeracao import ALOCAR_E_CRIAR_FICHAS
    verify(c,source);lock_source(c,source)
    m=one(c.execute('SELECT * FROM dbo.IntegradorMaterialManual WITH(UPDLOCK,HOLDLOCK) WHERE item=? AND ativo=1',key),'Frasco não encontrado.')
    r=patient_row(c,source,m.pedido);f=json.loads(r.dados)
    if r.conferido!=patient or r.paciente!=patient or c.execute('SELECT 1 FROM dbo.IntegradorPedidoCancelado WHERE origem=? AND item=?',source,key).fetchone():
        conflict('Confira o paciente e a situação desta requisição.')
    if m.exame: return dict(item=str(key),exame=m.exame)
    unit_ok(c,unit)
    prefix=one(c.execute("""SELECT Prefixo_Codigo FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=? AND Tipo_Geral=?
        AND Prefixo_Codigo LIKE '[A-Z]'""",kind,int(r.tipo=='ANATO')),'Selecione um tipo de exame compatível com a requisição.')[0].strip()
    yr=c.execute('SELECT YEAR(GETDATE())').fetchval();app_lock(c,f'IAP_ID_EXAME_{prefix}{yr%100:02}')
    doctor=cadastros_reserva.medico(c,f.get('crm'),f.get('medico'))
    convenio=cadastros_reserva.convenio(c,f.get('convenio'))
    clinical='\n'.join(x for x in [m.descricao,f['clinica'],*(f'{k}: {v}' for k,v in f['dados'].items() if v)] if x)
    exam=c.execute("""DECLARE @pac int=?,@tipo int=?,@med int=?,@pag int=?,@proced nvarchar(255)=?,@unidade int=?,
        @data datetime2=?,@clinica nvarchar(max)=?,@prefixo char(1)=?,@ano smallint=?,@restam int=1,@entrada datetime2=CONVERT(datetime2,(CAST(? AS datetime2) AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time'),@convenio int=?;
        DECLARE @nums TABLE(exame nvarchar(9) PRIMARY KEY);
        """+ALOCAR_E_CRIAR_FICHAS+"SELECT exame FROM @nums",patient,kind,doctor or 0,r.origem_pagto,r.procedencia,unit,date.fromisoformat(f['data']),clinical,prefix,yr,r.importado,convenio).fetchval()
    c.execute('UPDATE dbo.IntegradorMaterialManual SET exame=? WHERE item=?',exam,key)
    refresh_exam(c,m.pedido)
    event(c,source,key,exam,'RESERVA',unit,user)
    return dict(item=str(key),exame=exam)


def refresh_exam(c,pedido):
    c.execute('''UPDATE dbo.IntegradorReq SET travada=1,exame=(SELECT TOP(1) exame FROM dbo.IntegradorMaterialManual
       WHERE pedido=? AND ativo=1 AND exame IS NOT NULL ORDER BY seq) WHERE id=?''',pedido,pedido)

# Os campos complementares variam entre versões do cadastro do Laudo Online.
# Quando uma coluna textual existe no INTERNET, ela é a fonte oficial.
def campos_perfil(c):
    cols={r[0].lower() for r in c.execute("""SELECT c.name FROM INTERNET.sys.columns c
        WHERE c.object_id=OBJECT_ID('INTERNET.dbo.t_usuarios_internet')
        AND c.system_type_id IN (167,175,231,239) AND c.is_computed=0""")}
    choices={'email':('email','e_mail','email_usuario'),'crm':('crm','nr_crm','crm_usuario'),
             'telefone':('telefone','fone','telefone_usuario','celular')}
    return {k:next((x for x in names if x in cols),None) for k,names in choices.items()}

class PerfilClinica(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    nome:str=Field(min_length=2,max_length=100)
    email:str=Field(default='',max_length=180)
    crm:str=Field(default='',max_length=40)
    telefone:str=Field(default='',max_length=35)
    @field_validator('email')
    @classmethod
    def validar_email(cls,v):
        import re
        if v and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',v):raise ValueError('E-mail inválido.')
        return v

def read_perfil(c,uid,cols):
    projection=','.join((f'u.[{col}]' if col else f'p.{k}')+' AS '+k for k,col in cols.items())
    return records(c.execute(f"""SELECT u.nome_usuario nome,{projection} FROM {USERS} u
        LEFT JOIN dbo.IntegradorPerfilClinica p ON p.titular=u.no_usuario WHERE u.no_usuario=?""",uid))[0]

@router.get('/requisicoes/api/meus-dados')
def meus_dados(request:Request):
    with transaction() as c:
        u=identity(c,request)
        return read_perfil(c,u.no_usuario,campos_perfil(c))

@router.put('/requisicoes/api/meus-dados')
def salvar_perfil(body:PerfilClinica,request:Request):
    with transaction() as c:
        u=identity(c,request);cols=campos_perfil(c)
        shared={'nome_usuario':body.nome};local={}
        for k,col in cols.items():
            (shared if col else local)[col or k]=getattr(body,k)
        try:
            c.execute(f"UPDATE {USERS} SET "+','.join(f'[{k}]=?' for k in shared)+f" WHERE no_usuario=? AND {ACCESS}",*shared.values(),u.no_usuario)
        except Exception as e:
            if any(n in str(e) for n in ('(2628)','(8152)')):raise HTTPException(422,'Um campo excede o tamanho do cadastro do Laudo Online.') from None
            raise
        if local:
            c.execute("IF NOT EXISTS(SELECT 1 FROM dbo.IntegradorPerfilClinica WITH(UPDLOCK,HOLDLOCK) WHERE titular=?) INSERT dbo.IntegradorPerfilClinica(titular) VALUES(?)",u.no_usuario,u.no_usuario)
            c.execute('UPDATE dbo.IntegradorPerfilClinica SET '+','.join(k+'=?' for k in local)+' WHERE titular=?',*local.values(),u.no_usuario)
        saved=read_perfil(c,u.no_usuario,cols)
        if any((saved[k] or '').rstrip()!=v for k,v in body.model_dump().items()):
            raise HTTPException(422,'O cadastro não comporta o valor informado.')
        return saved

class TrocaSenhaClinica(BaseModel):
    model_config=ConfigDict(extra='forbid')
    atual:str=Field(min_length=1,max_length=200)
    nova:str=Field(min_length=8,max_length=200)
    confirmacao:str=Field(min_length=8,max_length=200)

@router.post('/requisicoes/api/meus-dados/senha')
def trocar_senha_clinica(body:TrocaSenhaClinica,request:Request,response:Response):
    with transaction() as c:
        u=identity(c,request)
        if body.nova!=body.confirmacao or body.nova!=body.nova.strip() or body.nova.lower()=='passiap' or body.nova==body.atual.strip():
            raise HTTPException(422,'Confira a confirmação e use uma senha nova, sem espaços nas pontas.')
        key=digest('troca-clinica:'+str(u.no_usuario))
        if c.execute("SELECT COUNT(*) FROM dbo.IntegradorReqLogin WITH(UPDLOCK,HOLDLOCK) WHERE chave=? AND em>DATEADD(minute,-10,SYSUTCDATETIME())",key).fetchval()>=8:
            raise HTTPException(429,'Aguarde dez minutos para tentar novamente.')
        current=c.execute(f"SELECT senha FROM {USERS} WITH(UPDLOCK,HOLDLOCK) WHERE no_usuario=? AND {ACCESS}",u.no_usuario).fetchval()
        ok=current and secrets.compare_digest(digest(current.rstrip()),digest(body.atual.strip()))
        if not ok:
            c.execute("INSERT dbo.IntegradorReqLogin(chave,ip) VALUES(?,?)",key,'perfil')
        else:
            try:c.execute(f'UPDATE {USERS} SET senha=? WHERE no_usuario=?',body.nova,u.no_usuario)
            except Exception as e:
                if any(n in str(e) for n in ('(2628)','(8152)')):raise HTTPException(422,'Senha maior do que o campo disponível no Laudo Online.') from None
                raise
            stored=c.execute(f'SELECT senha FROM {USERS} WHERE no_usuario=?',u.no_usuario).fetchval()
            if not stored or not secrets.compare_digest(digest(stored.rstrip()),digest(body.nova)):raise HTTPException(422,'Senha incompatível com o cadastro.')
            c.execute('DELETE dbo.IntegradorReqSessao WHERE titular=?',u.no_usuario)
            c.execute('DELETE dbo.IntegradorReqLogin WHERE chave=?',key)
    if not ok:raise HTTPException(400,'A senha atual não confere.')
    response.delete_cookie(COOKIE,path='/',secure=True,httponly=True,samesite='strict')
    return {'alterada':True}
