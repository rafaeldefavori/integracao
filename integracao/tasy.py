"""Consulta de pendências do Sepaco e fila compartilhada com o Delphi."""
from datetime import datetime
from xml.etree import ElementTree as ET

import httpx
from fastapi import HTTPException

from .rastreio import registrar
from . import paciente_importacao, tasy_operacao
from .db import ORIGENS_CADASTRADAS, conflict, transaction

SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
WHEB = "http://xfire.codehaus.org/WhebService"
FIELDS = """NR_PRESCRICAO NR_SEQUENCIA NR_ATENDIMENTO NR_PRONTUARIO NM_PACIENTE DT_NASCIMENTO IE_SEXO NR_CPF
    CD_PROCEDIMENTO DS_PROCEDIMENTO QT_PROCEDIMENTO CD_EXAME NM_EXAME NR_SEQ_EXAME CD_MATERIAL_EXAME DS_MATERIAL_EXAME
    CD_ESTABELECIMENTO NR_SEQ_PROC_INTERNO CD_INTERNO_INTEGRACAO CD_EXAME_INTEGRACAO CD_MATERIAL_INTEGRACAO
    CD_MEDICO NM_MEDICO NR_CRM UF_CRM CD_CONVENIO DS_CONVENIO CD_USUARIO_CONVENIO DT_PRESCRICAO DT_LIBERACAO
    DT_COLETA DT_ENTRADA IE_URGENCIA IE_SUSPENSO DS_DADO_CLINICO DS_OBSERVACAO""".split()
NUMBERS = {"NR_PRESCRICAO","NR_SEQUENCIA","NR_ATENDIMENTO","QT_PROCEDIMENTO","NR_SEQ_EXAME",
           "CD_ESTABELECIMENTO","NR_SEQ_PROC_INTERNO"}
LINK = """(v.ID_TASY_PRESCRICAO=p.ID OR (ISNULL(v.ID_TASY_PRESCRICAO,0)=0
    AND v.NR_PRESCRICAO=p.NR_PRESCRICAO AND v.NR_SEQUENCIA=p.NR_SEQUENCIA))"""
PAGE = 25


def check_origin(c, origin, *, write=False):
    # Estas tabelas legadas são exclusivas do Sepaco e não possuem coluna de origem.
    rows=c.execute("SELECT id,situacao FROM ("+ORIGENS_CADASTRADAS+
                   ") o WHERE situacao IN ('tasy','tasy_inativa')").fetchall()
    if not any(r.id==origin for r in rows):
        raise HTTPException(404,"Origem Tasy Sepaco não encontrada.")
    if len(rows)!=1:
        conflict("Há mais de um cadastro Sepaco para a mesma fila legada. Confira t_config_integracoes.")
    if write and rows[0].situacao!='tasy':
        conflict("Ative a origem Sepaco para importar.")
    if None in c.execute("""SELECT OBJECT_ID('dbo.T_Tasy_Prescricoes','U'),OBJECT_ID('dbo.T_Tasy_Exames_Vinculo','U')""").fetchone():
        conflict("Confira as tabelas do integrador Delphi Tasy na homologação.")


def envelope(login,password,dbuser):
    root=ET.Element(ET.QName(SOAP,"Envelope"))
    ET.SubElement(root,ET.QName(SOAP,"Header"))
    body=ET.SubElement(root,ET.QName(SOAP,"Body"))
    operation=ET.SubElement(body,ET.QName(WHEB,"obterListaExamesPendentes"))
    for key,value in (("nmUsuario",login),("dsSenha",password),("nmUsuarioBanco",dbuser)):
        ET.SubElement(operation,ET.QName(WHEB,key)).text=value
    return ET.tostring(root,encoding="utf-8",xml_declaration=True)


class SoapTree(ET.TreeBuilder):
    def doctype(self,*args):
        raise ValueError("DTD")


def xml(data):
    return ET.fromstring(data,parser=ET.XMLParser(target=SoapTree()))


def parse_response(raw):
    try:
        root=xml(raw)
        body=root.find(f"{{{SOAP}}}Body")
        if body is None or body.find(f"{{{SOAP}}}Fault") is not None:
            raise ValueError("SOAP")
        response=body.find("{*}obterListaExamesPendentesResponse")
        if response is None or len(response)!=1:
            raise ValueError("resposta")
        out=response[0]
        lab=out if out.tag.split('}')[-1]=='LABORATORIO' else out.find("{*}LABORATORIO")
        if lab is None:
            inner=(out.text or "").strip()
            try:
                lab=xml(inner)
            except ET.ParseError:
                # Mesmo escape de CDATA interno aceito pelo integrador Delphi.
                repaired=inner.replace("]]]]>><![CDATA[","]]>").replace("]]]]>","]]>")
                if inner==repaired:
                    raise
                lab=xml(repaired)
        exams=lab.find("{*}EXAMES")
        if lab.tag.split('}')[-1]!='LABORATORIO' or exams is None:
            raise ValueError("EXAMES")
        items={}
        for exam in exams:
            if exam.tag.split('}')[-1]!='EXAME':
                raise ValueError("EXAME")
            values=[]
            for name in FIELDS:
                value=(exam.findtext("{*}"+name) or "").strip()
                if name in NUMBERS:
                    value=int(value) if value else None
                elif name.startswith("DT_"):
                    stamp=value[:19].replace('T',' ')
                    fmt="%d/%m/%Y" if len(stamp)==10 else "%d/%m/%Y %H:%M:%S"
                    value=datetime.strptime(stamp,fmt) if stamp else None
                values.append(value)
            key=tuple(values[:2])
            if None in key or key[0]<=0 or key[1]<0:
                raise ValueError("chave")
            if key in items and items[key][0]!=values:
                conflict("O Tasy retornou dados divergentes para a mesma prescrição e sequência.")
            items[key]=values,ET.tostring(exam,encoding="unicode")
        return items
    except (ET.ParseError,ValueError,OverflowError) as exc:
        raise HTTPException(502,"Resposta SOAP inválida ou com falha. Confira o serviço de pendências do Sepaco.") from exc


def read_pending(cfg):
    endpoint,login,password,dbuser=cfg
    if not all(v and str(v).strip() for v in cfg):
        conflict("Preencha ENDPOINT_LISTAGEM, ENDPOINT_LOGIN, ENDPOINT_SENHA e BANCO_USER da origem Sepaco.")
    try:
        url=httpx.URL(endpoint.strip())
        if url.scheme!="https" or not url.host or url.userinfo or url.fragment:
            conflict("Confira o endereço HTTPS de listagem SOAP do Sepaco.")
        with httpx.stream("POST",url,headers={"Content-Type":"text/xml; charset=utf-8","SOAPAction":'""'},
                          content=envelope(login.strip(),password,dbuser.strip()),timeout=45,follow_redirects=False) as resp:
            if resp.status_code!=200:
                raise HTTPException(502,f"Consulta SOAP do Sepaco retornou HTTP {resp.status_code}.")
            raw=bytearray()
            for chunk in resp.iter_bytes():
                raw.extend(chunk)
                if len(raw)>32*1024*1024:
                    raise HTTPException(502,"A resposta de pendências excedeu 32 MiB.")
        return parse_response(bytes(raw))
    except (httpx.HTTPError,httpx.InvalidURL) as exc:
        raise HTTPException(502,"Falha na conexão HTTPS com o serviço de pendências do Sepaco.") from exc


def import_run(run):
    with transaction() as c:
        check_origin(c,run.origem,write=True)
        cfg=c.execute("""SELECT ENDPOINT_LISTAGEM,ENDPOINT_LOGIN,ENDPOINT_SENHA,BANCO_USER
            FROM dbo.t_config_integracoes WHERE id_origem_int=?""",run.origem).fetchone()
    items=read_pending(tuple(cfg))
    with transaction() as c:
        check_origin(c,run.origem,write=True)
        if not c.execute("SELECT 1 FROM dbo.IntegradorImportacaoExecucao WITH(UPDLOCK,HOLDLOCK) WHERE id=? AND fim IS NULL",run.id).fetchone():
            return
        added=set()
        policy=paciente_importacao.policy(c,run.origem)
        new=0
        params=','.join('?' for _ in FIELDS)
        for key,(values,raw) in sorted(items.items()):
            found=c.execute("""SELECT ID FROM dbo.T_Tasy_Prescricoes WITH(UPDLOCK,HOLDLOCK)
                WHERE NR_PRESCRICAO=? AND NR_SEQUENCIA=?""",*key).fetchone()
            if found:
                registrar(c,run.origem,key[0],found[0])
                c.execute("UPDATE dbo.T_Tasy_Prescricoes SET DT_ULTIMA_CONSULTA=SYSDATETIME() WHERE ID=?",found[0])
                continue
            row=c.execute(f"""INSERT dbo.T_Tasy_Prescricoes({','.join(FIELDS)},XML_REGISTRO,USUARIO_RECEBIMENTO,DT_ULTIMA_CONSULTA)
                OUTPUT inserted.ID VALUES({params},CAST(? AS nvarchar(max)),?,SYSDATETIME())""",*values,raw,run.solicitante or "SISTEMA").fetchone()
            registrar(c,run.origem,key[0],row[0])
            c.execute("INSERT dbo.IntegradorImportacaoItem(execucao,item) VALUES(?,?)",run.id,row[0])
            new+=1
            added.add(key[0])
        for pedido in sorted(added):
            tasy_operacao.auto_patient(c,run.origem,pedido,run.solicitante or "SISTEMA",policy)
        c.execute("""UPDATE dbo.IntegradorImportacaoExecucao SET novos=?,existentes=?,fim=SYSUTCDATETIME() WHERE id=?""",
                  new,len(items)-new,run.id)


def list_orders(c,origin,search,before,status):
    check_origin(c,origin)
    where=["1=1"]
    args=[]
    if before is not None:
        where.append("p.NR_PRESCRICAO<?")
        args.append(before)
    if search:
        prefix=search.replace('[','[[]').replace('%','[%]').replace('_','[_]')+'%'
        number=int(search) if search.isascii() and search.isdecimal() and int(search)<=9223372036854775807 else None
        where.append(f"""(p.NM_PACIENTE LIKE ? OR p.NR_PRESCRICAO=?
            OR p.NR_ATENDIMENTO=? OR p.ID_EXAME=? OR EXISTS(
            SELECT 1 FROM dbo.T_Tasy_Exames_Vinculo v WHERE {LINK} AND v.ID_EXAME=?))""")
        args.extend((prefix,number,number,search,search))
    if status=='cancelados':
        where.append("p.CANCELADO=1")
    if status in ('pendentes','reservados'):
        linked=f"(NULLIF(LTRIM(RTRIM(p.ID_EXAME)),'') IS NOT NULL OR EXISTS(SELECT 1 FROM dbo.T_Tasy_Exames_Vinculo v WHERE {LINK}))"
        where.extend(["ISNULL(p.CANCELADO,0)=0",linked if status=='reservados' else "NOT "+linked])
    ids=[r[0] for r in c.execute("SELECT DISTINCT TOP(26) p.NR_PRESCRICAO FROM dbo.T_Tasy_Prescricoes p WHERE "+
        " AND ".join(where)+" ORDER BY p.NR_PRESCRICAO DESC",*args)]
    result={n:dict(prescricao=str(n),itens=[]) for n in ids[:PAGE]}
    if result:
        slots=','.join('?' for _ in result)
        rows=c.execute(f"""SELECT p.NR_PRESCRICAO,p.NR_SEQUENCIA,p.NM_PACIENTE,p.DT_NASCIMENTO,p.NR_ATENDIMENTO,
            p.DT_PRESCRICAO,p.NM_MEDICO,p.DS_PROCEDIMENTO,p.DS_MATERIAL_EXAME,p.NM_EXAME,p.CANCELADO,
            p.DT_RECEBIMENTO,p.ID_EXAME,v.ID_EXAME AS vinculo,v.STATUS_ENVIO
            FROM dbo.T_Tasy_Prescricoes p LEFT JOIN dbo.T_Tasy_Exames_Vinculo v ON {LINK}
            WHERE p.NR_PRESCRICAO IN ({slots}) ORDER BY p.NR_PRESCRICAO DESC,p.NR_SEQUENCIA,v.ID_EXAME""",*result)
        prev=None
        for r in rows:
            group=result[r.NR_PRESCRICAO]
            key=(r.NR_PRESCRICAO,r.NR_SEQUENCIA)
            if key!=prev:
                if not group['itens']:
                    group.update(paciente=r.NM_PACIENTE,nascimento=r.DT_NASCIMENTO,atendimento=str(r.NR_ATENDIMENTO or ''),data=r.DT_PRESCRICAO)
                item=dict(sequencia=r.NR_SEQUENCIA,procedimento=r.DS_PROCEDIMENTO or r.NM_EXAME,material=r.DS_MATERIAL_EXAME,
                          medico=r.NM_MEDICO,cancelado=bool(r.CANCELADO),importadoEm=r.DT_RECEBIMENTO,exames={})
                group['itens'].append(item)
                if (r.ID_EXAME or '').strip():
                    item['exames'][r.ID_EXAME.strip()]=None
                prev=key
            if (r.vinculo or '').strip():
                item['exames'][r.vinculo.strip()]=r.STATUS_ENVIO
    for group in result.values():
        for item in group['itens']:
            item['exames']=[dict(numero=n,status=status) for n,status in item['exames'].items()]
    return dict(items=list(result.values()),proxima=len(ids)>PAGE)
