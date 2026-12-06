"""Simulador local do Gateway ConnectBit 1.0 do Hospital Albert Sabin."""
import base64
import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, PositiveInt, StringConstraints

PREFIX = '/api/v1/iap'
TZ = ZoneInfo('America/Sao_Paulo')
Code = Annotated[str, StringConstraints(min_length=1, max_length=128, strip_whitespace=True)]
bearer = HTTPBearer(auto_error=False)


def now():
    return datetime.now(TZ).isoformat(timespec='seconds')


class Failure(Exception):
    def __init__(self, status, field, message):
        self.status, self.field, self.message = status, field, message


def authenticate(auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    try:
        token = Path(os.environ['SABIN_TOKEN_FILE']).read_bytes().strip()
    except (KeyError,OSError):
        raise Failure(503, 'Authorization', 'Token do simulador indisponível.')
    if not token or not auth or not secrets.compare_digest(auth.credentials.encode(), token):
        raise Failure(401, 'Authorization', 'Bearer Token ausente ou inválido.')


app = FastAPI(title='Albert Sabin · Simulador ConnectBit',version='1.0',
              dependencies=[Depends(authenticate)], redoc_url=None)


def response(message, data):
    return dict(sucesso=True, mensagem=message, dataHora=now(), dados=data)


@app.exception_handler(Failure)
def failure(request: Request, exc: Failure):
    return JSONResponse(dict(sucesso=False, mensagem=exc.message, dataHora=now(),
        erros=[dict(campo=exc.field, mensagem=exc.message)]), status_code=exc.status,
        headers={'WWW-Authenticate':'Bearer'} if exc.status == 401 else None)


@app.exception_handler(RequestValidationError)
def invalid(request: Request, exc: RequestValidationError):
    errors = [dict(campo='.'.join(map(str, error['loc'][1:])), mensagem='Campo ausente ou inválido.')
              for error in exc.errors()]
    return JSONResponse(dict(sucesso=False, mensagem='Payload inválido.', dataHora=now(), erros=errors), status_code=400)


def seed(db):
    batch = db.execute('INSERT INTO lotes DEFAULT VALUES').lastrowid
    today = datetime.now(TZ).date().isoformat()
    for i, kinds in enumerate([('AP','CITO'), ('AP',)]):
        pedido = 7000000 + batch*10+i
        exames = []
        for pos, kind in enumerate(kinds, 1):
            item = pedido*10+pos
            exame = dict(codigoItemPedido=item, accessionNumber=str(item), codigoExame=450+pos,
                codigoExameDePara='IAP00'+str(pos), descricaoExame='Anatomopatológico' if kind=='AP' else 'Citologia',
                codigoExameFaturamento=100+pos, descricaoExameFaturamento='Procedimento fictício',
                modalidade=kind, siglaModalidade=kind, codigoSetorExecutante=30, codigoSetorExecutanteDePara=None,
                descricaoSetorExecutante='Patologia', orientacao='Material de teste', dataAgendamento=None,
                horaAgendamento=None, dataRealizacao=None, descLocalRealizacao=None,
                coleta=dict(coletaRealizada=None, dataColeta=None, codigoMaterial=None, codigoMaterialDePara=None,
                            amostra=None, amostraPrincipal=None, numeroColeta=None, etiquetaExterna=None))
            exames.append(exame)
        order = dict(idIntegracao=pedido, operacao='I', codigoPedido=pedido, codigoPedidoDePara=None,
            empresaOrigem=1, dataPedido=today, horaPedido=today+' 08:30:00', observacao='Simulação de homologação.',
            atendimento=dict(codigoAtendimento=pedido+100, codigoAtendimentoDePara=None, enfermaria='Teste',
                            leito=101, descLeito='Leito de teste',descLeitoResumido='101'),
            paciente=dict(codigoPaciente=pedido+200, codigoPacienteDePara=None, nome=f'Paciente Simulado {pedido}',
                          dataNascimento=(date(1970,1,1)+timedelta(days=(2*batch+i)%14610)).isoformat(), sexo='F' if i==0 else 'M', peso=None, altura=None, carteira=None, dataValidadeCarteira=None),
            convenio=dict(codigoConvenio=10, codigoConvenioDePara=None, descricaoConvenio='Convênio fictício',
                          codigoPlano=20, codigoPlanoDePara=None, descricaoPlano='Plano de teste'),
            solicitante=dict(codigoPrestador=123, codigoPrestadorDePara=None, nomePrestador='Solicitante de teste',
                             numeroConselho='123456', tipoConselho='CRM'),
            setorSolicitante=dict(codigoSetor=1, codigoSetorDePara=None, descricaoSetor='Setor de teste'))
        db.execute('INSERT INTO pedidos VALUES(?,?,?)',(pedido,today,json.dumps(order,ensure_ascii=False)))
        db.executemany('INSERT INTO itens(item,pedido,modalidade,dados) VALUES(?,?,?,?)',[
            (e['codigoItemPedido'],pedido,e['siglaModalidade'],json.dumps(e,ensure_ascii=False)) for e in exames])
    return batch


@contextmanager
def database():
    db = sqlite3.connect(os.environ['SABIN_SIM_DB'], timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS lotes(id INTEGER PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS pedidos(pedido INTEGER PRIMARY KEY, dia TEXT, dados TEXT)')
            db.execute("""CREATE TABLE IF NOT EXISTS itens(item INTEGER PRIMARY KEY, pedido INTEGER, modalidade TEXT,
                dados TEXT, situacao TEXT NOT NULL DEFAULT 'PENDENTE', laudo TEXT, hash TEXT)""")
            db.execute('CREATE INDEX IF NOT EXISTS itens_pedido ON itens(pedido,situacao)')
            if not db.execute('SELECT 1 FROM lotes LIMIT 1').fetchone():
                seed(db)
            yield db
    finally:
        db.close()


@app.post('/_simulador/lotes', status_code=201)
def new_batch():
    with database() as db:
        batch = seed(db)
    return response('Dois pedidos fictícios criados.',dict(lote=batch,pedidos=2,exames=3,codigosPedidos=[7000000+batch*10+i for i in range(2)]))


@app.get(PREFIX+'/pedidos-pendentes')
def pending(dataInicial: date | None=None, dataFinal: date | None=None, modalidade: str | None=None,
            pagina: int=Query(1,ge=1), limite: int=Query(50,ge=1,le=200)):
    if dataInicial and dataFinal and dataFinal<dataInicial:
        raise Failure(400,'dataFinal','A data final antecede a inicial.')
    clauses = ["i.situacao IN ('PENDENTE','ERRO')"]
    args = []
    for key, term in ((dataInicial,'p.dia>=?'),(dataFinal,'p.dia<=?'),(modalidade,'i.modalidade=?')):
        if key:
            clauses.append(term)
            args.append(str(key).upper())
    criteria = ' FROM pedidos p JOIN itens i ON i.pedido=p.pedido WHERE '+' AND '.join(clauses)
    with database() as db:
        total = db.execute('SELECT COUNT(DISTINCT p.pedido)'+criteria,args).fetchone()[0]
        ids = [r[0] for r in db.execute('SELECT DISTINCT p.pedido'+criteria+' ORDER BY p.pedido LIMIT ? OFFSET ?',
                                        (*args,limite,min((pagina-1)*limite,2**63-1)))]
        orders = {}
        if ids:
            inside = ','.join('?' for _ in ids)
            for row in db.execute('SELECT p.pedido,p.dados,i.dados'+criteria+f' AND p.pedido IN ({inside}) ORDER BY p.pedido,i.item',
                                  (*args,*ids)):
                if row[0] not in orders:
                    orders[row[0]] = dict(json.loads(row[1]),exames=[])
                orders[row[0]]['exames'].append(json.loads(row[2]))
    return response('Pedidos pendentes retornados com sucesso.',dict(pagina=pagina,limite=limite,totalRegistros=total,pedidos=list(orders.values())))


class Pedido(BaseModel):
    codigoPedido: PositiveInt
    codigoAtendimento: PositiveInt
    codigoPaciente: PositiveInt


class Item(BaseModel):
    codigoItemPedido: PositiveInt
    accessionNumber: Code
    codigoExame: int | None = None
    codigoExameDePara: str | None = None


class SyncItem(Item):
    statusSincronizacao: Literal['SINCRONIZADO','REJEITADO','ERRO']
    dataSincronizacao: datetime
    mensagem: str | None = None


class Sync(Pedido):
    exames: list[SyncItem] = Field(min_length=1)


def verify_order(db, payload):
    r = db.execute('SELECT dados FROM pedidos WHERE pedido=?',(payload.codigoPedido,)).fetchone()
    if not r:
        raise Failure(404,'codigoPedido','Pedido não localizado.')
    order = json.loads(r[0])
    for field, section in [('codigoPaciente','paciente'),('codigoAtendimento','atendimento')]:
        if getattr(payload,field) != order[section][field]:
            raise Failure(422,field,'Identificador incompatível com o pedido.')


def verify_item(db, pedido, data):
    if data.accessionNumber != str(data.codigoItemPedido):
        raise Failure(422,'accessionNumber','O accessionNumber deve corresponder ao codigoItemPedido.')
    r = db.execute('SELECT * FROM itens WHERE item=?',(data.codigoItemPedido,)).fetchone()
    if not r:
        raise Failure(404,'codigoItemPedido','Item não localizado.')
    if r['pedido'] != pedido:
        raise Failure(422,'codigoItemPedido','O exame informado não pertence ao pedido enviado.')
    original = json.loads(r['dados'])
    for key in ('codigoExame','codigoExameDePara'):
        if getattr(data,key) is not None and getattr(data,key) != original[key]:
            raise Failure(422,key,'Código de exame incompatível com o item.')
    return r


@app.post(PREFIX+'/exames-sincronizados')
def confirm(payload: Sync):
    with database() as db:
        verify_order(db,payload)
        if len({e.codigoItemPedido for e in payload.exames})!=len(payload.exames):
            raise Failure(409,'codigoItemPedido','Item repetido no lote.')
        for e in payload.exames:
            r = verify_item(db,payload.codigoPedido,e)
            if r['situacao'] in ('SINCRONIZADO','REJEITADO') and r['situacao']!=e.statusSincronizacao:
                raise Failure(409,'statusSincronizacao','O item já tem uma confirmação definitiva.')
            db.execute('UPDATE itens SET situacao=? WHERE item=?',(e.statusSincronizacao,e.codigoItemPedido))
    return response('Confirmação de sincronização recebida com sucesso.',dict(codigoPedido=payload.codigoPedido,
                    examesRecebidos=len(payload.exames),examesProcessados=len(payload.exames)))


class Executor(BaseModel,extra='allow'):
    codigoPrestador: PositiveInt


class Digitador(BaseModel,extra='allow'):
    codigoUsuario: Code


class Document(BaseModel):
    tipo: str
    conteudoBase64: str = Field(min_length=1)
    nomeArquivo: str | None = None
    mimeType: str | None = None


class Report(Pedido, Item):
    codigoLaudo: Code
    operacao: Literal['I','A','E']
    dataRealizacao: datetime
    prestadorExecutor: Executor
    usuarioDigitador: Digitador
    laudo: Document


@app.post(PREFIX+'/laudos')
def report(payload: Report):
    with database() as db:
        verify_order(db,payload)
        r = verify_item(db,payload.codigoPedido,payload)
        if r['situacao']!='SINCRONIZADO':
            raise Failure(409,'codigoItemPedido','Confirme a sincronização do exame antes de enviar o laudo.')
        if payload.operacao=='E':
            raise Failure(422,'operacao','Exclusão de laudo pendente de acordo com a ConnectBit.')
        if payload.laudo.tipo!='PDF_BASE64':
            raise Failure(422,'laudo.tipo','A homologação local utiliza PDF_BASE64.')
        try:
            pdf = base64.b64decode(payload.laudo.conteudoBase64,validate=True)
            if not pdf.startswith(b'%PDF-') or b'%%EOF' not in pdf[-1024:]:
                raise ValueError
        except ValueError:
            raise Failure(422,'laudo.conteudoBase64','Informe um PDF em Base64 válido.')
        signature = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
        if r['hash']!=signature:
            if payload.operacao=='I' and r['laudo'] is not None:
                raise Failure(409,'codigoLaudo','Já existe um laudo para este item.')
            if payload.operacao=='A' and r['laudo']!=payload.codigoLaudo:
                raise Failure(409,'codigoLaudo','Laudo a alterar não localizado neste item.')
            db.execute('UPDATE itens SET laudo=?,hash=? WHERE item=?',(payload.codigoLaudo,signature,payload.codigoItemPedido))
    return response('Laudo recebido com sucesso.',dict(codigoPedido=payload.codigoPedido,
        codigoItemPedido=payload.codigoItemPedido, accessionNumber=payload.accessionNumber,
        codigoLaudo=payload.codigoLaudo,status='LAUDO_RECEBIDO'))
