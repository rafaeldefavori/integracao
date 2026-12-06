"""Cliente do contrato ConnectBit e recepção dos pedidos de homologação do Sabin."""
import base64
import json
import os
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException
from reportlab.pdfgen.canvas import Canvas

from .rastreio import registrar
from .db import ORIGENS_CADASTRADAS, conflict, lock_source, transaction

TZ = ZoneInfo('America/Sao_Paulo')
PAGE = 25


def check(c, origin, write=False):
    row = c.execute(ORIGENS_CADASTRADAS+' AND c.id_origem_int=?',origin).fetchone()
    if not row or row.situacao not in ('sabin','sabin_inativa'):
        raise HTTPException(404,'Selecione a origem Hospital Albert Sabin.')
    if write:
        active = c.execute("SELECT id FROM ("+ORIGENS_CADASTRADAS+") o WHERE situacao='sabin'").fetchall()
        if len(active)!=1 or active[0][0]!=origin:
            conflict('Utilize um único cadastro ativo do Albert Sabin para o simulador.')


def simulator_client():
    try:
        token = Path(os.environ['SABIN_TOKEN_FILE']).read_text().strip()
    except (KeyError,OSError):
        token = ''
    if not token:
        raise HTTPException(503,'Configure o token do simulador do Albert Sabin na homologação.')
    return httpx.Client(base_url='http://sabin-simulador:8080', headers={'Authorization':'Bearer '+token,'Accept':'application/json'},
                        timeout=httpx.Timeout(20,connect=5),follow_redirects=False,trust_env=False)


class ConnectBitError(HTTPException):
    def __init__(self,status,message,errors):
        super().__init__(status if status in (400,404,409,422) else 502,f'ConnectBit (HTTP {status}): {message}')
        self.expected_refusal=(status==422 and isinstance(errors,list) and len(errors)==1
            and isinstance(errors[0],dict) and errors[0].get('campo')=='accessionNumber')


def call(client, method, path, **params):
    try:
        res = client.request(method,path,**params)
        body = res.json()
        if not isinstance(body,dict):
            raise ValueError
        if res.status_code not in (200,201) or body.get('sucesso') is not True:
            message = str(body.get('mensagem') or 'Resposta inválida.')[:300]
            raise ConnectBitError(res.status_code,message,body.get('erros'))
        if not isinstance(body.get('dados'),dict):
            raise ValueError
        return body['dados']
    except (ValueError,httpx.HTTPError) as exc:
        raise HTTPException(502,'Falha de comunicação com o simulador ConnectBit.') from exc


def fields(header):
    return dict(codigoPedido=header['codigoPedido'],codigoAtendimento=header['atendimento']['codigoAtendimento'],
                codigoPaciente=header['paciente']['codigoPaciente'])


def item_fields(item):
    return {key:item[key] for key in ('codigoItemPedido','accessionNumber','codigoExame','codigoExameDePara') if key in item}


def timestamp():
    return datetime.now(TZ).strftime('%Y-%m-%d %H:%M:%S')


def record(c, origin, item, user, operation, success, message):
    c.execute("""INSERT dbo.IntegradorSabinHistorico(origem,item,usuario,operacao,sucesso,mensagem)
                 VALUES(?,?,?,?,?,?)""",origin,item,user,operation,success,message[:500])


def persist(c,origin,order,user,run=None):
    try:
        header = {k:v for k,v in order.items() if k!='exames'}
        ids = fields(header)
        pedido = ids['codigoPedido']
        name = header['paciente']['nome']
        items = order['exames']
        def valid_id(v):
            return type(v) is int and 0<v<2**63
        if (not all(map(valid_id,ids.values())) or not isinstance(name,str) or not name.strip() or not items
                or header.get('operacao')!='I' or len({i['codigoItemPedido'] for i in items})!=len(items)
                or any(not valid_id(i['codigoItemPedido']) or i['accessionNumber']!=str(i['codigoItemPedido'])
                       or not isinstance(i['descricaoExame'],str) or not i.get('siglaModalidade') for i in items)):
            raise ValueError
    except (ValueError,TypeError,KeyError,AttributeError):
        raise HTTPException(422,'Pedido ConnectBit incompatível. Verifique operação, paciente, modalidade e identificadores.')
    lock_source(c,origin)
    previous = c.execute('SELECT TOP(1) cabecalho FROM dbo.IntegradorSabinItem WHERE origem=? AND pedido=?',origin,pedido).fetchval()
    if previous is not None and json.loads(previous)!=header:
        conflict('O conteúdo do pedido já importado mudou no simulador.')
    previous_order_is_new=previous is None
    if previous_order_is_new:
        c.execute("""INSERT dbo.IntegradorPedido(origem,pedido,atendimento,nome,recebido_utc,importado_por)
            VALUES(?,?,?,LEFT(CAST(? AS nvarchar(max)),100),SYSUTCDATETIME(),?)""",origin,pedido,ids['codigoAtendimento'],name,user)
    added = 0
    for i in items:
        item = i['codigoItemPedido']
        registrar(c,origin,pedido,item)
        previous = c.execute('SELECT pedido,material FROM dbo.IntegradorSabinItem WHERE origem=? AND item=?',origin,item).fetchone()
        if previous:
            if previous[0]!=pedido or json.loads(previous[1])!=i:
                conflict('O item já pertence a outro pedido ou teve seu conteúdo alterado.')
            continue
        c.execute("""INSERT dbo.IntegradorPedidoItem(origem,pedido,codigo_pai,codigo,descricao,item_legado)
            VALUES(?,?,?,?,LEFT(CAST(? AS nvarchar(max)),100),?)""",origin,pedido,pedido,item,i['descricaoExame'],item)
        c.execute("""INSERT dbo.IntegradorSabinItem(origem,pedido,item,cabecalho,material)
            VALUES(?,?,?,CAST(? AS nvarchar(max)),CAST(? AS nvarchar(max)))""",origin,pedido,item,
            json.dumps(header,ensure_ascii=False),json.dumps(i,ensure_ascii=False))
        record(c,origin,item,user,'IMPORTACAO',True,'Importado do simulador ConnectBit.')
        if run is not None:
            c.execute("INSERT dbo.IntegradorImportacaoItem(execucao,item) VALUES(?,?)",run,item)
        added += 1
    if run is not None:
        c.execute("UPDATE dbo.IntegradorImportacaoExecucao SET novos=novos+?,existentes=existentes+? WHERE id=?",added,len(items)-added,run)
    if previous_order_is_new:
        from .sabin_operacao import auto_patient
        auto_patient(c,origin,pedido,user)
    return added


def synchronize(client, origin, user):
    # Reenvia inclusive confirmações cuja resposta se perdeu após o aceite do simulador.
    with transaction() as c:
        pending = c.execute("""SELECT item,cabecalho,material FROM dbo.IntegradorSabinItem
            WHERE origem=? AND sincronizado_utc IS NULL ORDER BY pedido,item""",origin).fetchall()
    orders = {}
    for item,header,exam in pending:
        ids = fields(json.loads(header))
        body = orders.setdefault(ids['codigoPedido'],dict(ids,exames=[]))
        body['exames'].append(dict(item_fields(json.loads(exam)),statusSincronizacao='SINCRONIZADO',
                                   dataSincronizacao=timestamp()))
    count = 0
    for pedido,body in orders.items():
        try:
            result = call(client,'POST','/api/v1/iap/exames-sincronizados',json=body)
            n = len(body['exames'])
            if result.get('codigoPedido')!=pedido or result.get('examesRecebidos')!=n or result.get('examesProcessados')!=n:
                raise HTTPException(502,'O simulador não confirmou todos os itens do pedido.')
        except HTTPException as exc:
            with transaction() as c:
                for e in body['exames']:
                    record(c,origin,e['codigoItemPedido'],user,'SINCRONIZACAO',False,exc.detail)
            raise
        with transaction() as c:
            for e in body['exames']:
                item = e['codigoItemPedido']
                changed = c.execute("""UPDATE dbo.IntegradorSabinItem SET sincronizado_utc=SYSUTCDATETIME()
                    OUTPUT inserted.item WHERE origem=? AND item=? AND sincronizado_utc IS NULL""",origin,item).fetchone()
                if changed:
                    record(c,origin,item,user,'SINCRONIZACAO',True,'Item confirmado no simulador.')
                    count += 1
    return count


def import_pending(client,origin,user,run=None):
    confirmed = synchronize(client,origin,user)
    data = call(client,'GET','/api/v1/iap/pedidos-pendentes',params=dict(pagina=1,limite=50))
    orders = data.get('pedidos')
    if not isinstance(orders,list) or data.get('pagina')!=1 or not isinstance(data.get('totalRegistros'),int):
        raise HTTPException(502,'Listagem inválida no simulador ConnectBit.')
    added = 0
    for order in orders:
        with transaction() as c:
            check(c,origin,True)
            added += persist(c,origin,order,user,run)
    confirmed += synchronize(client,origin,user)
    return dict(importados=added,sincronizados=confirmed,restantes=max(0,data['totalRegistros']-len(orders)))


def list_items(c, origin, search, page):
    q = '%'+search.replace('[','[[]').replace('%','[%]').replace('_','[_]')+'%'
    rows = c.execute("""WITH fila AS (SELECT ROW_NUMBER() OVER (ORDER BY p.importado_utc DESC,s.pedido,s.item) n,
        s.item,s.cabecalho,s.material,p.importado_utc,s.sincronizado_utc,s.laudo_teste_utc
        FROM dbo.IntegradorSabinItem s JOIN dbo.IntegradorPedido p ON p.origem=s.origem AND p.pedido=s.pedido
        WHERE s.origem=? AND (p.nome LIKE ? OR CONVERT(varchar(20),p.pedido)=? OR CONVERT(varchar(20),s.item)=?))
        SELECT * FROM fila WHERE n BETWEEN ? AND ? ORDER BY n""",origin,q,search,search,(page-1)*PAGE+1,page*PAGE+1).fetchall()
    return dict(items=[dict(item=str(r.item),pedido=json.loads(r.cabecalho),exame=json.loads(r.material),
                             importadoEm=r.importado_utc,sincronizado=bool(r.sincronizado_utc),laudoRecebido=bool(r.laudo_teste_utc))
                       for r in rows[:PAGE]],proxima=len(rows)>PAGE)


def sample_report(header, exam):
    # Conteúdo e identificador estáveis para que uma repetição após timeout seja idempotente.
    buf = BytesIO()
    page = Canvas(buf,invariant=1)
    page.drawString(72,740,'HOMOLOGACAO - laudo ficticio sem valor clinico')
    page.drawString(72,710,'Item ConnectBit: '+exam['accessionNumber'])
    page.save()
    return dict(fields(header),**item_fields(exam),codigoLaudo='TESTE-'+exam['accessionNumber'],operacao='I',
                dataRealizacao=header['horaPedido'],prestadorExecutor=dict(codigoPrestador=123),
                usuarioDigitador=dict(codigoUsuario='IAP-TESTE'),laudo=dict(tipo='PDF_BASE64',mimeType='application/pdf',
                    nomeArquivo='teste.pdf',conteudoBase64=base64.b64encode(buf.getvalue()).decode('ascii')))


def send_sample(client,origin,item,user,decline):
    with transaction() as c:
        r = c.execute("""SELECT cabecalho,material,sincronizado_utc FROM dbo.IntegradorSabinItem
            WHERE origem=? AND item=?""",origin,item).fetchone()
    if not r or not r.sincronizado_utc:
        conflict('Importe e confirme a sincronização do item primeiro.')
    payload = sample_report(json.loads(r.cabecalho),json.loads(r.material))
    if decline:
        payload['accessionNumber'] += '-INVALIDO'
    try:
        data = call(client,'POST','/api/v1/iap/laudos',json=payload)
        if (decline or data.get('status')!='LAUDO_RECEBIDO'
                or any(data.get(k)!=payload[k] for k in ('codigoPedido','codigoItemPedido','accessionNumber','codigoLaudo'))):
            raise HTTPException(502,'A confirmação do laudo diverge do item enviado.')
    except HTTPException as exc:
        if decline and isinstance(exc,ConnectBitError) and exc.expected_refusal:
            msg='Recusa esperada confirmada (HTTP 422). Nenhum laudo foi entregue por esta tentativa.'
            with transaction() as c:
                record(c,origin,item,user,'TESTE_RECUSA',True,msg)
            return dict(status='RECUSA_SIMULADA',httpStatus=422,mensagem=msg)
        with transaction() as c:
            record(c,origin,item,user,'LAUDO_TESTE',False,exc.detail)
        raise
    with transaction() as c:
        c.execute("""UPDATE dbo.IntegradorSabinItem SET laudo_teste_utc=COALESCE(laudo_teste_utc,SYSUTCDATETIME())
                     WHERE origem=? AND item=?""",origin,item)
        record(c,origin,item,user,'LAUDO_TESTE',True,'Simulador retornou LAUDO_RECEBIDO.')
    return data
