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

from .db import mode, access, conflict, origin_ok, queue_table, transaction


# Os mesmos aliases são usados na fila e na revalidação imediatamente antes da baixa local.
READY = """(COALESCE(e.Laudo_Liberado,a.Laudo_Liberado,0)=1
    AND COALESCE(e.Data_Saida,a.Data_Saida) IS NOT NULL
    AND COALESCE(e.oculta_paciente,a.oculta_paciente,0)=0
    AND (COALESCE(e.auditoria,a.auditoria,0)=0 OR COALESCE(e.auditoria_baixa,a.auditoria_baixa,0)=1)
    AND (e.Id_Exame IS NULL OR a.Id_Exame IS NULL)
    AND COALESCE(e.No_Paciente,a.No_Paciente)>0
    AND COALESCE(e.No_Paciente,a.No_Paciente)=COALESCE(v.NoPaciente,CASE WHEN ident.total=1 THEN ident.NoPaciente END))"""


EXAM_AND_PATIENT_JOINS = """
LEFT JOIN dbo.T_Exames e ON e.Id_Exame=p.iap_id_exame
LEFT JOIN dbo.T_Arq_Exames a ON a.Id_Exame=p.iap_id_exame
LEFT JOIN dbo.Web_Salutem_PacienteVinculo v ON v.IntegracaoId=p.id_origem_int AND v.IdItemPedido=p.id_item_pedido
OUTER APPLY (SELECT COUNT_BIG(*) AS total,MAX(No_Paciente) AS NoPaciente FROM dbo.T_Pacientes
    WHERE v.NoPaciente IS NULL AND No_Paciente<>0 AND Nome_Paciente COLLATE Latin1_General_CI_AI =
    p.nm_paciente COLLATE Latin1_General_CI_AI AND Data_Nascimento>=p.dt_nascimento
    AND Data_Nascimento<DATEADD(day,1,p.dt_nascimento)) ident
"""

VISIBLE_ON_INTERNET = """EXISTS (SELECT 1 FROM dbo.exames_geral_internet web
    WHERE web.id_exame=p.iap_id_exame AND web.laudo_liberado=1 AND web.data_saida IS NOT NULL
    AND ISNULL(web.oculta_paciente,0)=0 AND (ISNULL(web.auditoria,0)=0 OR web.auditoria_baixa=1))"""

UNIQUE_EXAM = """(SELECT COUNT_BIG(*) FROM dbo.t_pedidos_ame2 other_order
    WHERE other_order.iap_id_exame=p.iap_id_exame)=1
    AND NOT EXISTS(SELECT 1 FROM dbo.T_Unimed_Exames_Vinculo WHERE IdExame=p.iap_id_exame)
    AND NOT EXISTS(SELECT 1 FROM dbo.T_Tasy_Exames_Vinculo WHERE Id_Exame=p.iap_id_exame)"""

NO_PRIOR_DELIVERY = """NOT EXISTS (SELECT 1 FROM dbo.IntegradorEnvioSalutem log
    WHERE log.origem=p.id_origem_int AND log.item=p.id_item_pedido AND log.exame=p.iap_id_exame
    AND log.estado IN ('A_CONFIRMAR','ENVIADO'))"""


READY_TO_SEND = " AND ".join(("p.iap_status IS NULL", "p.prontuario>0", "ISNULL(p.iap_entregue,0)=0",
    "p.iap_data_entrega IS NULL", READY, VISIBLE_ON_INTERNET, UNIQUE_EXAM, NO_PRIOR_DELIVERY))


def patient_joins(mv):
    if not mv:
        return EXAM_AND_PATIENT_JOINS
    return EXAM_AND_PATIENT_JOINS.replace(
        "LEFT JOIN dbo.Web_Salutem_PacienteVinculo v ON v.IntegracaoId=p.id_origem_int AND v.IdItemPedido=p.id_item_pedido",
        "CROSS APPLY (SELECT p.vinculo AS NoPaciente) v")


UNIQUE_UNIMED = """(SELECT COUNT_BIG(*) FROM dbo.T_Unimed_Exames_Vinculo WHERE IdExame=p.iap_id_exame)=1
    AND NOT EXISTS(SELECT 1 FROM dbo.t_pedidos_ame2 WHERE iap_id_exame=p.iap_id_exame)
    AND NOT EXISTS(SELECT 1 FROM dbo.T_Tasy_Exames_Vinculo WHERE Id_Exame=p.iap_id_exame)"""


UNIQUE_TASY = """(SELECT COUNT_BIG(*) FROM dbo.IntegradorFilaTasy other_order
    WHERE other_order.id_origem_int=p.id_origem_int AND other_order.iap_id_exame=p.iap_id_exame)=1
    AND NOT EXISTS(SELECT 1 FROM dbo.t_pedidos_ame2 WHERE iap_id_exame=p.iap_id_exame)
    AND NOT EXISTS(SELECT 1 FROM dbo.T_Unimed_Exames_Vinculo WHERE IdExame=p.iap_id_exame)"""


def exclusive(mv):
    manual_free=" AND NOT EXISTS(SELECT 1 FROM dbo.IntegradorMaterialManual WHERE exame=p.iap_id_exame)"
    free=manual_free+" AND NOT EXISTS(SELECT 1 FROM dbo.IntegradorSabinItem WHERE exame_iap=p.iap_id_exame)"
    if mv=="sabin":
        return """NOT EXISTS(SELECT 1 FROM dbo.t_pedidos_ame2 WHERE iap_id_exame=p.iap_id_exame)
            AND NOT EXISTS(SELECT 1 FROM dbo.T_Unimed_Exames_Vinculo WHERE IdExame=p.iap_id_exame)
            AND NOT EXISTS(SELECT 1 FROM dbo.T_Tasy_Exames_Vinculo WHERE Id_Exame=p.iap_id_exame)
            AND NOT EXISTS(SELECT 1 FROM dbo.IntegradorSabinVinculoDiretoTasy WHERE exame=p.iap_id_exame)"""+manual_free
    return (UNIQUE_TASY if mv=="tasy" else UNIQUE_UNIMED if mv else UNIQUE_EXAM)+free


def prior_delivery(mv):
    return NO_PRIOR_DELIVERY.replace("AND log.estado", "AND log.simulado=0 AND log.estado") if mv is True else NO_PRIOR_DELIVERY


def ready_to_send(mv):
    return READY_TO_SEND.replace(NO_PRIOR_DELIVERY, prior_delivery(mv)).replace(UNIQUE_EXAM, exclusive(mv)).replace("p.prontuario>0","p.iap_conferido=1 AND p.vinculo>0") if mv else READY_TO_SEND.replace(UNIQUE_EXAM,exclusive(False))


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


def generate(user, password, exam, chart, system="Salutem"):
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
                           rodape=f"Integração {system} | {user} | {when} | Prontuário {chart}")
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


@contextmanager
def sending(origem,item):
    # Serializa tentativas do mesmo pedido durante a geração do PDF no Delphi.
    with transaction() as c:
        n = c.execute("""DECLARE @n int; EXEC @n=sys.sp_getapplock @Resource=?,
            @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=0; SELECT @n""",
            f"INTEGRADOR_ENVIO_{origem}_{item}").fetchone()[0]
        if n < 0:
            conflict("Já há uma operação de envio em andamento para este pedido.")
        yield


def eligible(c, body, user, permission="operar"):
    access(c,user,permission)
    situation = origin_ok(c,body.origem,unimed=True,tasy=True,sabin=True)
    mv = mode(situation)
    table = queue_table(situation)
    row = c.execute("""SELECT p.prontuario,p.iap_entregue,p.iap_data_entrega,p.iap_status,
        CASE WHEN """+READY+""" THEN 1 ELSE 0 END AS pronto,
        COALESCE(e.No_Paciente,a.No_Paciente) AS paciente,
        CASE WHEN """+VISIBLE_ON_INTERNET+""" THEN 1 ELSE 0 END AS visivel,
        CASE WHEN """+exclusive(mv)+""" THEN 1 ELSE 0 END AS exclusivo,
        CASE WHEN """+prior_delivery(mv)+""" THEN 1 ELSE 0 END AS sem_entrega
        FROM """+table+""" p WITH (UPDLOCK,HOLDLOCK)
        """+patient_joins(mv)+"""
        WHERE p.id_origem_int=? AND p.id_item_pedido=? AND p.iap_id_exame=?""" + (" AND p.iap_conferido=1 AND p.vinculo>0" if mv else ""),
        body.origem,body.item,body.exame).fetchone()
    if not row or row[1] or row[2] or row[3] is not None:
        conflict("O pedido mudou, já está em envio ou foi entregue. Atualize a lista.")
    if not row.pronto or (not mv and (not row.prontuario or row.prontuario<=0)):
        conflict("Confira paciente, prontuário, liberação, saída, visibilidade e auditoria do exame.")
    if not row.visivel:
        conflict("O exame não está liberado para entrega na consulta de laudos.")
    if not row.exclusivo:
        conflict("O exame está associado a mais de um pedido.")
    if not row.sem_entrega:
        conflict("Confira o histórico antes de tentar outro envio.")
    return row.prontuario or 0,row.paciente


def simulation_attempt(c,body,user,chart,state,detail,pdf=None,run=None):
    return c.execute("""INSERT dbo.IntegradorEnvioSalutem
        (origem,item,exame,usuario,prontuario,destino,simulado,estado,detalhe,pdf,execucao)
        OUTPUT inserted.id VALUES(?,?,?,?,?,N'SIMULAÇÃO LOCAL',1,?,?,?,?)""",
        body.origem,body.item,body.exame,user,chart,state,detail,pdf,run).fetchone()[0]


def mark_delivered(c, body, user, payload, simulated):
    c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_status='OK',iap_entregue=1,iap_data_entrega=GETDATE(),
        iap_resp_entrega=?,iap_obs_entrega=? WHERE id_origem_int=? AND id_item_pedido=? AND iap_id_exame=?
        AND prontuario=? AND iap_status='ENVIO WEB' AND ISNULL(iap_entregue,0)=0 AND iap_data_entrega IS NULL;
        SELECT @@ROWCOUNT""",user,json.dumps(payload),body.origem,body.item,body.exame,int(payload["pacienteId"]))
    if c.fetchone()[0]!=1:
        conflict("O pedido mudou. Confira a entrega antes de atualizar o caderno.")
    record_delivery(c,body,user,"Entrega simulada via Salutem" if simulated else "Entrega via integração Salutem")


def record_delivery(c,body,user,note):
    for table in ("T_Exames","T_Arq_Exames"):
        row = c.execute(f"""SELECT entregue_em,ultima_alteracao_caderno,data_entrega FROM dbo.{table}
            WITH (UPDLOCK,HOLDLOCK) WHERE Id_Exame=?""",body.exame).fetchone()
        if row is not None:
            before = " / ".join(str(v) for v in row if v is not None)
            c.execute(f"""UPDATE dbo.{table} SET entregue_em='INTEGRACAO',ultima_alteracao_caderno=?,
                data_entrega=GETDATE() WHERE Id_Exame=?""",user,body.exame)
            c.execute("""INSERT dbo.T_log_caderno(id_alteracao,id_exame,usuario,data,anterior,alteracao)
                SELECT ISNULL(MAX(id_alteracao),0)+1,?,?,GETDATE(),?,?
                FROM dbo.T_log_caderno WITH (TABLOCKX,HOLDLOCK)""",body.exame,user,before,
                note)
            return
    conflict("Exame não localizado para registrar a entrega no caderno.")


def finish(c, body, attempt_id, state, code, message, user, payload, *, simulated=False):
    if state=="ENVIADO":
        mark_delivered(c,body,user,payload,simulated)
    elif state=="FALHA":
        c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_status=NULL WHERE id_origem_int=?
            AND id_item_pedido=? AND iap_id_exame=? AND iap_status='ENVIO WEB'""",
            body.origem,body.item,body.exame)
    c.execute("""UPDATE dbo.IntegradorEnvioSalutem SET estado=?,http_status=COALESCE(?,http_status),detalhe=?
        WHERE id=? AND estado='A_CONFIRMAR'""",state,code,message,attempt_id)


def complete_scheduled_item(c,run,body,state,message):
    c.execute("""UPDATE dbo.IntegradorAgendaItem SET estado=?,detalhe=?
        WHERE execucao=? AND item=? AND exame=? AND estado IS NULL""",state,message,run,body.item,body.exame)


def simulate(body,user,*,run=None):
    permission = "agendar" if run is not None else "operar"
    with sending(body.origem,body.item):
        with transaction() as c:
            situation=origin_ok(c,body.origem,unimed=True,tasy=True,sabin=True)
            if situation=="unimed":
                conflict("Use o envio real para a Unimed Piracicaba.")
            chart,patient = eligible(c,body,user,permission)
            pw = c.execute("SELECT Senha_Usuario FROM dbo.T_Usuarios WHERE Id_Usuario=? AND ativo=1",user).fetchone()
        try:
            if not pw or not pw[0]:
                raise HTTPException(409,"O login do operador não está disponível para gerar o PDF.")
            pdf = generate(user,pw[0],body.exame,chart,"Albert Sabin" if situation=="sabin" else "Tasy Sepaco" if situation=="tasy" else "Unimed Piracicaba") if situation!="salutem" else generate(user,pw[0],body.exame,chart)
        except HTTPException as error:
            with transaction() as c:
                simulation_attempt(c,body,user,chart,"FALHA",error.detail,run=run)
                if run is not None:
                    complete_scheduled_item(c,run,body,"FALHA",error.detail)
            raise

        if body.cenario=="positivo":
            state,code,message = "ENVIADO",200,"Aceite simulado (HTTP 200). Entrega registrada na homologação."
        else:
            state,code,message = "FALHA",422,"Recusa simulada (HTTP 422). Pedido disponível para nova tentativa."
        with transaction() as c:
            if eligible(c,body,user,permission)!=(chart,patient):
                conflict("O paciente ou prontuário mudou durante a geração. Atualize o pedido.")
            attempt_id = simulation_attempt(c,body,user,chart,"A_CONFIRMAR",message,pdf,run)
            if situation in ("sabin","tasy"):
                c.execute("UPDATE dbo.IntegradorEnvioSalutem SET estado=?,http_status=?,detalhe=? WHERE id=?",state,code,message,attempt_id)
                if state=="ENVIADO":
                    record_delivery(c,body,user,"Entrega simulada via Albert Sabin" if situation=="sabin" else "Entrega simulada via Tasy Sepaco")
            else:
                c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_status='ENVIO WEB'
                    WHERE id_origem_int=? AND id_item_pedido=?""",body.origem,body.item)
                finish(c,body,attempt_id,state,code,message,user,envelope(body.item,chart,pdf),simulated=True)
            if run is not None:
                complete_scheduled_item(c,run,body,state,message)
        return dict(simulado=True,estado=state,http_status=code,mensagem=message)


def simulate_tasy_group(body,user,*,run=None):
    from io import BytesIO
    from types import SimpleNamespace
    from pypdf import PdfWriter
    permission="agendar" if run is not None else "operar"

    def members(c):
        access(c,user,permission)
        if origin_ok(c,body.origem,tasy=True)!="tasy":
            conflict("O formato concatenado é utilizado pelo Tasy.")
        base=c.execute("""SELECT sequencia_id FROM dbo.IntegradorFilaTasy WHERE id_origem_int=? AND id_item_pedido=?
            AND iap_id_exame=?""",body.origem,body.item,body.exame).fetchone()
        if not base:
            conflict("O vínculo do exame mudou.")
        rows=c.execute("""SELECT id_item_pedido,iap_id_exame FROM dbo.IntegradorFilaTasy WITH(HOLDLOCK)
            WHERE id_origem_int=? AND sequencia_id=? ORDER BY iap_id_exame""",body.origem,base[0]).fetchall()
        group=[]
        for item,exam in rows:
            if not exam:
                conflict("A sequência possui material sem exame vinculado.")
            if run is not None and not c.execute("SELECT 1 FROM dbo.IntegradorAgendaItem WHERE execucao=? AND item=? AND exame=? AND estado IS NULL",run,item,exam).fetchone():
                conflict("A composição da sequência mudou desde o início da execução.")
            member=SimpleNamespace(origem=body.origem,item=item,exame=exam.strip())
            chart,patient=eligible(c,member,user,permission)
            group.append((member,chart,patient))
        return base[0],group

    with transaction() as c:
        seq,_=members(c)
    with sending(body.origem,-seq):
        with transaction() as c:
            _,group=members(c)
            pw=c.execute("SELECT Senha_Usuario FROM dbo.T_Usuarios WHERE Id_Usuario=? AND ativo=1",user).fetchval()
        try:
            if not pw:
                conflict("O login do operador não está disponível para gerar o PDF.")
            writer=PdfWriter()
            for member,chart,_ in group:
                writer.append(BytesIO(generate(user,pw,member.exame,chart,"Tasy Sepaco")))
            out=BytesIO()
            writer.write(out)
            pdf=out.getvalue()
        except Exception as exc:
            error=exc if isinstance(exc,HTTPException) else HTTPException(502,"Não foi possível concatenar os PDFs do Delphi.")
            with transaction() as c:
                for member,chart,_ in group:
                    simulation_attempt(c,member,user,chart,"FALHA",error.detail,run=run)
                    if run is not None:
                        complete_scheduled_item(c,run,member,"FALHA",error.detail)
            raise error
        accepted=body.cenario=="positivo"
        state,code=("ENVIADO",200) if accepted else ("FALHA",422)
        msg=f"{'Aceite' if accepted else 'Recusa'} simulado (HTTP {code}). PDF concatenado com {len(group)} exame(s)."
        with transaction() as c:
            if members(c)!=(seq,group):
                conflict("Os exames da sequência mudaram durante a geração.")
            for member,chart,_ in group:
                attempt=simulation_attempt(c,member,user,chart,state,msg,pdf,run)
                c.execute("UPDATE dbo.IntegradorEnvioSalutem SET http_status=? WHERE id=?",code,attempt)
                if accepted:
                    record_delivery(c,member,user,"Entrega simulada de laudo concatenado via Tasy Sepaco")
                if run is not None:
                    complete_scheduled_item(c,run,member,state,msg)
        return dict(simulado=True,estado=state,http_status=code,mensagem=msg)


def reconcile(body,user):
    with sending(body.origem,body.item), transaction() as c:
        access(c,user,"cancelar")
        situation = origin_ok(c,body.origem,unimed=True)
        row = c.execute("""SELECT prontuario,pdf,http_status FROM dbo.IntegradorEnvioSalutem WITH (UPDLOCK,HOLDLOCK)
            WHERE id=? AND origem=? AND item=? AND exame=? AND estado='A_CONFIRMAR'""",
            body.tentativa,body.origem,body.item,body.exame).fetchone()
        if not row:
            conflict("Esta tentativa já foi resolvida ou não pertence ao pedido.")
        if situation!="unimed" and row[2]==200 and not body.recebido:
            conflict("O Salutem já confirmou HTTP 200. Conclua a baixa local.")
        state = "ENVIADO" if body.recebido else "FALHA"
        message = "Recebimento confirmado na origem." if body.recebido else "Origem confirmou que não recebeu."
        if situation == "unimed":
            if body.recebido:
                record_delivery(c,body,user,"Recebimento conferido na Unimed Piracicaba")
            c.execute("UPDATE dbo.IntegradorEnvioSalutem SET estado=?,detalhe=? WHERE id=?",state,message,body.tentativa)
        else:
            finish(c,body,body.tentativa,state,None,message,user,envelope(body.item,row[0],row[1]) if body.recebido else None)
        c.execute("""UPDATE dbo.IntegradorEnvioSalutem SET revisado_por=?,revisao=?,revisado_em=SYSUTCDATETIME()
                     WHERE id=?""",user,body.motivo,body.tentativa)
    return dict(estado=state,mensagem=message)


def stored_pdf(c,origin,item,exam,mv=False):
    row = c.execute("""SELECT TOP (1) pdf FROM dbo.IntegradorEnvioSalutem WHERE origem=?
        AND item=? AND exame=? AND estado='ENVIADO' ORDER BY id DESC""",origin,item,exam).fetchone()
    if row:
        return bytes(row[0])
    if mv=="tasy" and c.execute("SELECT OBJECT_ID('dbo.T_Tasy_Envios_Historico','U')").fetchval():
        old=c.execute("""SELECT TOP(1) h.PDF_BASE64 FROM dbo.IntegradorFilaTasy f JOIN dbo.T_Tasy_Envios_Historico h
            ON h.ID_VINCULO*2+1=f.id_item_pedido AND h.NR_PRESCRICAO=f.pedido AND h.NR_SEQUENCIA=f.codigo
            WHERE f.id_origem_int=? AND f.id_item_pedido=? AND f.iap_id_exame=? AND h.STATUS='ENVIADO' ORDER BY h.ID DESC""",
            origin,item,exam).fetchone()
        if old:
            try:
                return pdf_bytes(old[0])
            except (ValueError,TypeError,binascii.Error):
                raise HTTPException(409,"O PDF arquivado pelo Delphi é inválido.")
    if mv:
        raise HTTPException(404,"A entrega legada não possui PDF arquivado neste integrador.")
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


UNIMED_URL = "https://cschl.unimedpiracicaba.com.br/wshosp/rest/services/receive-iap-pdf"


def unimed_destination(configured_url):
    url = (configured_url or "").strip() or UNIMED_URL
    if url not in (UNIMED_URL, UNIMED_URL + "/"):
        conflict("ENDPOINT_DEVOLUCAO da Unimed Piracicaba difere do endereço autorizado. "
                 "Use " + UNIMED_URL + " ou deixe o campo vazio.")
    authorization = os.getenv("UNIMED_AUTHORIZATION", "").strip()
    if not authorization:
        conflict("UNIMED_AUTHORIZATION ausente no serviço de envio. Configure a variável no arquivo "
                 "de ambiente usado pelo Docker Compose e recrie os serviços.")
    if not authorization.isascii() or not authorization.isprintable():
        conflict("UNIMED_AUTHORIZATION contém caracteres inválidos. Confira o valor integral do cabeçalho Authorization.")
    return UNIMED_URL, authorization


def post_unimed(url, authorization, parent, code, pdf):
    payload = {"codigoPai": str(parent), "codigo": str(code), "pdfBase64": base64.b64encode(pdf).decode("ascii")}
    headers = {"Authorization": authorization, "X-UNIMED-VERSION": "1.0.0.0.0"}
    try:
        with httpx.Client(trust_env=False, timeout=httpx.Timeout(60, connect=8)) as client:
            response = client.post(url, headers=headers, json=payload)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return "FALHA", None, "Conexão com a Unimed não estabelecida."
    except httpx.RequestError:
        return "A_CONFIRMAR", None, "Resposta indisponível. Confira o recebimento na Unimed."
    status = response.status_code
    if status in (400, 401, 403, 404, 413, 415, 422, 429):
        return "FALHA", status, f"Envio recusado pela Unimed (HTTP {status})."
    if status == 200:
        try:
            result = response.json()
        except ValueError:
            result = None
        if (isinstance(result, dict) and result.get("status") == 200 and
                result.get("active") == "File received successfully." and result.get("path") == "/receive-iap-pdf"):
            return "ENVIADO", status, "Recebimento do PDF confirmado pela Unimed (HTTP 200)."
    return "A_CONFIRMAR", status, f"Resposta inconclusiva da Unimed (HTTP {status}). Confira o recebimento."


def send_unimed(body, user, *, run=None):
    permission = "agendar" if run is not None else "operar"
    with sending(body.origem, body.item):
        with transaction() as c:
            if origin_ok(c, body.origem, unimed=True) != "unimed":
                conflict("Envio real disponível somente para a Unimed Piracicaba.")
            chart, patient = eligible(c, body, user, permission)
            password = c.execute("SELECT Senha_Usuario FROM dbo.T_Usuarios WHERE Id_Usuario=? AND ativo=1", user).fetchval()
            url = c.execute("SELECT ENDPOINT_DEVOLUCAO FROM dbo.t_config_integracoes WHERE id_origem_int=?", body.origem).fetchval()
            url, authorization = unimed_destination(url)
            if not password:
                conflict("O login do operador não está disponível para gerar o PDF.")
        pdf = generate(user, password, body.exame, chart, "Unimed Piracicaba")
        with transaction() as c:
            if eligible(c, body, user, permission) != (chart, patient):
                conflict("O paciente ou prontuário mudou. Atualize o pedido.")
            key = c.execute("""SELECT codigo_pai,codigo FROM dbo.IntegradorFilaUnimed
                WHERE id_origem_int=? AND id_item_pedido=? AND iap_id_exame=?""", body.origem, body.item, body.exame).fetchone()
            if not key or None in tuple(key):
                conflict("Confira os códigos do item da Unimed.")
            attempt = c.execute("""INSERT dbo.IntegradorEnvioSalutem
                (origem,item,exame,usuario,prontuario,destino,simulado,estado,detalhe,pdf,execucao,codigo_pai,codigo)
                OUTPUT inserted.id VALUES(?,?,?,?,?,?,0,'A_CONFIRMAR',N'Envio iniciado. Confira o recebimento.',?,?,?,?)""",
                body.origem, body.item, body.exame, user, chart, url, pdf, run, *key).fetchval()
        state, status, message = post_unimed(url, authorization, *key, pdf)
        with transaction() as c:
            if state == "ENVIADO":
                record_delivery(c, body, user, "Entrega via Unimed Piracicaba")
            c.execute("UPDATE dbo.IntegradorEnvioSalutem SET estado=?,http_status=?,detalhe=? WHERE id=?",
                      state, status, message, attempt)
            if run is not None:
                complete_scheduled_item(c, run, body, "IGNORADO" if state == "A_CONFIRMAR" else state, message)
        return dict(simulado=False, estado=state, http_status=status, mensagem=message)
