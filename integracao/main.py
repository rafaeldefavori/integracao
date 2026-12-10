import logging
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import sabin_operacao, sabin, labels, operations, pacientes, laudos, agenda, agenda_importacao, unimed, importador, tasy, tasy_operacao, paciente_importacao
from . import requisicao, req_docs, acesso, auditoria
from starlette.routing import Match
from starlette.concurrency import run_in_threadpool
from . import perfil_ame
from .db import ame_producao, one, mode, tabela_de_vinculo
from .db import ORIGENS, ORIGENS_CADASTRADAS, access, conflict, lock_source, origin_ok, queue_table, records, transaction

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(requisicao.router)
app.include_router(acesso.router)
assets = Path(__file__).with_name("static")
app.mount("/assets", StaticFiles(directory=assets), name="assets")
Positive = Annotated[int, Field(gt=0, le=2147483647)]
Item = Annotated[int, Field(gt=0, le=999999999999999999)]
Exam = Annotated[str, Field(pattern=r"^[A-Z][0-9]{7,8}$")]


def iap_get(path, cookie):
    try:
        url = os.environ["IAP_INTERNAL_URL"].rstrip("/") + path
        r = httpx.get(url, cookies={"__Host-iap-session": cookie}, timeout=7, follow_redirects=False)
        if r.status_code in (401, 403):
            raise HTTPException(r.status_code, "Acesso recusado pelo IAP Web.")
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "O IAP Web está indisponível.")


def actor(request: Request):
    if request.cookies.get(acesso.COOKIE) or ame_producao() or os.getenv('INTEGRACAO_ISOLADA')=='1':
        if request.method!='GET':requisicao.same_site(request)
        if not request.cookies.get(acesso.COOKIE):raise HTTPException(401,'Entre no portal de integrações.')
        with transaction() as c:u=acesso.session(c,request)
        if not u:raise HTTPException(401,'Sessão expirada.')
        return u[0]
    cookie = request.cookies.get("__Host-iap-session")
    if not cookie:
        raise HTTPException(401, "Entre com sua conta do IAP Web.")
    if request.method != "GET":
        if (request.headers.get("origin") != os.environ["PUBLIC_ORIGIN"]
                or request.headers.get("content-type", "").split(";")[0].strip() != "application/json"):
            raise HTTPException(403, "Origem da operação inválida.")
    identity = iap_get("/api/auth/me", cookie)
    if not identity.get("authenticated") or not identity.get("id"):
        raise HTTPException(401, "Sessão expirada. Entre pelo IAP Web.")
    if identity.get("mustChangePassword"):
        raise HTTPException(403, "Conclua a troca de senha no IAP Web.")
    request.state.usuario=identity["id"]
    return identity["id"]


User = Annotated[str, Depends(actor)]


@app.middleware("http")
async def response_headers(request, call_next):
    audit_id=None
    path=request.url.path
    if ame_producao() and not perfil_ame.permite(path):
        return JSONResponse({"detail": "Recurso indisponível no recebimento AME."}, 404)
    if path.startswith(('/api/','/requisicoes/api/')):
        # O modelo da rota impede gravar texto livre ou dados clínicos de URLs inválidas.
        for route in [*requisicao.router.routes,*acesso.router.routes,*request.app.routes]:
            match,scope=route.matches(request.scope)
            if match==Match.FULL and getattr(route,'path',None):
                ref=' '.join(f'{k}={v}' for k,v in scope.get('path_params',{}).items() if re.fullmatch(r'[A-Za-z0-9-]{1,48}',str(v)))
                keys=('origem','item','pedido','exame','unidade')
                refs=[f'{k}={request.query_params[k]}' for k in keys if k in request.query_params and re.fullmatch(r'(?:[0-9]{1,18}|[A-Z][0-9]{7,8})',request.query_params[k])]
                size=request.headers.get('content-length','')
                if request.method in ('POST','PUT','PATCH','DELETE') and route.path not in ('/api/acesso/login','/requisicoes/api/login','/requisicoes/api/meus-dados','/requisicoes/api/meus-dados/senha') and size.isdigit() and int(size)<=65536 and request.headers.get('content-type','').split(';')[0]=='application/json':
                    try:refs.extend(auditoria.referencias(await request.json()))
                    except (ValueError,UnicodeDecodeError):pass
                ref=' '.join(filter(None,[ref,*refs]))
                audit_id=await run_in_threadpool(auditoria.iniciar,'Clínica' if path.startswith('/requisicoes') else 'Laboratório',request.method,route.path,ref[:400])
                break
    status=500
    try:
        response = await call_next(request)
        status=response.status_code
    finally:
        if audit_id:await run_in_threadpool(auditoria.finalizar,audit_id,getattr(request.state,'usuario',None),status)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'"
    if "/anexos/" in request.url.path and request.method=="GET":
        response.headers["Content-Security-Policy"]="default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    return response


@app.exception_handler(Exception)
async def database_error(request, exc):
    # ODBC pode incluir nomes, conteúdo de campos e a instrução SQL nas mensagens.
    if type(exc).__module__ == "pyodbc":
        messages = {
            "51136": "O usuário não possui permissão para reservar exames.",
            "51138": "Outra reserva está em andamento. Atualize a lista.",
            "51140": "Um pedido já foi entregue ou está em envio.",
            "51141": "Todos os pedidos selecionados precisam estar conferidos.",
            "51142": "Confira o cadastro do paciente antes de reservar.",
            "51143": "A reserva Salutem atual não inclui imuno-histoquímica.",
            "51144": "O paciente do pedido diverge do exame já vinculado.",
            "1205": "Outra operação alterou a fila. Atualize e tente novamente.",
            "1222": "Aguarde a operação em andamento e atualize a lista.",
        }
        for code in re.findall(r"\((\d+)\)",str(exc)):
            if code in messages:
                return JSONResponse({"detail":messages[code]},409)
    logging.error("Falha na operação %s (%s)", request.url.path, type(exc).__name__)
    return JSONResponse({"detail": "Operação indisponível. Verifique a conexão e o esquema de homologação."}, 503)


@app.get("/")
def home():
    if ame_producao():
        html = (assets / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(html.replace("<body>", '<body data-perfil="ame-producao">'))
    return FileResponse(assets / "index.html")


@app.get("/api/contexto")
def context(user: User):
    with transaction() as c:
        rights = access(c, user)
        units = records(c.execute("SELECT no_unidade AS id,un_nome AS nome FROM dbo.t_unidades_iap ORDER BY un_nome"))
        origins = records(c.execute(ORIGENS + " ORDER BY nome, id"))
        types = records(c.execute("""SELECT No_Tipo_Exame AS id,Nome_Tipo_Exame AS nome FROM dbo.T_Tipos_Exame
            WHERE Prefixo_Codigo='B' AND (No_Tipo_Exame=3 OR Tipo_Geral=(
            SELECT Tipo_Geral FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=3)) ORDER BY Nome_Tipo_Exame"""))
        tipos_tasy=records(c.execute("SELECT No_Tipo_Exame AS id,Nome_Tipo_Exame AS nome FROM dbo.T_Tipos_Exame WHERE Prefixo_Codigo LIKE '[A-Z]' ORDER BY Nome_Tipo_Exame"))
    return dict(usuario=user, unidades=units, origens=origins, tipos=types, tiposTasy=tipos_tasy, permissoes=rights)



def sabin_access(origin, user, mode):
    with transaction() as c:
        access(c,user,mode)
        sabin.check(c,origin,write=mode!='ler')


@app.get('/api/sabin/{origem}/pedidos')
def sabin_orders(origem: Positive, user: User, pagina: int=Query(1,ge=1,le=1000000), busca: str=Query('',max_length=80)):
    with transaction() as c:
        access(c,user)
        sabin.check(c,origem)
        return sabin.list_items(c,origem,busca.strip(),pagina)


@app.post('/api/sabin/{origem}/importar')
def sabin_import(origem: Positive,user: User):
    sabin_access(origem,user,'operar')
    with sabin.simulator_client() as client:
        return sabin.import_pending(client,origem,user)


@app.post('/api/sabin/{origem}/lote-teste')
def sabin_batch(origem: Positive,user: User,pacientesIap: bool=False):
    with transaction() as c:
        access(c,user,'operar')
        sabin.check(c,origem,True)
        lock_source(c,origem)
        with sabin.simulator_client() as client:
            return sabin_operacao.batch(c,client,origem,pacientesIap)


@app.post('/api/sabin/{origem}/itens/{item}/laudo-teste/{cenario}')
def sabin_report(origem: Positive,item: Item,cenario: Literal['aceite','recusa'],user: User):
    sabin_access(origem,user,'operar')
    with sabin.simulator_client() as client:
        return sabin.send_sample(client,origem,item,user,cenario=='recusa')


@app.get('/api/sabin/{origem}/itens/{item}/historico')
def sabin_history(origem: Positive,item: Item,user: User):
    with transaction() as c:
        access(c,user)
        sabin.check(c,origem)
        return records(c.execute("""SELECT TOP(100) operacao,usuario,em_utc,sucesso,mensagem FROM dbo.IntegradorSabinHistorico
            WHERE origem=? AND item=? ORDER BY id DESC""",origem,item))


class PatientPolicy(BaseModel,extra="forbid"):
    conferir: bool
    cadastrar: bool


@app.get("/api/configuracoes")
def settings(user: User):
    with transaction() as c:
        access(c,user,"agendar")
        origins=records(c.execute("""SELECT o.id,o.nome,ISNULL(p.conferir,0) AS conferir,
            ISNULL(p.cadastrar,0) AS cadastrar FROM ("""+ORIGENS+""") o
            LEFT JOIN dbo.IntegradorPacienteConfig p ON p.origem=o.id
            WHERE o.situacao IN ('salutem','unimed','tasy','sabin') ORDER BY o.nome,o.id"""))
        return {"etiqueta":labels.style(c),"origens":origins}


@app.post("/api/configuracoes/etiqueta")
def save_label_style(body: labels.Style,user: User):
    with transaction() as c:
        access(c,user,"agendar")
        c.execute("""UPDATE dbo.IntegradorEtiquetaConfig SET simbolo=?,fonte=?,lado=?,usuario=?,
                  alterado_utc=SYSUTCDATETIME() WHERE id=1""",body.simbolo,body.fonte,body.lado,user)
    return body


@app.post("/api/configuracoes/pacientes/{origem}")
def save_patient_policy(origem: Positive,body: PatientPolicy,user: User):
    with transaction() as c:
        access(c,user,"agendar")
        origin_ok(c,origem,unimed=True,tasy=True,sabin=True)
        if c.execute("SELECT 1 FROM dbo.IntegradorPacienteConfig WITH(UPDLOCK,HOLDLOCK) WHERE origem=?",origem).fetchone():
            c.execute("""UPDATE dbo.IntegradorPacienteConfig SET conferir=?,cadastrar=?,usuario=?,
                alterado_utc=SYSUTCDATETIME() WHERE origem=?""",body.conferir,body.cadastrar,user,origem)
        else:
            c.execute("""INSERT dbo.IntegradorPacienteConfig(conferir,cadastrar,usuario,alterado_utc,origem)
                VALUES(?,?,?,SYSUTCDATETIME(),?)""",body.conferir,body.cadastrar,user,origem)
    return body


class ImportSelection(BaseModel,extra="forbid"):
    itens: list[Item] = Field(min_length=1,max_length=100)


@app.post("/api/salutem/{origem}/importar")
def salutem_import(origem: Positive,body: ImportSelection,user: User):
    if len(set(body.itens))!=len(body.itens):
        raise HTTPException(422,"Selecione pedidos distintos.")
    with transaction() as c:
        access(c,user,"operar")
        origin_ok(c,origem)
        return importador.manual_import(c,origem,body.itens,user)


@app.get('/api/salutem/{origem}/pedidos/{item}')
def salutem_order_detail(origem: Positive,item: Item,user: User):
    with transaction() as c:
        access(c,user)
        origin_ok(c,origem,consulta=True)
        # Algumas versões do Salutem possuem somente parte das colunas importadas.
        rows=records(c.execute("SELECT * FROM dbo.t_pedidos_ame2 WHERE id_origem_int=? AND id_item_pedido=?",origem,item))
        if not rows:
            raise HTTPException(404,"Pedido não encontrado nesta origem.")
        return {key.lower():str(value) if type(value) is int else value
                for key,value in rows[0].items() if key.lower() in importador.FIELDS}


@app.get("/api/pedidos")
def orders(user: User, origem: Positive, status: Literal["abertos","reservados","pendentes","prontos","enviados","desassociados","falhas","cancelados","etiquetas_pendentes","etiquetas_impressas","todos"]="abertos",
           busca: str=Query("", max_length=80), pagina: int=Query(1, ge=1, le=100000),
           inicio: date | None=None, fim: date | None=None, item: Item | None=None,
           dataPor: Literal["pedido","importacao","impressao"]="pedido", agrupar: bool=False):
    with transaction() as c:
        access(c,user)
        situation=origin_ok(c,origem,consulta=True,unimed=True,tasy=True,sabin=True,manual=True)
        return order_page(c,situation,origem,status,busca,pagina,inicio,fim,item,dataPor,agrupar)


def order_page(c,situation,origem,status,busca,pagina,inicio,fim,item,dataPor,agrupar=False):
    sepaco=situation.startswith("tasy")
    mv=mode(situation)
    table=queue_table(situation)
    if inicio and fim and inicio > fim:
        raise HTTPException(400,"Intervalo de datas inválido.")
    where = ["p.id_origem_int=?"]
    params = [origem]
    if status == "cancelados":
        where.append("p.iap_status=N'CANCELADO'")
    elif status != "todos":
        where.append("(p.iap_status IS NULL OR p.iap_status<>N'CANCELADO')")
    if item is not None:
        where.append("p.id_item_pedido=?")
        params.append(item)
    sent = "(ISNULL(p.iap_entregue,0)=1 OR p.iap_data_entrega IS NOT NULL)"
    reserved = "NULLIF(LTRIM(RTRIM(p.iap_id_exame)),'')"
    # A confirmação pertence ao vínculo completo, inclusive quando os IDs externos se repetem entre origens.
    label_match = "et.origem=p.id_origem_int AND et.item=p.id_item_pedido AND et.exame=p.iap_id_exame AND et.cancelada IS NULL"
    printed_join = f"""OUTER APPLY (SELECT TOP (1) et.confirmada,et.usuario FROM dbo.IntegradorEtiqueta et
        WHERE {label_match} AND et.confirmada IS NOT NULL ORDER BY et.confirmada DESC,et.lote DESC) impressa"""
    if sepaco:
        printed_join=printed_join.replace(") impressa",") webimp CROSS APPLY(SELECT COALESCE(webimp.confirmada,CONVERT(datetime2,(p.impresso_legado AT TIME ZONE 'E. South America Standard Time') AT TIME ZONE 'UTC')) AS confirmada,COALESCE(webimp.usuario,p.operador_impressao) AS usuario) impressa")
    filter_joins = ""
    if dataPor == "impressao" and status != "etiquetas_impressas":
        raise HTTPException(400,"Selecione a fila Impressas para consultar a data de impressão.")
    if status in ("etiquetas_pendentes","etiquetas_impressas"):
        where.append(reserved + " IS NOT NULL")
        if dataPor == "impressao":
            filter_joins = printed_join
            where.append("impressa.confirmada IS NOT NULL")
        else:
            printed = f"EXISTS (SELECT 1 FROM dbo.IntegradorEtiqueta et WHERE {label_match} AND et.confirmada IS NOT NULL)"
            if sepaco:
                printed="("+printed+" OR p.impresso_legado IS NOT NULL)"
            where.append(printed if status == "etiquetas_impressas" else "NOT " + printed)
    if status == "prontos":
        filter_joins = laudos.patient_joins(mv)
        pronto = laudos.ready_to_send(mv)
        if ame_producao():
            for tabela, coluna in (("T_Unimed_Exames_Vinculo","IdExame"), ("T_Tasy_Exames_Vinculo","Id_Exame"),
                                   ("IntegradorMaterialManual","exame"), ("IntegradorSabinItem","exame_iap")):
                if not tabela_de_vinculo(c, "dbo." + tabela):
                    pronto = pronto.replace(f"NOT EXISTS(SELECT 1 FROM dbo.{tabela} WHERE {coluna}=p.iap_id_exame)", "1=1")
        where.append(pronto)
    if status in ("abertos","reservados","pendentes"):
        where.append("NOT " + sent)
    if status == "falhas":
        where.extend(["NOT "+sent,"""(SELECT TOP (1) l.estado FROM dbo.IntegradorEnvioSalutem l
            WHERE l.origem=p.id_origem_int AND l.item=p.id_item_pedido AND l.exame=p.iap_id_exame
            ORDER BY l.id DESC) IN ('FALHA','A_CONFIRMAR')"""])
        if sepaco:
            where[-1]="("+where[-1]+" OR p.status_legado IN ('FALHA','ERRO'))"
    if status == "desassociados":
        where.extend([reserved+" IS NULL", """EXISTS (SELECT 1 FROM dbo.IntegradorEvento ev
          WHERE ev.origem=p.id_origem_int AND ev.item=p.id_item_pedido AND ev.operacao='DESASSOCIACAO')"""])
    if sepaco and status=="desassociados":
        where[-1]="""EXISTS(SELECT 1 FROM dbo.IntegradorTasyItemHistorico h JOIN dbo.IntegradorEvento ev
            ON ev.origem=h.origem AND ev.item=h.item AND ev.operacao='DESASSOCIACAO'
            WHERE h.origem=p.id_origem_int AND h.sequencia_id=p.sequencia_id)"""
    if status == "enviados":
        where.append(sent)
    if status in ("reservados","pendentes"):
        where.append(reserved + (" IS NULL" if status == "pendentes" else " IS NOT NULL"))
    column = "p.integrador_recebido_em" if dataPor == "importacao" else "p.dt_pedido"
    ordering = ("p.integrador_recebido_em DESC," if dataPor == "importacao" else "") + "p.dt_pedido DESC,p.id_item_pedido DESC"
    if dataPor == "impressao":
        column = "impressa.confirmada"
        ordering = column + " DESC,p.id_item_pedido DESC"

    def date_bound(day):
        if dataPor == "impressao":
            return datetime.combine(day,time.min,agenda.SAO_PAULO).astimezone(timezone.utc).replace(tzinfo=None)
        return day

    if inicio:
        where.append(column + ">=?")
        params.append(date_bound(inicio))
    if fim:
        if fim == date.max:
            where.append(column + " IS NOT NULL")
        else:
            where.append(column + "<?")
            params.append(date_bound(fim + timedelta(days=1)))
    orig_expr="-1" if mv=="manual" else "p.id_origem_int"
    pedido_expr="p.pedido" if mv else "p.id_item_pedido"
    key_expr="p.codigo" if mv=="manual" else "COALESCE((SELECT m.chave FROM dbo.IntegradorTasyMaterial m WHERE m.origem=p.id_origem_int AND m.item=p.id_item_pedido),p.sequencia_id)" if sepaco else "p.id_item_pedido"
    tracing=f""" LEFT JOIN dbo.IntegradorNumeroReq nr ON nr.origem={orig_expr} AND nr.pedido={pedido_expr}
        LEFT JOIN dbo.IntegradorNumeroFrasco nf ON nf.requisicao=nr.numero AND nf.chave={key_expr} """
    trace=re.fullmatch(r"([RF])([1-9][0-9]{0,17})",busca.strip(),re.I)
    if trace:
        where.append("("+("nr" if trace[1].upper()=="R" else "nf")+".numero=? OR p.iap_id_exame=?)")
        params.extend([int(trace[2]),busca.strip()])
        filter_joins+=tracing
    elif busca.strip():
        like = busca.strip().replace("[","[[]").replace("%","[%]").replace("_","[_]") + "%"
        where.append("(p.nm_paciente LIKE ? OR p.iap_id_exame LIKE ? OR CONVERT(varchar(20),p.id_item_pedido)=?)")
        params.extend([like, like, busca.strip()])
        if mv:
            where[-1] = "(" + where[-1] + " OR CONVERT(varchar(20),p.pedido)=? OR CONVERT(varchar(20),p.atendimento)=? OR CONVERT(varchar(20),p.codigo_pai)=? OR CONVERT(varchar(20),p.codigo)=?)"
            params.extend([busca.strip()]*4)
    extra = ("CONVERT(varchar(20),p.pedido) AS pedido,CONVERT(varchar(20),p.codigo_pai) AS codigoPai,"
             "CONVERT(varchar(20),p.codigo) AS codigo,CONVERT(varchar(20),p.atendimento) AS atendimento,p.vinculo," if mv else "")
    if sepaco:
        extra+="CONVERT(varchar(20),p.sequencia_id) AS sequenciaId,p.status_legado AS statusLegado,(SELECT COUNT(*) FROM dbo.IntegradorFilaTasy ids WHERE ids.id_origem_int=p.id_origem_int AND ids.sequencia_id=p.sequencia_id AND ids.iap_id_exame IS NOT NULL) AS totalExames,"
    readiness = "p.iap_conferido=1 AND p.vinculo>0" if mv else "p.prontuario>0"
    start=(pagina-1)*40+1
    if situation.startswith("unimed"):
        extra+=" p.crm_solicitante AS crmSolicitante,"
    grouped=mv and agrupar and item is None
    filtered=f" FROM {table} p "+filter_joins+" WHERE "+" AND ".join(where)
    if grouped:
        # A unidade da paginação é a solicitação. Os filtros continuam selecionando materiais.
        cte=f"""WITH filtrados AS (
            SELECT p.id_origem_int,p.pedido,p.id_item_pedido,{column} AS data_ordem {filtered}),
          grupos AS (SELECT TOP (?) pedido,
              ROW_NUMBER() OVER(ORDER BY MAX(data_ordem) DESC,pedido DESC) AS linha
              FROM filtrados GROUP BY pedido ORDER BY MAX(data_ordem) DESC,pedido DESC),
          pagina AS (SELECT f.id_origem_int,f.id_item_pedido,g.linha
              FROM grupos g JOIN filtrados f ON f.pedido=g.pedido WHERE g.linha BETWEEN ? AND ?)"""
        args=[*params,start+40,start,start+39]
        extra+=" (SELECT MAX(linha) FROM grupos) AS ultimoGrupo,"
    else:
        cte=f"""WITH pedidos AS (SELECT TOP (?) p.id_origem_int,p.id_item_pedido,
              ROW_NUMBER() OVER(ORDER BY {ordering}) AS linha {filtered} ORDER BY {ordering}),
          pagina AS (SELECT * FROM pedidos WHERE linha BETWEEN ? AND ?)"""
        args=[start+40,*params,start,start+40]
    sql=cte+f"""
      SELECT nr.numero requisicaoIap,{("CASE WHEN NOT EXISTS(SELECT 1 FROM dbo.IntegradorTasyMaterial mt WHERE mt.origem=p.id_origem_int AND mt.item=p.id_item_pedido) THEN NULL ELSE nf.numero END" if sepaco else "nf.numero")} frascoIap,nf.seq sequenciaFrasco,{extra} CONVERT(varchar(20),p.id_item_pedido) AS item,p.nm_paciente AS paciente,p.dt_nascimento AS nascimento,
        p.cpf,p.celular,p.sexo,p.nm_medico AS medico,p.exame AS procedimento,p.dt_pedido AS data,p.iap_conferido AS conferido,
        p.integrador_recebido_em AS importadoEm,p.integrador_fuso_incerto AS fusoIncerto,
        CONVERT(nvarchar(max),p.observacao_pedido) AS clinica,NULLIF(LTRIM(RTRIM(p.iap_id_exame)),'') AS exame,
        COALESCE(v.NoPaciente,CASE WHEN ident.total=1 THEN ident.NoPaciente END) AS noPaciente,
        CASE WHEN v.NoPaciente IS NOT NULL THEN 1 ELSE ident.total END AS correspondencias,
        CASE WHEN pi.novo=1 AND pi.paciente=v.NoPaciente THEN 1 ELSE 0 END AS pacienteNovo,
        CASE WHEN pi.paciente IS NULL AND v.NoPaciente IS NULL AND ISNULL(p.iap_conferido,0)=0
             THEN pi.detalhe END AS revisaoPaciente,
        CASE WHEN p.iap_entregue=1 OR p.iap_data_entrega IS NOT NULL THEN 1 ELSE 0 END AS enviado,
        ultima.solicitada AS etiquetaSolicitadaEm,ultima.usuario AS etiquetaSolicitadaPor,
        ultima.reimpressao AS etiquetaReimpressao,ultima.motivo_reimpressao AS etiquetaMotivo,
        CASE WHEN ultima.confirmada IS NULL THEN CONVERT(varchar(36),ultima.lote) END AS etiquetaLotePendente,
        impressa.confirmada AS etiquetaImpressaEm,impressa.usuario AS etiquetaImpressaPor,
        cancelado.motivo AS motivoCancelamento,cancelado.usuario AS canceladoPor,cancelado.em_utc AS canceladoEmUtc,
        CASE associado.reservado WHEN 1 THEN 'reservado' WHEN 0 THEN 'paciente' END AS origemVinculo,
        p.iap_status AS statusEnvio, l.estado AS envioEstado,l.simulado AS envioSimulado,l.id AS tentativaEnvio,
        CASE WHEN {readiness} AND """+laudos.READY+f""" THEN 1 ELSE 0 END AS laudoDisponivel,
        COALESCE(e.unidade_reserva,a.unidade_reserva) AS reserva,COALESCE(e.unidade_entrada,a.unidade_entrada) AS entrada,
        COALESCE(e.unidade_execucao,a.unidade_execucao) AS execucao
      FROM pagina k JOIN {table} p ON p.id_origem_int=k.id_origem_int AND p.id_item_pedido=k.id_item_pedido {tracing}
      """+laudos.patient_joins(mv)+f"""
      OUTER APPLY (SELECT TOP (1) et.lote,et.solicitada,et.confirmada,et.usuario,et.reimpressao,et.motivo_reimpressao
          FROM dbo.IntegradorEtiqueta et
          WHERE {label_match} ORDER BY et.solicitada DESC,et.lote DESC) ultima
      {printed_join}
      LEFT JOIN dbo.IntegradorExameAssociado associado ON associado.origem=k.id_origem_int
          AND associado.item=k.id_item_pedido AND associado.exame=p.iap_id_exame
      LEFT JOIN dbo.IntegradorPacienteImportacao pi ON pi.origem=k.id_origem_int
          AND pi.pedido={("p.pedido" if mv else "p.id_item_pedido")}
      LEFT JOIN dbo.IntegradorPedidoCancelado cancelado ON cancelado.origem=k.id_origem_int AND cancelado.item=k.id_item_pedido
      OUTER APPLY (SELECT TOP (1) id,estado,simulado FROM dbo.IntegradorEnvioSalutem WHERE origem=p.id_origem_int
        AND item=p.id_item_pedido AND exame=p.iap_id_exame ORDER BY id DESC) l ORDER BY k.linha"""
    if grouped:
        sql+=",p.codigo_pai,p.codigo,p.id_item_pedido"
    if sepaco:
        sql=sql.replace("ultima.solicitada AS etiquetaSolicitadaEm","COALESCE(ultima.solicitada,CONVERT(datetime2,(COALESCE(p.solicitada_legado,p.impresso_legado) AT TIME ZONE 'E. South America Standard Time') AT TIME ZONE 'UTC')) AS etiquetaSolicitadaEm")
        sql=sql.replace("WHEN 0 THEN 'paciente' END AS origemVinculo","WHEN 0 THEN 'paciente' ELSE CASE WHEN EXISTS(SELECT 1 FROM dbo.IntegradorEvento ev WHERE ev.origem=k.id_origem_int AND ev.item=k.id_item_pedido AND ev.exame=p.iap_id_exame AND ev.operacao='RESERVA') THEN 'reserva_web' END END AS origemVinculo")
        sql=sql.replace("cancelado.motivo AS motivoCancelamento","COALESCE(cancelado.motivo,p.motivo_legado) AS motivoCancelamento")
    if status == "prontos" and situation not in ("salutem","unimed","tasy","sabin"):
        return {"items": [], "proxima": False}
    rows = records(c.execute(sql,*args))
    # Abrange registros legados gravados diretamente no SQL depois da instalação.
    for row in rows:
        if row["frascoIap"] is None and mv!="manual":
            from .rastreio import registrar
            pedido=int(row.get("pedido") or row["item"])
            chave=int(row.get("sequenciaId") or row["item"])
            if sepaco:
                from .rastreio import tasy as registrar_tasy
                registrar_tasy(c,origem,pedido,chave)
                chave=c.execute("SELECT chave FROM dbo.IntegradorTasyMaterial WHERE origem=? AND item=?",origem,int(row["item"])).fetchval() or chave
            row["requisicaoIap"],row["frascoIap"],row["sequenciaFrasco"]=registrar(c,origem,pedido,chave)
    if grouped:
        more=bool(rows and rows[0]["ultimoGrupo"]>=start+40)
        for row in rows:
            del row["ultimoGrupo"]
        return {"items":rows,"proxima":more}
    return {"items": rows[:40], "proxima": len(rows)>40}


@app.get("/api/pacientes")
def patient_search(user: User, origem: Positive, item: Item, busca: str=Query("", max_length=80)):
    with transaction() as c:
        access(c,user,"operar")
        origin_ok(c,origem)
        return pacientes.search(c,origem,item,busca)


class Reserve(BaseModel):
    origem: Positive
    itens: list[Item] = Field(min_length=1,max_length=500)
    unidade: int
    tipo: Positive

    @field_validator("itens")
    @classmethod
    def unique(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("Há itens repetidos.")
        return value


class Binding(BaseModel):
    origem: Positive
    item: Item
    exame: Exam


class ExistingExam(Binding,extra="forbid"):
    paciente: Positive
    unidade: Positive
    reservado: bool


@app.get("/api/exames/disponiveis")
def existing_exams(origem: Positive,item: Item,paciente: Positive,user: User,
                   busca: str=Query("",max_length=9,pattern="^[A-Za-z0-9]*$"),antes: Exam | None=None):
    with transaction() as c:
        access(c,user,"operar")
        situation=origin_ok(c,origem,unimed=True,tasy=True,sabin=True,manual=True)
        if situation=="tasy":
            seq=tasy_operacao.sequence(c,origem,item,paciente)
            if tasy_operacao.linked_exams(c,seq):
                conflict("A sequência já tem exame vinculado. Atualize a fila.")
        else:
            order=operations.association_order(c,origem,item,paciente,mode(situation))
            if (order.exame or "").strip():
                conflict("O item já tem um exame associado.")
        number=busca.upper()
        rows=operations.available_exams(c,paciente,number,antes)
        blocked=[]
        if not rows and antes is None and re.fullmatch(r"[A-Z]?[0-9]{7,8}",number):
            matches=operations.available_exams(c,paciente,number,exact=True)
            blocked=[{"exame":r["exame"],"motivo":r["motivo"]} for r in matches if r["motivo"]]
            rows=[r for r in matches if not r["motivo"]]
        return {"items":rows[:30],"proxima":len(rows)>30,"indisponiveis":blocked}


@app.post("/api/exames/associar")
def associate_exam(body: ExistingExam,user: User):
    with transaction() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        access(c,user,"operar")
        situation=origin_ok(c,body.origem,unimed=True,tasy=True,sabin=True,manual=True)
        if situation=="tasy":
            tasy_operacao.associate(c,body.origem,body.item,body.exame,body.paciente,body.reservado,body.unidade,user)
            return {"exame":body.exame}
        mv=mode(situation)
        if not mv and os.getenv("Integracoes__PermitirOperacoesSalutem","false").lower() not in ("true","1"):
            conflict("As operações do Salutem estão desabilitadas na homologação.")
        operations.associate(c,body.origem,body.item,body.exame,body.paciente,body.reservado,body.unidade,user,mv)
    return {"exame":body.exame}


class UnitChange(Binding):
    etapa: Literal["entrada","execucao"]
    unidade: int
    anterior: int | None


class Unlink(Binding):
    motivo: str = Field(min_length=1,max_length=300)

    @field_validator("motivo")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Informe o motivo.")
        return value.strip()


@app.post("/api/reservas")
def reserve(body: Reserve, request: Request, user: User):
    with transaction() as c:
        access(c,user,"operar")
        origin_ok(c,body.origem)
        if not all(os.getenv(k,'false').lower() in ('1','true') for k in ('Integracoes__PermitirOperacoesSalutem','Integracoes__PermitirReservas')):
            conflict('A reserva Salutem está desabilitada na configuração das integrações.')
        importador.sql_fields(c)
        if not c.execute("""SELECT 1 WHERE OBJECT_ID('dbo.Web_Integracao_AlocarFaixa','P') IS NOT NULL AND
          HAS_PERMS_BY_NAME('dbo.Web_Integracao_ReservarSalutem','OBJECT','EXECUTE')=1 AND EXISTS(SELECT 1 FROM sys.parameters
          WHERE object_id=OBJECT_ID('dbo.Web_Integracao_ReservarSalutem') AND name='@ItensXml')""").fetchone():conflict('Confira as procedures e permissões de reserva Salutem.')
        return operations.reserve(c,body.origem,body.itens,body.unidade,body.tipo,user)


@app.post("/api/unidade")
def change(body: UnitChange, user: User):
    with transaction() as c:
        access(c,user,"operar")
        situation=origin_ok(c,body.origem,unimed=True,tasy=True,sabin=True,manual=True)
        mv=mode(situation)
        operations.register_unit(c,body.origem,body.item,body.exame,body.etapa,body.unidade,body.anterior,user,mv=mv)
    return {"gravado":True}


@app.post("/api/desassociar")
def unlink(body: Unlink, user: User):
    with transaction() as c:
        access(c,user,"cancelar")
        situation=origin_ok(c,body.origem,unimed=True,tasy=True,sabin=True,manual=True)
        if situation=="tasy":
            tasy_operacao.unlink(c,body.origem,body.item,body.exame,body.motivo,user)
        else:
            operations.unlink(c,body.origem,body.item,body.exame,body.motivo,user,mv=mode(situation))
    return {"gravado":True}


class PedidoParaCancelar(BaseModel, extra="forbid"):
    item: Item
    exame: Exam | None


class Cancelamento(BaseModel, extra="forbid"):
    origem: Positive
    pedidos: list[PedidoParaCancelar] = Field(min_length=1,max_length=500)
    motivo: str = Field(min_length=1,max_length=300)

    @field_validator("pedidos")
    @classmethod
    def distintos(cls, rows):
        if len({r.item for r in rows}) != len(rows):
            raise ValueError("Há pedidos repetidos.")
        return rows

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, value):
        if not value.strip():
            raise ValueError("Informe o motivo do cancelamento.")
        return value.strip()


@app.post("/api/pedidos/cancelar")
def cancel_orders(body: Cancelamento, user: User):
    with transaction() as c:
        access(c,user,"cancelar")
        situation=origin_ok(c,body.origem,unimed=True,tasy=True,sabin=True,manual=True)
        expected={r.item:r.exame for r in body.pedidos}
        if situation=="tasy":
            return tasy_operacao.cancel(c,body.origem,expected,body.motivo,user)
        else:
            total=operations.cancel_orders(c,body.origem,expected,body.motivo,user,mv=mode(situation))
    return {"cancelados":total, "jaCancelados":len(body.pedidos)-total}


@app.get("/api/historico")
def history(user: User, origem: Positive, item: Item):
    with transaction() as c:
        access(c,user)
        situation=origin_ok(c,origem,consulta=True,unimed=True,tasy=True,sabin=True,manual=True)
        if situation.startswith("tasy"):
            return tasy_operacao.history(c,origem,item)
        mv=mode(situation)
        conference = """ UNION ALL SELECT COALESCE(ev.acao,N'CONFERÊNCIA'),NULL,NULL,ev.usuario,ev.justificativa,ev.em_utc
            FROM dbo.IntegradorPedidoConferencia ev JOIN dbo.IntegradorPedidoItem i ON i.origem=ev.origem AND i.pedido=ev.pedido
            WHERE i.origem=? AND i.item_legado=? AND (ev.item IS NULL OR ev.item=i.item_legado)""" if mv else ""
        extra_args=[origem,item] if mv else []
        order_key="(SELECT pedido FROM dbo.IntegradorPedidoItem WHERE origem=? AND item_legado=?)" if mv else "?"
        conference += """ UNION ALL SELECT CASE WHEN a.novo=1 THEN N'CADASTRO AUTOMÁTICO'
                WHEN a.conferido=1 THEN N'CONFERÊNCIA AUTOMÁTICA' ELSE N'IDENTIFICAÇÃO NA IMPORTAÇÃO' END,
            NULL,NULL,a.usuario,a.detalhe+CASE WHEN a.novo=1 AND a.conferido=1 THEN N' Conferido automaticamente.'
            ELSE N'' END,a.em_utc FROM dbo.IntegradorPacienteImportacao a WHERE a.origem=? AND a.pedido="""+order_key
        extra_args.extend([origem,origem,item] if mv else [origem,item])
        if mv=="manual":
            conference+=""" UNION ALL SELECT acao,NULL,NULL,usuario,detalhe,em FROM dbo.IntegradorReqHistorico WHERE pedido=?
                UNION ALL SELECT N'ANEXO RECEBIDO',NULL,NULL,autor,titulo,criado FROM dbo.IntegradorReqDoc WHERE pedido=?"""
            conference=conference.replace("FROM dbo.IntegradorReqHistorico WHERE pedido=?","FROM dbo.IntegradorReqHistorico WHERE pedido=(SELECT pedido FROM dbo.IntegradorMaterialManual WHERE item=?)").replace("FROM dbo.IntegradorReqDoc WHERE pedido=?","FROM dbo.IntegradorReqDoc WHERE pedido=(SELECT pedido FROM dbo.IntegradorMaterialManual WHERE item=?)")
            extra_args.extend([item,item])
        if mv=="sabin":
            conference+=""" UNION ALL SELECT operacao,NULL,NULL,usuario,mensagem,em_utc FROM dbo.IntegradorSabinHistorico
                WHERE origem=? AND item=?"""
            extra_args.extend([origem,item])
        elif mv is True:
            conference += """ UNION ALL SELECT N'IMPORTAÇÃO',NULL,NULL,p.importado_por,NULL,p.importado_utc
                FROM dbo.IntegradorPedido p JOIN dbo.IntegradorPedidoItem i ON i.origem=p.origem AND i.pedido=p.pedido
                WHERE i.origem=? AND i.item_legado=?"""
            extra_args.extend([origem,item])
            if c.execute("SELECT OBJECT_ID(N'dbo.T_Unimed_Laudos_Envios',N'U')").fetchval() is not None:
                conference += """ UNION ALL SELECT N'ENVIO LEGADO UNIMED',NULL,NULL,l.Usuario,
                    CONCAT(l.Estado,' · HTTP ',l.HttpStatus),COALESCE(l.FinalizadoEmUtc,l.IniciadoEmUtc)
                    FROM dbo.IntegradorPedidoItem i JOIN dbo.T_Unimed_Laudos_Envios l ON l.IdItem=i.item_legado
                    WHERE i.origem=? AND i.item_legado=?"""
                extra_args.extend([origem,item])
        return records(c.execute("""SELECT operacao,exame,unidade,usuario,motivo,em_utc AS data
            FROM dbo.IntegradorEvento WHERE origem=? AND item=?
            UNION ALL SELECT N'CANCELAMENTO DO PEDIDO',exame,NULL,usuario,motivo,em_utc
            FROM dbo.IntegradorPedidoCancelado WHERE origem=? AND item=?
            UNION ALL SELECT CASE WHEN reimpressao=1 THEN N'REIMPRESSÃO SOLICITADA' ELSE N'ETIQUETA SOLICITADA' END,
                exame,NULL,usuario,motivo_reimpressao,solicitada
            FROM dbo.IntegradorEtiqueta WHERE origem=? AND item=?
            UNION ALL SELECT CASE WHEN reimpressao=1 THEN N'REIMPRESSÃO CONFIRMADA' ELSE N'ETIQUETA CONFIRMADA' END,
                exame,NULL,usuario,motivo_reimpressao,confirmada
            FROM dbo.IntegradorEtiqueta WHERE origem=? AND item=? AND confirmada IS NOT NULL
            UNION ALL SELECT CASE WHEN execucao IS NOT NULL AND simulado=0 THEN N'ENVIO AGENDADO' WHEN execucao IS NOT NULL THEN N'SIMULAÇÃO AGENDADA' WHEN simulado=1 THEN N'SIMULAÇÃO DE ENVIO' ELSE N'ENVIO DE LAUDO' END,
                exame,NULL,usuario,detalhe,criado
            FROM dbo.IntegradorEnvioSalutem WHERE origem=? AND item=?
            UNION ALL SELECT 'CONFERÊNCIA DE ENTREGA',exame,NULL,revisado_por,revisao,revisado_em
            FROM dbo.IntegradorEnvioSalutem WHERE origem=? AND item=? AND revisado_em IS NOT NULL
            """+conference+" ORDER BY data DESC",*([origem,item]*6+extra_args)))



class LabelReason(BaseModel):
    motivo: str | None = Field(default=None,max_length=200)

    @field_validator("motivo")
    @classmethod
    def trim_reason(cls, value):
        reason = (value or "").strip()
        if len(reason.encode("utf-16-le")) > 400:
            raise ValueError("Use até 200 caracteres no motivo da reimpressão.")
        return reason or None


class LabelRun(LabelReason):
    origem: Positive
    pedidos: list[Binding] = Field(min_length=1,max_length=500)
    layout: labels.Layout
    novasVias: list[Item] | None = Field(default=None,max_length=500)


class Confirmation(LabelReason):
    lote: UUID
    origem: Positive
    item: Item | None = None


@app.post("/api/etiquetas")
def label_run(body: LabelRun, user: User):
    run_id = str(uuid4())
    expected = {p.item:p.exame for p in body.pedidos}
    if len(expected)!=len(body.pedidos) or any(p.origem!=body.origem for p in body.pedidos):
        raise HTTPException(400,"Confira a origem e os pedidos das etiquetas.")
    if body.novasVias is not None and not set(body.novasVias).issubset(expected):
        raise HTTPException(400,"A nova via precisa pertencer à seleção.")
    with transaction() as c:
        access(c,user,"operar")
        situation=origin_ok(c,body.origem,unimed=True,tasy=True,sabin=True,manual=True)
        table=queue_table(situation)
        contents=labels.pdf(list(expected.values()),body.layout,estilo=labels.style(c))
        lock_source(c,body.origem)
        slots = ",".join("?" for _ in expected)
        orders = f"""FROM {table} p WITH (UPDLOCK,HOLDLOCK)
            CROSS APPLY (SELECT CASE WHEN EXISTS (SELECT 1 FROM dbo.IntegradorEtiqueta et
                WHERE et.origem=p.id_origem_int AND et.item=p.id_item_pedido AND et.exame=p.iap_id_exame
                AND et.cancelada IS NULL) THEN 1 ELSE 0 END AS reimpressao) v
            WHERE p.id_origem_int=? AND p.id_item_pedido IN ({slots})
              AND (p.iap_status IS NULL OR p.iap_status<>N'CANCELADO')"""
        if situation=="tasy":
            orders=orders.replace("THEN 1 ELSE 0 END AS reimpressao","OR COALESCE(p.solicitada_legado,p.impresso_legado) IS NOT NULL THEN 1 ELSE 0 END AS reimpressao")
        actual = c.execute("SELECT p.id_item_pedido,LTRIM(RTRIM(p.iap_id_exame)),v.reimpressao "+orders,
                           body.origem,*expected).fetchall()
        if {item:exam for item,exam,_ in actual} != expected:
            conflict("O vínculo para impressão mudou. Atualize a lista.")
        repeats = {item for item,_,again in actual if again}
        if body.novasVias is not None and not repeats.issubset(body.novasVias):
            conflict("Outra emissão já foi registrada. Atualize a fila e confira a etiqueta antes de gerar uma nova via.")
        if repeats and not body.motivo:
            raise HTTPException(422,"Informe o motivo da reimpressão.")
        c.execute("""INSERT dbo.IntegradorEtiqueta(lote,origem,item,exame,usuario,reimpressao,motivo_reimpressao)
            SELECT ?,p.id_origem_int,p.id_item_pedido,LTRIM(RTRIM(p.iap_id_exame)),?,v.reimpressao,
                CASE WHEN v.reimpressao=1 THEN CONVERT(nvarchar(200),?) END """+orders,
            run_id,user,body.motivo,body.origem,*expected)
        if situation=="tasy":
            c.execute("""UPDATE v SET DT_ETIQUETA_SOLICITADA=SYSDATETIME(),USUARIO_SOLICITACAO_ETIQUETA=?,
                QT_SOLICITACOES_ETIQUETA=COALESCE(v.QT_SOLICITACOES_ETIQUETA,0)+1
                FROM dbo.T_Tasy_Exames_Vinculo v JOIN dbo.IntegradorEtiqueta l ON l.item=v.ID*2+1 AND l.exame=v.ID_EXAME
                WHERE l.origem=? AND l.lote=?""",user,body.origem,run_id)
    return Response(contents,media_type="application/pdf",
                    headers={"X-Lote":run_id,"Content-Disposition":"attachment; filename=etiquetas.pdf"})


@app.post("/api/etiquetas/confirmar")
def confirm_labels(body: Confirmation, user: User):
    with transaction() as c:
        access(c,user,"operar")
        situation=origin_ok(c,body.origem,unimed=True,tasy=True,sabin=True,manual=True)
        table=queue_table(situation)
        lock_source(c,body.origem)
        selection="lote=? AND origem=? AND usuario=?"
        args=[str(body.lote),body.origem,user]
        if body.item is not None:
            selection+=" AND item=?"
            args.append(body.item)
        rows=c.execute(f"""SELECT l.cancelada,l.exame,p.iap_id_exame,p.iap_status,
                l.confirmada,l.reimpressao,l.motivo_reimpressao
            FROM dbo.IntegradorEtiqueta l WITH (UPDLOCK,HOLDLOCK)
            LEFT JOIN {table} p WITH (UPDLOCK,HOLDLOCK)
              ON p.id_origem_int=l.origem AND p.id_item_pedido=l.item
            WHERE """+selection,*args).fetchall()
        if not rows or any(row[0] or row[1]!=(row[2] or "").strip() or (row[3] or "").strip().upper()=="CANCELADO" for row in rows):
            conflict("Lote de impressão inválido ou exame desassociado.")
        if not body.motivo and any(r.reimpressao and r.confirmada is None and not r.motivo_reimpressao for r in rows):
            raise HTTPException(422,"Informe o motivo da reimpressão.")
        c.execute("""DECLARE @novas TABLE (item bigint,exame nvarchar(9),usuario nvarchar(20),
                em_utc datetime2(3),motivo nvarchar(200));
            UPDATE dbo.IntegradorEtiqueta SET confirmada=SYSUTCDATETIME(),
                motivo_reimpressao=CASE WHEN reimpressao=1 THEN COALESCE(motivo_reimpressao,?) END
            OUTPUT inserted.item,inserted.exame,inserted.usuario,inserted.confirmada,inserted.motivo_reimpressao INTO @novas
            WHERE """+selection+""" AND confirmada IS NULL;
            IF EXISTS (SELECT 1 FROM @novas WHERE motivo IS NOT NULL)
            BEGIN
                DECLARE @ultimo bigint;
                SELECT @ultimo=ISNULL(MAX(id_alteracao),0) FROM dbo.T_log_caderno WITH (TABLOCKX,HOLDLOCK);
                INSERT dbo.T_log_caderno(id_alteracao,id_exame,usuario,data,anterior,alteracao)
                SELECT @ultimo+ROW_NUMBER() OVER(ORDER BY item),exame,usuario,
                    CONVERT(datetime2(3),(em_utc AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time'),
                    N'',N'Reimpressão de etiqueta. Motivo: '+motivo
                FROM @novas WHERE motivo IS NOT NULL;
            END""",body.motivo,*args)
        while c.nextset():
            pass
        if situation=="tasy":
            c.execute("""UPDATE v SET DT_ETIQUETA_IMPRESSA=CONVERT(datetime2,(l.confirmada AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time'),
                USUARIO_CONFIRMACAO_ETIQUETA=l.usuario FROM dbo.T_Tasy_Exames_Vinculo v
                JOIN dbo.IntegradorEtiqueta l ON l.item=v.ID*2+1 AND l.exame=v.ID_EXAME
                WHERE l.lote=? AND l.origem=? AND l.usuario=? AND l.confirmada IS NOT NULL AND (? IS NULL OR l.item=?)
                AND (v.DT_ETIQUETA_IMPRESSA IS NULL OR v.DT_ETIQUETA_IMPRESSA<=CONVERT(datetime2,(l.confirmada AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time'))""",
                str(body.lote),body.origem,user,body.item,body.item)
    return {"confirmado":True}

class SimulateReport(Binding, extra="forbid"):
    modo: Literal['unitario','concatenado']='unitario'
    cenario: Literal["positivo","negativo"]


class ReviewDelivery(Unlink):
    tentativa: Item
    recebido: bool


@app.get("/api/laudos/preparar-simulacao")
def prepare_simulation(user: User, origem: Positive, item: Item, exame: Exam):
    body = Binding(origem=origem,item=item,exame=exame)
    with transaction() as c:
        chart,_ = laudos.eligible(c,body,user)
    return {"simulado":True,"prontuario":str(chart)}


@app.post("/api/unimed/laudos/enviar")
def send_unimed_report(body: Binding,user: User):
    return laudos.send_unimed(body,user)


@app.post("/api/laudos/simular")
def simulate_report(body: SimulateReport,user: User):
    if body.modo=="concatenado":
        return laudos.simulate_tasy_group(body,user)
    return laudos.simulate(body,user)


@app.post("/api/laudos/conferir-entrega")
def review_delivery(body: ReviewDelivery,user: User):
    return laudos.reconcile(body,user)


@app.get("/api/laudos/enviado")
def sent_report(user: User, origem: Positive, item: Item, exame: Exam):
    with transaction() as c:
        access(c,user)
        situation=origin_ok(c,origem,consulta=True,unimed=True,tasy=True,sabin=True)
        pdf = laudos.stored_pdf(c,origem,item,exame,mode(situation))
    return Response(pdf,media_type="application/pdf",headers={"Content-Disposition":f'inline; filename="{exame}.pdf"'})

@app.get("/api/agenda")
def agenda_overview(user: User):
    with transaction() as c:
        access(c,user)
        return agenda.overview(c)


@app.post("/api/agenda")
def save_schedule(body: agenda.Schedule, user: User):
    with transaction() as c:
        return agenda.save(c,body,user,agenda.local_now())


@app.get("/api/agenda/execucoes/{run}/itens")
def scheduled_items(run: Item, user: User, depois: int=Query(0,ge=0)):
    with transaction() as c:
        access(c,user)
        sepaco=c.execute("SELECT e.origem FROM dbo.IntegradorAgendaExecucao e JOIN ("+ORIGENS_CADASTRADAS+
                         ") o ON o.id=e.origem WHERE e.id=? AND o.situacao IN ('tasy','tasy_inativa')",run).fetchone()
        if sepaco:
            rows=records(c.execute("""SELECT TOP(51) CONVERT(varchar(20),a.item) AS item,a.exame,a.estado,a.detalhe,
                CONVERT(varchar(20),COALESCE(f.pedido,h.pedido)) AS pedido,COALESCE(f.codigo,p.NR_SEQUENCIA) AS codigo,1 AS tasy
                FROM dbo.IntegradorAgendaItem a LEFT JOIN dbo.IntegradorFilaTasy f ON f.id_origem_int=? AND f.id_item_pedido=a.item
                LEFT JOIN dbo.IntegradorTasyItemHistorico h ON h.origem=? AND h.item=a.item
                LEFT JOIN dbo.T_Tasy_Prescricoes p ON p.ID=h.sequencia_id
                WHERE a.execucao=? AND a.item>? ORDER BY a.item""",sepaco.origem,sepaco.origem,run,depois))
            return {"items":rows[:50],"proxima":len(rows)>50}
        rows=records(c.execute("""SELECT TOP(51) CONVERT(varchar(20),a.item) AS item,a.exame,a.estado,a.detalhe,
            CONVERT(varchar(20),i.pedido) AS pedido,CONVERT(varchar(20),i.codigo_pai) AS codigoPai,CONVERT(varchar(20),i.codigo) AS codigo
            FROM dbo.IntegradorAgendaItem a JOIN dbo.IntegradorAgendaExecucao e ON e.id=a.execucao
            LEFT JOIN dbo.IntegradorPedidoItem i ON i.origem=e.origem AND i.item_legado=a.item
            WHERE a.execucao=? AND a.item>? ORDER BY a.item""",run,depois))
        return {"items":rows[:50],"proxima":len(rows)>50}

@app.get("/api/importacoes/agenda")
def import_overview(user: User):
    with transaction() as c:
        access(c,user)
        return agenda_importacao.overview(c)


@app.post("/api/importacoes/agenda")
def import_schedule(body: agenda_importacao.Settings,user: User):
    with transaction() as c:
        agenda_importacao.save(c,body,user)
    return {"gravado":True}


@app.post("/api/importacoes/{origem}/executar")
def import_now(origem: Positive,user: User):
    with transaction() as c:
        return agenda_importacao.run_now(c,origem,user)

@app.get("/api/importacoes/execucoes/{run}/itens")
def import_items(run: Item,user: User,depois: int=Query(0,ge=0)):
    with transaction() as c:
        access(c,user)
        if ame_producao():
            rows=records(c.execute("""SELECT TOP(51) CONVERT(varchar(20),i.item) AS item,i.erro,
                p.dt_pedido AS data,p.integrador_recebido_em AS importadoEm FROM dbo.IntegradorImportacaoItem i
                JOIN dbo.IntegradorImportacaoExecucao e ON e.id=i.execucao
                LEFT JOIN dbo.t_pedidos_ame2 p ON p.id_origem_int=e.origem AND p.id_item_pedido=i.item
                WHERE i.execucao=? AND e.origem IN (1,2) AND i.item>? ORDER BY i.item""",run,depois))
            return {"items":rows[:50],"proxima":len(rows)>50}
        sepaco=c.execute("SELECT e.origem FROM dbo.IntegradorImportacaoExecucao e JOIN ("+ORIGENS_CADASTRADAS+
                         ") o ON o.id=e.origem WHERE e.id=? AND o.situacao IN ('tasy','tasy_inativa')",run).fetchone()
        if sepaco:
            tasy.check_origin(c,sepaco.origem)
            rows=records(c.execute("""SELECT TOP(51) CONVERT(varchar(20),i.item) AS item,i.erro,
                CONVERT(varchar(20),p.NR_PRESCRICAO) AS prescricao,p.NR_SEQUENCIA AS sequencia,
                p.DT_PRESCRICAO AS data,p.DT_RECEBIMENTO AS importadoEm
                FROM dbo.IntegradorImportacaoItem i LEFT JOIN dbo.T_Tasy_Prescricoes p ON p.ID=i.item
                WHERE i.execucao=? AND i.item>? ORDER BY i.item""",run,depois))
            return {"items":rows[:50],"proxima":len(rows)>50}
        rows=records(c.execute("""SELECT TOP(51) CONVERT(varchar(20),i.item) AS item,i.erro,COALESCE(p.dt_pedido,sb.dt_pedido,CONVERT(date,(mv.recebido_utc AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time')) AS data,
            COALESCE(p.integrador_recebido_em,sb.integrador_recebido_em,CONVERT(datetime2,(mv.importado_utc AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time')) AS importadoEm,p.integrador_fuso_incerto AS fusoIncerto
            FROM dbo.IntegradorImportacaoItem i JOIN dbo.IntegradorImportacaoExecucao e ON e.id=i.execucao
            LEFT JOIN dbo.t_pedidos_ame2 p ON p.id_origem_int=e.origem AND p.id_item_pedido=i.item AND i.erro IS NULL
            LEFT JOIN dbo.IntegradorFilaSabin sb ON sb.id_origem_int=e.origem AND sb.id_item_pedido=i.item
            LEFT JOIN dbo.IntegradorPedido mv ON mv.origem=e.origem AND mv.pedido=i.item
            WHERE i.execucao=? AND i.item>? ORDER BY i.item""",run,depois))
        return {"items":rows[:50],"proxima":len(rows)>50}


@app.get('/api/tasy/{origem}/prescricoes')
def tasy_orders(origem: Positive, user: User, antes: Item | None=None, busca: str=Query('',max_length=80),
                status: Literal['todos','pendentes','reservados','cancelados']='todos'):
    with transaction() as c:
        access(c,user)
        return tasy.list_orders(c,origem,busca.strip(),antes,status)


class UnimedPatient(BaseModel, extra='forbid'):
    anterior: int = Field(ge=0, le=2147483647)
    paciente: Positive
    justificativa: str = Field(default='', max_length=300)


class UnimedReservation(BaseModel, extra='forbid'):
    paciente: Positive
    unidade: int
    tipo: Positive


@app.get('/api/unimed/{origem}/recebimentos')
def unimed_receipts(origem: Positive, user: User, antes: Item | None=None, busca: str=Query('',max_length=80)):
    with transaction() as c:
        access(c,user,'operar')
        unimed.check_origin(c,origem,write=True)
        return unimed.browse(c,origem,antes,busca.strip())


@app.post('/api/unimed/{origem}/recebimentos/{pedido}/importar')
def unimed_import(origem: Positive, pedido: Item, user: User):
    with transaction() as c:
        access(c,user,'operar')
        unimed.check_origin(c,origem,write=True)
        return unimed.import_order(c,origem,pedido,user)


@app.get('/api/unimed/{origem}/pedidos')
def unimed_orders(origem: Positive, user: User, antes: Item | None=None, busca: str=Query('',max_length=80),
                  status: Literal['todos','pendentes','reservados']='todos'):
    with transaction() as c:
        access(c,user)
        unimed.check_origin(c,origem)
        return unimed.list_orders(c,origem,antes,busca.strip(),status)


@app.get('/api/unimed/{origem}/pedidos/{pedido}/pacientes')
def unimed_candidates(origem: Positive, pedido: Item, user: User, busca: str=Query('',max_length=80)):
    with transaction() as c:
        access(c,user,'operar')
        unimed.check_origin(c,origem,write=True)
        return unimed.search_patient(c,origem,pedido,busca)


@app.post('/api/unimed/{origem}/pedidos/{pedido}/conferir')
def unimed_confirm(origem: Positive, pedido: Item, body: UnimedPatient, user: User):
    with transaction() as c:
        access(c,user,'operar')
        unimed.check_origin(c,origem,write=True)
        unimed.confirm(c,origem,pedido,body.anterior,body.paciente,body.justificativa.strip(),user)
    return {'conferido': True}


@app.post('/api/unimed/{origem}/pedidos/{pedido}/reservar')
def unimed_reserve(origem: Positive, pedido: Item, body: UnimedReservation, user: User):
    with transaction() as c:
        access(c,user,'operar')
        unimed.check_origin(c,origem,write=True)
        return unimed.reserve(c,origem,pedido,body.paciente,body.unidade,body.tipo,user)


@app.post('/api/unimed/{origem}/pedidos/{pedido}/retirar-conferencia')
def unimed_unconfirm(origem: Positive,pedido: Item,body: UnimedPatient,user: User):
    with transaction() as c:
        access(c,user,"operar")
        unimed.check_origin(c,origem,write=True)
        unimed.unconfirm(c,origem,pedido,body.paciente,user)
    return {"conferido":False}


class UnimedConference(UnimedPatient):
    conferido: bool = True


@app.put('/api/unimed/{origem}/itens/{item}/conferencia')
def unimed_item_conference(origem: Positive,item: Item,body: UnimedConference,user: User):
    with transaction() as c:
        access(c,user,"operar")
        unimed.check_origin(c,origem,write=True)
        receipt=unimed.receipt_for_item(c,origem,item)
        if body.conferido:
            unimed.confirm(c,origem,receipt,body.anterior,body.paciente,body.justificativa.strip(),user)
        else:
            unimed.unconfirm(c,origem,receipt,body.paciente,user)
    return {"conferido":body.conferido}


class NewPatient(BaseModel,extra='forbid'):
    nome: str = Field(min_length=3,max_length=80)
    nascimento: date
    sexo: Literal[1,2]
    cpf: str | None = Field(default=None,max_length=16)
    celular: str | None = Field(default=None,max_length=20)
    justificativa: str = Field(default="",max_length=300)


@app.post('/api/unimed/{origem}/itens/{item}/paciente')
def unimed_create_patient(origem: Positive,item: Item,body: NewPatient,user: User):
    with transaction() as c:
        access(c,user,"operar")
        unimed.check_origin(c,origem,write=True)
        return unimed.create_patient(c,origem,unimed.receipt_for_item(c,origem,item),body,user)


@app.post('/api/unimed/{origem}/pedidos/{pedido}/paciente')
def unimed_create_order_patient(origem: Positive,pedido: Item,body: NewPatient,user: User):
    with transaction() as c:
        access(c,user,"operar")
        unimed.check_origin(c,origem,write=True)
        return unimed.create_patient(c,origem,pedido,body,user)


@app.get('/api/tasy/{origem}/pedidos/{pedido}/completo')
def tasy_detail(origem: Positive,pedido: Item,user: User):
    with transaction() as c:
        access(c,user)
        tasy.check_origin(c,origem)
        return tasy_operacao.detail(c,origem,pedido)


@app.get('/api/tasy/{origem}/pedidos/{pedido}/pacientes')
def tasy_candidates(origem: Positive,pedido: Item,user: User,busca: str=Query('',max_length=80)):
    with transaction() as c:
        access(c,user,'operar')
        tasy.check_origin(c,origem,write=True)
        return tasy_operacao.candidates(c,origem,pedido,busca)


@app.post('/api/tasy/{origem}/pedidos/{pedido}/{acao}')
def tasy_conference(origem: Positive,pedido: Item,acao: Literal['conferir','retirar-conferencia','paciente'],
                    body: UnimedPatient | NewPatient,user: User):
    with transaction() as c:
        access(c,user,'operar')
        tasy.check_origin(c,origem,write=True)
        lock_source(c,origem)
        if acao=='paciente' and isinstance(body,NewPatient):
            if not date(1900,1,1)<=body.nascimento<=date.today():
                conflict('Confira a data de nascimento.')
            name=" ".join(body.nome.split()).title()
            cpf="".join(ch for ch in (body.cpf or '') if ch.isdigit())
            if len(name)<3 or len(name.encode('utf-16-le'))>160 or (cpf and (len(cpf)!=11 or len(set(cpf))==1)):
                conflict('Confira os dados do novo cadastro.')
            number=paciente_importacao.insert_if_absent(c,name,body.nascimento,body.sexo,cpf,body.celular,user)
            if not number:
                conflict('Há um cadastro semelhante. Selecione o paciente existente.')
            tasy_operacao.confirm(c,origem,pedido,0,number,body.justificativa,user)
            return {'noPaciente':number}
        if acao=='paciente' or not isinstance(body,UnimedPatient):
            raise HTTPException(422,'Dados incompatíveis com a operação.')
        tasy_operacao.confirm(c,origem,pedido,body.anterior,body.paciente,body.justificativa,user,acao=='conferir')
    return {'gravado':True}


class TasyReservation(BaseModel,extra='forbid'):
    sequencia: Item
    paciente: Positive
    quantidade: int=Field(ge=1,le=100)


class TasyBatch(BaseModel,extra='forbid'):
    itens: list[TasyReservation]=Field(min_length=1,max_length=100)
    tipo: Positive
    unidade: int


class TasySelection(BaseModel,extra='forbid'):
    sequencias: list[Item]=Field(min_length=1,max_length=500)


@app.post('/api/tasy/{origem}/cancelamento/itens')
def tasy_cancel_items(origem: Positive,body: TasySelection,user: User):
    with transaction() as c:
        access(c,user,'cancelar')
        tasy.check_origin(c,origem,write=True)
        keys=sorted(set(body.sequencias))
        params=','.join('?' for _ in keys)
        rows=records(c.execute(f"""SELECT CONVERT(varchar(20),p.id_item_pedido) AS item,CONVERT(varchar(20),p.pedido) AS pedido,
            CONVERT(varchar(20),p.sequencia_id) AS sequenciaId,p.codigo,p.iap_id_exame AS exame,p.iap_status AS statusEnvio,
            CASE a.reservado WHEN 1 THEN 'reservado' WHEN 0 THEN 'paciente' ELSE CASE WHEN EXISTS(
                SELECT 1 FROM dbo.IntegradorEvento ev WHERE ev.origem=p.id_origem_int AND ev.item=p.id_item_pedido
                AND ev.exame=p.iap_id_exame AND ev.operacao='RESERVA') THEN 'reserva_web' END END AS origemVinculo
            FROM dbo.IntegradorFilaTasy p LEFT JOIN dbo.IntegradorExameAssociado a ON a.origem=p.id_origem_int
                AND a.item=p.id_item_pedido AND a.exame=p.iap_id_exame
            WHERE p.id_origem_int=? AND p.sequencia_id IN ({params}) ORDER BY p.pedido,p.codigo,p.iap_id_exame""",origem,*keys))
        if {int(r['sequenciaId']) for r in rows}!=set(keys) or any(r['statusEnvio'] for r in rows):
            conflict('Confira a seleção. Há uma sequência indisponível ou com laudo em envio.')
        return rows


@app.post('/api/tasy/{origem}/reservas')
def tasy_reserve(origem: Positive,body: TasyBatch,user: User):
    with transaction() as c:
        access(c,user,'operar')
        tasy.check_origin(c,origem,write=True)
        if len({r.sequencia for r in body.itens})!=len(body.itens):
            conflict('Seleção com sequências repetidas.')
        result=[]
        for r in sorted(body.itens,key=lambda i:i.sequencia):
            nums=tasy_operacao.reserve(c,origem,r.sequencia,r.paciente,body.unidade,body.tipo,r.quantidade,user)
            result.extend(dict(item=str(r.sequencia),exame=n) for n in nums)
        return result


class ReservationItem(BaseModel):
    item: Item
    paciente: Positive


class UnimedBatch(BaseModel,extra='forbid'):
    itens: list[ReservationItem] = Field(min_length=1,max_length=500)
    unidade: int
    tipo: Positive


@app.post('/api/unimed/{origem}/reservas')
def unimed_batch(origem: Positive,body: UnimedBatch,user: User):
    with transaction() as c:
        access(c,user,"operar")
        unimed.check_origin(c,origem,write=True)
        lock_source(c,origem)
        expected={i.item:i.paciente for i in body.itens}
        if len(expected)!=len(body.itens):
            conflict("Há itens repetidos na seleção.")
        groups={}
        slots=",".join("?" for _ in expected)
        for receipt,item in c.execute(f"""SELECT pedido,item_legado FROM dbo.IntegradorPedidoItem WHERE origem=?
                AND item_legado IN ({slots}) ORDER BY pedido,item_legado""",origem,*expected).fetchall():
            groups.setdefault((receipt,expected[item]),[]).append(item)
        if sum(map(len,groups.values()))!=len(expected):
            conflict("Um item selecionado não pertence à origem.")
        result=[]
        for (receipt,patient),items in groups.items():
            reserved=unimed.reserve(c,origem,receipt,patient,body.unidade,body.tipo,user,set(items))
            result.extend(dict(item=str(item),exame=exam) for item,exam in zip(items,reserved["exames"],strict=True))
    return result


class ReceiptSelection(BaseModel):
    pedidos: list[Item] = Field(min_length=1,max_length=500)


@app.post('/api/unimed/{origem}/cancelamento/itens')
def unimed_cancellation_preview(origem: Positive,body: ReceiptSelection,user: User):
    with transaction() as c:
        access(c,user,"cancelar")
        unimed.check_origin(c,origem,write=True)
        ids=sorted(set(body.pedidos))
        slots=",".join("?" for _ in ids)
        rows=records(c.execute(f"""SELECT CONVERT(varchar(20),f.pedido) AS pedido,CONVERT(varchar(20),f.id_item_pedido) AS item,
            CONVERT(varchar(20),f.codigo_pai) AS codigoPai,CONVERT(varchar(20),f.codigo) AS codigo,f.iap_id_exame AS exame,
            CASE a.reservado WHEN 1 THEN 'reservado' WHEN 0 THEN 'paciente' END AS origemVinculo
            FROM dbo.IntegradorFilaUnimed f LEFT JOIN dbo.IntegradorExameAssociado a ON a.origem=f.id_origem_int
            AND a.item=f.id_item_pedido AND a.exame=f.iap_id_exame WHERE f.id_origem_int=? AND f.pedido IN ({slots}) ORDER BY f.pedido,f.id_item_pedido""",
                               origem,*ids))
        if {int(r["pedido"]) for r in rows}!=set(ids) or len(rows)>500:
            conflict("Confira os pedidos e selecione até 500 itens por lote.")
        return rows


@app.get('/api/unimed/{origem}/pedidos/{pedido}/itens')
def unimed_receipt_items(origem: Positive,pedido: Item,user: User):
    with transaction() as c:
        access(c,user)
        unimed.check_origin(c,origem)
        return unimed.receipt_items(c,origem,pedido)


@app.get('/api/unimed/{origem}/pedidos/{pedido}/completo')
def unimed_receipt_detail(origem: Positive,pedido: Item,user: User):
    with transaction() as c:
        access(c,user)
        unimed.check_origin(c,origem)
        return unimed.receipt_detail(c,origem,pedido)


@app.get('/api/sabin/{origem}/pedidos/{pedido}/completo')
def sabin_detail(origem: Positive,pedido: Item,user: User):
    with transaction() as c:
        access(c,user)
        sabin.check(c,origem)
        return sabin_operacao.detail(c,origem,pedido)


@app.get('/api/sabin/{origem}/pedidos/{pedido}/pacientes')
def sabin_candidates(origem: Positive,pedido: Item,user: User,busca: str=Query('',max_length=80)):
    with transaction() as c:
        access(c,user,'operar')
        sabin.check(c,origem,write=True)
        return sabin_operacao.candidates(c,origem,pedido,busca)


@app.post('/api/sabin/{origem}/pedidos/{pedido}/{acao}')
def sabin_conference(origem: Positive,pedido: Item,acao: Literal['conferir','retirar-conferencia','paciente'],
                    body: UnimedPatient | NewPatient,user: User):
    with transaction() as c:
        access(c,user,'operar')
        sabin.check(c,origem,write=True)
        lock_source(c,origem)
        if acao=='paciente' and isinstance(body,NewPatient):
            if not date(1900,1,1)<=body.nascimento<=date.today():
                conflict('Confira a data de nascimento.')
            name=" ".join(body.nome.split()).title()
            cpf="".join(ch for ch in (body.cpf or '') if ch.isdigit())
            if len(name)<3 or len(name.encode('utf-16-le'))>160 or (cpf and (len(cpf)!=11 or len(set(cpf))==1)):
                conflict('Confira os dados do novo cadastro.')
            number=paciente_importacao.insert_if_absent(c,name,body.nascimento,body.sexo,cpf,body.celular,user)
            if not number:
                conflict('Há um cadastro semelhante. Selecione o paciente existente.')
            sabin_operacao.confirm(c,origem,pedido,0,number,body.justificativa,user)
            return {'noPaciente':number}
        if acao=='paciente' or not isinstance(body,UnimedPatient):
            raise HTTPException(422,'Dados incompatíveis com a operação.')
        sabin_operacao.confirm(c,origem,pedido,body.anterior,body.paciente,body.justificativa,user,acao=='conferir')
    return {'gravado':True}



@app.post('/api/sabin/{origem}/reservas')
def sabin_reserve(origem: Positive,body: UnimedBatch,user: User):
    with transaction() as c:
        access(c,user,'operar')
        sabin.check(c,origem,True)
        lock_source(c,origem)
        if len({i.item for i in body.itens})!=len(body.itens):
            conflict('Há itens repetidos na seleção.')
        return [sabin_operacao.reserve(c,origem,i.item,i.paciente,body.unidade,body.tipo,user) for i in body.itens]

@app.post('/api/manual/{origem}/pedidos/{pedido}/{acao}')
def manual_conference(origem: Positive,pedido: Item,acao: Literal['conferir','retirar-conferencia','paciente'],
                    body: UnimedPatient | NewPatient,user: User):
    with transaction() as c:
        access(c,user,'operar')
        requisicao.verify(c,origem)
        lock_source(c,origem)
        if acao=='paciente' and isinstance(body,NewPatient):
            if not date(1900,1,1)<=body.nascimento<=date.today():
                conflict('Confira a data de nascimento.')
            name=" ".join(body.nome.split()).title()
            cpf="".join(ch for ch in (body.cpf or '') if ch.isdigit())
            if len(name)<3 or len(name.encode('utf-16-le'))>160 or (cpf and (len(cpf)!=11 or len(set(cpf))==1)):
                conflict('Confira os dados do novo cadastro.')
            number=paciente_importacao.insert_if_absent(c,name,body.nascimento,body.sexo,cpf,body.celular,user)
            if not number:
                conflict('Há um cadastro semelhante. Selecione o paciente existente.')
            requisicao.confirm(c,origem,pedido,0,number,body.justificativa,user)
            return {'noPaciente':number}
        if acao=='paciente' or not isinstance(body,UnimedPatient):
            raise HTTPException(422,'Dados incompatíveis com a operação.')
        requisicao.confirm(c,origem,pedido,body.anterior,body.paciente,body.justificativa,user,acao=='conferir')
    return {'gravado':True}



@app.post('/api/manual/{origem}/reservas')
def manual_reserve(origem: Positive,body: UnimedBatch,user: User):
    with transaction() as c:
        access(c,user,'operar')
        requisicao.verify(c,origem)
        lock_source(c,origem)
        if len({i.item for i in body.itens})!=len(body.itens):
            conflict('Há itens repetidos na seleção.')
        return [requisicao.reserve(c,origem,i.item,i.paciente,body.unidade,body.tipo,user) for i in body.itens]

@app.get('/api/manual/{origem}/receber')
def manual_inbox(origem:Positive,user:User,antes:int=9223372036854775807):
    with transaction() as c:
        access(c,user);requisicao.verify(c,origem)
        return records(c.execute("""SELECT TOP(40) (SELECT numero FROM dbo.IntegradorNumeroReq WHERE origem=-1 AND pedido=r.id) numero,id,tipo,procedencia,JSON_VALUE(dados,'$.nome') nome,criado
            FROM dbo.IntegradorReq r WHERE importado IS NULL AND id<? ORDER BY id DESC""",antes))

@app.post('/api/manual/{origem}/receber/{key}')
def manual_receive(origem:Positive,key:Item,user:User):
    with transaction() as c:
        access(c,user,'operar');requisicao.receive(c,origem,key,user)
    return {'recebido':True}

@app.get('/api/manual/{origem}/pedidos/{key}/pacientes')
def manual_candidates(origem:Positive,key:Item,user:User,busca:str=Query('',max_length=80)):
    with transaction() as c:
        access(c,user,'operar');r=requisicao.patient_row(c,origem,key)
        f=requisicao.json.loads(r.dados)
        return pacientes.candidates(c,f['nome'],date.fromisoformat(f['nascimento']),f['cpf'],r.paciente,busca)

def manual_row(c,origem,key,user,op='ler'):
    access(c,user,op);origin_ok(c,origem,consulta=op=='ler',manual=True)
    if not c.execute("SELECT 1 FROM dbo.t_config_integracoes WHERE id_origem_int=? AND NOME_SISTEMA='MANUAL WEB'",origem).fetchone():
        raise HTTPException(404,'Origem inválida.')
    return one(c.execute("SELECT * FROM dbo.IntegradorReq WHERE id=? AND (origem=? OR (origem IS NULL AND importado IS NULL))",key,origem),'Requisição não localizada.')

@app.get('/api/manual/{origem}/pedidos/{key}/completo')
def manual_detail(origem:Positive,key:Item,user:User):
    with transaction() as c:return requisicao.detail(c,manual_row(c,origem,key,user))

@app.get('/api/manual/{origem}/pedidos/{key}/anexos/{did}')
def manual_preview(origem:Positive,key:Item,did:UUID,request:Request,user:User):
    with transaction() as c:
        manual_row(c,origem,key,user);return req_docs.preview(c,key,did,request)

@app.post('/api/manual/{origem}/pedidos/{key}/anexos/importar')
def manual_documents(origem:Positive,key:Item,user:User):
    with transaction() as c:
        r=manual_row(c,origem,key,user,'operar')
        if not r.exame or not r.conferido: conflict('Confira e reserve o exame primeiro.')
        c.execute('UPDATE dbo.IntegradorReqDoc SET erro=NULL,tentativa=NULL WHERE pedido=?',key)
    return {'agendado':True}

@app.get('/api/rastreio/{codigo}')
def rastrear(codigo:str,user:User):
    m=re.fullmatch(r"([RF])([1-9][0-9]{0,17})",codigo.upper())
    if not m: raise HTTPException(400,'Informe R seguido da requisição ou F seguido do frasco.')
    with transaction() as c:
        access(c,user)
        if ame_producao():
            campo = "r.numero" if m[1] == "R" else "f.numero"
            return records(c.execute(f"""SELECT r.numero requisicao,f.numero frasco,f.seq,r.pedido,
                o.NOME_INTEGRACAO origem,p.exame descricao,p.iap_id_exame exame,
                CASE WHEN p.iap_status=N'CANCELADO' THEN 0 ELSE 1 END ativo
                FROM dbo.IntegradorNumeroReq r JOIN dbo.IntegradorNumeroFrasco f ON f.requisicao=r.numero
                JOIN dbo.t_config_integracoes o ON o.id_origem_int=r.origem
                JOIN dbo.t_pedidos_ame2 p ON p.id_origem_int=r.origem AND p.id_item_pedido=r.pedido
                WHERE r.origem IN (1,2) AND {campo}=? ORDER BY f.seq""", int(m[2])))
        return records(c.execute("""SELECT r.numero requisicao,f.numero frasco,f.seq,r.pedido,
          CASE WHEN r.origem=-1 THEN N'Requisição online' ELSE o.NOME_INTEGRACAO END origem,
          a.procedencia,a.origem_pagto,m.descricao,m.exame,m.ativo FROM dbo.IntegradorNumeroReq r
          JOIN dbo.IntegradorNumeroFrasco f ON f.requisicao=r.numero
          LEFT JOIN dbo.t_config_integracoes o ON o.id_origem_int=r.origem
          LEFT JOIN dbo.IntegradorReq a ON r.origem=-1 AND a.id=r.pedido
          LEFT JOIN dbo.IntegradorMaterialManual m ON m.frasco=f.numero
          WHERE """+('r.numero' if m[1]=='R' else 'f.numero')+"=? ORDER BY f.seq",int(m[2])))

@app.get('/api/auditoria')
def audit_list(user:User,busca:str=Query('',max_length=100),canal:Literal['Clínica','Laboratório']|None=None,
              resultado:Literal['Sucesso','Falha','Iniciada']|None=None,inicio:date|None=None,fim:date|None=None,antes:int=9223372036854775807):
    with transaction() as c:
        access(c,user,'agendar')
        rows=auditoria.pesquisar(c,busca,canal,resultado,inicio,fim,antes)
    return {'items':rows[:50],'mais':len(rows)>50}

class SalutemItem(BaseModel):
    integracaoId:Positive
    idItemPedido:Item

class SalutemConf(SalutemItem):
    conferido:bool
    paciente:Positive|None=None

class SalutemPaciente(SalutemItem):
    noPaciente:Positive
    justificativa:str|None=Field(None,max_length=300)

class SalutemNovo(SalutemItem):
    nome:str=Field(min_length=3,max_length=80)
    nascimento:date
    sexo:Literal[1,2]
    cpf:str|None=Field(None,max_length=20)
    celular:str|None=Field(None,max_length=20)
    justificativa:str|None=Field(None,max_length=300)

def salutem_write(c,user,body):
    access(c,user,'operar');origin_ok(c,body.integracaoId)
    if os.getenv('Integracoes__PermitirOperacoesSalutem','false').lower() not in ('1','true'):conflict('Operações Salutem desabilitadas.')
    lock_source(c,body.integracaoId)

@app.put('/api/integracoes/salutem/conferir')
def salutem_confirm(body:SalutemConf,user:User):
    with transaction() as c:
        salutem_write(c,user,body)
        if body.conferido:
            paciente = c.execute("""SELECT COALESCE(v.NoPaciente,CASE WHEN ident.total=1 THEN ident.NoPaciente END)
                FROM dbo.t_pedidos_ame2 p WITH(UPDLOCK,HOLDLOCK) """+laudos.patient_joins(False)+"""
                WHERE p.id_origem_int=? AND p.id_item_pedido=?""",body.integracaoId,body.idItemPedido).fetchval()
            if not paciente or (body.paciente is not None and body.paciente != paciente):
                conflict("Atualize o pedido e confirme a identificação do paciente.")
        if not c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_conferido=?,iap_data_conf=CASE WHEN ?=1 THEN SYSDATETIME() END,
          iap_resp_conferencia=CASE WHEN ?=1 THEN ? END WHERE id_origem_int=? AND id_item_pedido=? AND ISNULL(iap_entregue,0)=0
          AND iap_status IS NULL AND iap_data_entrega IS NULL AND NULLIF(LTRIM(RTRIM(iap_id_exame)),'') IS NULL;SELECT @@ROWCOUNT""",
          body.conferido,int(body.conferido),int(body.conferido),user,body.integracaoId,body.idItemPedido).fetchval():conflict('Pedido indisponível para conferência.')
    return {'conferido':body.conferido}

@app.post('/api/integracoes/salutem/pacientes/associar')
def salutem_associar(body:SalutemPaciente,user:User):
    with transaction() as c:
        salutem_write(c,user,body)
        no=c.execute('EXEC dbo.Web_Salutem_AssociarPaciente @IntegracaoId=?,@IdItemPedido=?,@Usuario=?,@NoPaciente=?,@Justificativa=?',
                body.integracaoId,body.idItemPedido,user,body.noPaciente,body.justificativa).fetchval()
    return {'noPaciente':no}

@app.post('/api/integracoes/salutem/pacientes/cadastrar')
def salutem_cadastrar(body:SalutemNovo,user:User):
    with transaction() as c:
        salutem_write(c,user,body)
        if not date(1900,1,1)<=body.nascimento<=date.today():conflict('Nascimento inválido.')
        no=c.execute('EXEC dbo.Web_Salutem_CadastrarPaciente @IntegracaoId=?,@IdItemPedido=?,@Usuario=?,@Nome=?,@Nascimento=?,@Sexo=?,@CPF=?,@Celular=?,@Justificativa=?',
                body.integracaoId,body.idItemPedido,user,body.nome.strip().title(),body.nascimento,body.sexo,body.cpf,body.celular,body.justificativa).fetchval()
    return {'noPaciente':no}

@app.get('/api/integracoes/salutem/pedidos')
def salutem_externos(integracaoId:Positive,user:User,busca:str=Query('',max_length=100),pagina:int=Query(1,ge=1,le=1000000)):
    with transaction() as c:
        access(c,user);origin_ok(c,integracaoId)
        ids=[r[0] for r in c.execute('SELECT id_item_pedido FROM dbo.t_pedidos_ame2 WHERE id_origem_int=?',integracaoId)]
    with importador.salutem_source(integracaoId,leitura=True) as (pg,cols):
        clause=" AND (strpos(lower(nm_paciente),lower(%s))>0 OR CAST(id_item_pedido AS text)=%s)" if busca.strip() else ""
        rows=pg.execute("SELECT "+",".join(cols)+" FROM public.vw_patologia WHERE "+importador.PENDING+
          " AND id_item_pedido<>ALL(%s::bigint[])"+clause+" ORDER BY id_item_pedido DESC LIMIT 41 OFFSET %s",
          (ids,*([busca.strip()]*2 if clause else []),(pagina-1)*40)).fetchall()
    return {'items':[dict(zip(cols,row)) for row in rows[:40]],'proxima':len(rows)>40}
