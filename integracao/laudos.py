import base64
import binascii
import ipaddress
import json
import os
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException

from .db import access, conflict, origin_ok, transaction


# Os mesmos aliases são usados na fila e na revalidação imediatamente antes do POST.
READY = """(COALESCE(e.Laudo_Liberado,a.Laudo_Liberado,0)=1
    AND COALESCE(e.Data_Saida,a.Data_Saida) IS NOT NULL
    AND COALESCE(e.oculta_paciente,a.oculta_paciente,0)=0
    AND (COALESCE(e.auditoria,a.auditoria,0)=0 OR COALESCE(e.auditoria_baixa,a.auditoria_baixa,0)=1)
    AND (e.Id_Exame IS NULL OR a.Id_Exame IS NULL)
    AND COALESCE(e.No_Paciente,a.No_Paciente)>0
    AND COALESCE(e.No_Paciente,a.No_Paciente)=COALESCE(v.NoPaciente,CASE WHEN ident.total=1 THEN ident.NoPaciente END))"""


def url_checked(value, label):
    url = (value or "").strip()
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if not host or parsed.username is not None or parsed.password is not None or parsed.fragment:
            raise ValueError()
        if parsed.scheme != "https":
            if parsed.scheme != "http" or not (host == "localhost" or ipaddress.ip_address(host).is_private):
                raise ValueError()
        _ = parsed.port
    except ValueError:
        raise HTTPException(409, "Confira o endereço de "+label+" na homologação.")
    return url


def pdf_bytes(encoded):
    if not isinstance(encoded,str):
        raise ValueError("PDF ausente")
    pdf = base64.b64decode("".join(encoded.split()), validate=True)
    if not pdf.startswith(b"%PDF-"):
        raise ValueError("PDF inválido")
    return pdf


def generate(user, password, exam, chart):
    base = url_checked(os.getenv("MedicalPdf__BaseUrl"),"MedicalPdf__BaseUrl").rstrip("/")
    try:
        with httpx.Client(trust_env=False, timeout=httpx.Timeout(60,connect=8)) as client:
            login = client.post(base+"/api/v1/auth/login",json={"login":user,"senha":password})
            login.raise_for_status()
            token = {k.lower():v for k,v in login.json().items()}["token"]
            if not isinstance(token,str) or not token.strip() or not token.isascii() or not token.isprintable():
                raise ValueError()
            when = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")
            payload = dict(id_exame=exam,timbrado="1",dados_faturamento=" ",
                           rodape=f"Integração Salutem | {user} | {when} | Prontuário {chart}")
            response = client.post(base+"/api/v1/laudos/gerar-pdf",headers={"X-IAP-Token":token},json=payload)
            response.raise_for_status()
            data = {k.lower():v for k,v in response.json().items()}
            if data["id_exame"].strip().upper()!=exam or data["mime_type"]!="application/pdf":
                raise ValueError()
            return pdf_bytes(data["pdf_base64"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, binascii.Error):
        raise HTTPException(502,"O backend Delphi não devolveu um PDF válido para este exame.")


def envelope(item, chart, pdf):
    return dict(itemPedidoExameId=str(item),pacienteId=str(chart),crm="",
                arquivo=base64.b64encode(pdf).decode("ascii"))


def deliver(url, login, password, payload):
    try:
        with httpx.Client(trust_env=False,timeout=httpx.Timeout(35,connect=8)) as client:
            response = client.post(url,json=payload,auth=(login,password))
    except (httpx.ConnectError,httpx.ConnectTimeout,httpx.PoolTimeout):
        return "FALHA", None, "Não foi possível abrir a conexão com o Salutem."
    except httpx.RequestError:
        return "A_CONFIRMAR", None, "Conexão interrompida. Verifique o recebimento no Salutem."
    code = response.status_code
    if code==200:
        return "ENVIADO", code, "Recebido pelo Salutem (HTTP 200)."
    if code in (400,401,403,404,405,413,415,422,429):
        return "FALHA", code, f"O Salutem recusou o envio (HTTP {code})."
    return "A_CONFIRMAR", code, f"Recebimento a confirmar no Salutem (HTTP {code})."


@contextmanager
def sending(origem,item):
    # Uma trava por pedido cobre também o POST, sem manter travas em tabelas clínicas durante a rede.
    with transaction() as c:
        n = c.execute("""DECLARE @n int; EXEC @n=sys.sp_getapplock @Resource=?,
            @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=0; SELECT @n""",
            f"INTEGRADOR_ENVIO_{origem}_{item}").fetchone()[0]
        if n < 0:
            conflict("Já há uma operação de envio em andamento para este pedido.")
        yield


def eligible(c, body, user):
    access(c,user,"operar")
    origin_ok(c,body.origem)
    row = c.execute("""SELECT p.prontuario,p.iap_entregue,p.iap_data_entrega,p.iap_status,
        cfg.ENDPOINT_DEVOLUCAO,cfg.ENDPOINT_LOGIN,cfg.ENDPOINT_SENHA,
        CASE WHEN """+READY+""" THEN 1 ELSE 0 END AS pronto,
        COALESCE(e.No_Paciente,a.No_Paciente) AS paciente
        FROM dbo.t_pedidos_ame2 p WITH (UPDLOCK,HOLDLOCK)
        JOIN dbo.t_config_integracoes cfg ON cfg.id_origem_int=p.id_origem_int
        LEFT JOIN dbo.T_Exames e ON e.Id_Exame=p.iap_id_exame
        LEFT JOIN dbo.T_Arq_Exames a ON a.Id_Exame=p.iap_id_exame
        LEFT JOIN dbo.Web_Salutem_PacienteVinculo v ON v.IntegracaoId=p.id_origem_int AND v.IdItemPedido=p.id_item_pedido
        OUTER APPLY (SELECT COUNT_BIG(*) AS total,MAX(No_Paciente) AS NoPaciente FROM dbo.T_Pacientes
            WHERE v.NoPaciente IS NULL AND No_Paciente<>0 AND Nome_Paciente COLLATE Latin1_General_CI_AI =
            p.nm_paciente COLLATE Latin1_General_CI_AI AND Data_Nascimento>=p.dt_nascimento
            AND Data_Nascimento<DATEADD(day,1,p.dt_nascimento)) ident
        WHERE p.id_origem_int=? AND p.id_item_pedido=? AND p.iap_id_exame=?""",
        body.origem,body.item,body.exame).fetchone()
    if not row or row[1] or row[2] or row[3] is not None:
        conflict("O pedido mudou, já está em envio ou foi entregue. Atualize a lista.")
    if not row.pronto or not row.prontuario:
        conflict("Confira paciente, prontuário, liberação, saída, visibilidade e auditoria do exame.")
    if not c.execute("""SELECT TOP (1) 1 FROM dbo.exames_geral_internet WHERE id_exame=?
            AND laudo_liberado=1 AND data_saida IS NOT NULL AND ISNULL(oculta_paciente,0)=0
            AND (ISNULL(auditoria,0)=0 OR auditoria_baixa=1)""",body.exame).fetchone():
        conflict("O exame não está liberado para entrega na consulta usada pelo Salutem.")
    if c.execute("""SELECT COUNT_BIG(*) FROM dbo.t_pedidos_ame2 WHERE iap_id_exame=?""",body.exame).fetchone()[0]!=1:
        conflict("O exame está associado a mais de um pedido.")
    if c.execute("""SELECT TOP (1) 1 FROM dbo.IntegradorEnvioSalutem
        WHERE origem=? AND item=? AND exame=? AND estado IN ('A_CONFIRMAR','ENVIADO')""",
        body.origem,body.item,body.exame).fetchone():
        conflict("Confira o histórico antes de tentar outro envio.")
    url = url_checked(row[4],"ENDPOINT_DEVOLUCAO")
    if not row[5] or not row[6]:
        conflict("Configure ENDPOINT_LOGIN e ENDPOINT_SENHA para esta origem.")
    return row.prontuario,url,row[5],row[6],row.paciente


def attempt(c,body,user,chart,url,state,detail,pdf=None):
    return c.execute("""INSERT dbo.IntegradorEnvioSalutem(origem,item,exame,usuario,prontuario,destino,estado,detalhe,pdf)
        OUTPUT inserted.id VALUES(?,?,?,?,?,?,?,?,?)""",body.origem,body.item,body.exame,user,chart,
        urlsplit(url).hostname,state,detail,pdf).fetchone()[0]


def mark_delivered(c, body, user, payload):
    c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_status='OK',iap_entregue=1,iap_data_entrega=GETDATE(),
        iap_resp_entrega=?,iap_obs_entrega=? WHERE id_origem_int=? AND id_item_pedido=? AND iap_id_exame=?
        AND prontuario=? AND iap_status='ENVIO WEB' AND ISNULL(iap_entregue,0)=0 AND iap_data_entrega IS NULL;
        SELECT @@ROWCOUNT""",user,json.dumps(payload),body.origem,body.item,body.exame,int(payload["pacienteId"]))
    if c.fetchone()[0]!=1:
        conflict("O pedido mudou. Confira a entrega antes de atualizar o caderno.")
    for table in ("T_Exames","T_Arq_Exames"):
        row = c.execute(f"""SELECT entregue_em,ultima_alteracao_caderno,data_entrega FROM dbo.{table}
            WITH (UPDLOCK,HOLDLOCK) WHERE Id_Exame=?""",body.exame).fetchone()
        if row is not None:
            before = " / ".join(str(v) for v in row if v is not None)
            c.execute(f"""UPDATE dbo.{table} SET entregue_em='INTEGRACAO',ultima_alteracao_caderno=?,
                data_entrega=GETDATE() WHERE Id_Exame=?""",user,body.exame)
            c.execute("""INSERT dbo.T_log_caderno(id_alteracao,id_exame,usuario,data,anterior,alteracao)
                SELECT ISNULL(MAX(id_alteracao),0)+1,?,?,GETDATE(),?,N'Entrega via integração Salutem'
                FROM dbo.T_log_caderno WITH (TABLOCKX,HOLDLOCK)""",body.exame,user,before)
            return
    conflict("Exame não localizado para registrar a entrega no caderno.")


def finish(c, body, attempt_id, state, code, message, user, payload):
    if state=="ENVIADO":
        mark_delivered(c,body,user,payload)
    elif state=="FALHA":
        c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_status=NULL WHERE id_origem_int=?
            AND id_item_pedido=? AND iap_id_exame=? AND iap_status='ENVIO WEB'""",
            body.origem,body.item,body.exame)
    c.execute("""UPDATE dbo.IntegradorEnvioSalutem SET estado=?,http_status=COALESCE(?,http_status),detalhe=?
        WHERE id=? AND estado='A_CONFIRMAR'""",state,code,message,attempt_id)


def send(body,user):
    with sending(body.origem,body.item):
        with transaction() as c:
            chart,url,login,secret,patient = eligible(c,body,user)
            if body.destino!=urlsplit(url).netloc:
                conflict("O destino do envio mudou. Abra novamente a confirmação.")
            pw = c.execute("SELECT Senha_Usuario FROM dbo.T_Usuarios WHERE Id_Usuario=? AND ativo=1",user).fetchone()
        try:
            if not pw or not pw[0]:
                raise HTTPException(409,"O login do operador não está disponível para gerar o PDF.")
            pdf = generate(user,pw[0],body.exame,chart)
        except HTTPException as error:
            with transaction() as c:
                attempt(c,body,user,chart,url,"FALHA",error.detail)
            raise
        with transaction() as c:
            if eligible(c,body,user)!=(chart,url,login,secret,patient):
                conflict("O paciente, prontuário ou destino mudou durante a geração. Atualize o pedido.")
            n = attempt(c,body,user,chart,url,"A_CONFIRMAR","Verifique o recebimento antes de repetir.",pdf)
            c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_status='ENVIO WEB'
                WHERE id_origem_int=? AND id_item_pedido=?""",body.origem,body.item)
        payload = envelope(body.item,chart,pdf)
        state,code,message = deliver(url,login,secret,payload)
        if state=="ENVIADO":
            # Guarde o aceite antes da baixa do caderno. Uma falha local nunca justifica outro POST.
            with transaction() as c:
                c.execute("""UPDATE dbo.IntegradorEnvioSalutem SET http_status=200,
                    detalhe=N'Salutem aceitou o PDF. Baixa local pendente.' WHERE id=?""",n)
        with transaction() as c:
            finish(c,body,n,state,code,message,user,payload)
        return dict(estado=state,mensagem=message)


def reconcile(body,user):
    with sending(body.origem,body.item), transaction() as c:
        access(c,user,"cancelar")
        origin_ok(c,body.origem)
        row = c.execute("""SELECT prontuario,pdf,http_status FROM dbo.IntegradorEnvioSalutem WITH (UPDLOCK,HOLDLOCK)
            WHERE id=? AND origem=? AND item=? AND exame=? AND estado='A_CONFIRMAR'""",
            body.tentativa,body.origem,body.item,body.exame).fetchone()
        if not row:
            conflict("Esta tentativa já foi resolvida ou não pertence ao pedido.")
        if row[2]==200 and not body.recebido:
            conflict("O Salutem já confirmou HTTP 200. Conclua a baixa local.")
        state = "ENVIADO" if body.recebido else "FALHA"
        message = "Recebimento confirmado na origem." if body.recebido else "Origem confirmou que não recebeu."
        finish(c,body,body.tentativa,state,None,message,user,envelope(body.item,row[0],row[1]) if body.recebido else None)
        c.execute("""UPDATE dbo.IntegradorEnvioSalutem SET revisado_por=?,revisao=?,revisado_em=SYSUTCDATETIME()
                     WHERE id=?""",user,body.motivo,body.tentativa)
    return dict(estado=state,mensagem=message)


def stored_pdf(c,origin,item,exam):
    row = c.execute("""SELECT TOP (1) pdf FROM dbo.IntegradorEnvioSalutem WHERE origem=?
        AND item=? AND exame=? AND estado='ENVIADO' ORDER BY id DESC""",origin,item,exam).fetchone()
    if row:
        return bytes(row[0])
    old = c.execute("""SELECT CONVERT(nvarchar(max),iap_obs_entrega),prontuario FROM dbo.t_pedidos_ame2
        WHERE id_origem_int=? AND id_item_pedido=? AND iap_id_exame=?
        AND (iap_entregue=1 OR iap_data_entrega IS NOT NULL)""",origin,item,exam).fetchone()
    if old:
        try:
            data=json.loads(old[0])
            if str(data["itemPedidoExameId"])==str(item) and str(data["pacienteId"])==str(old[1]):
                return pdf_bytes(data["arquivo"])
        except (KeyError,TypeError,ValueError,binascii.Error):
            pass
    raise HTTPException(404,"Este envio não possui uma cópia válida do PDF.")
