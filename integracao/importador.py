"""Leitura do Salutem e importação para EXAMES2026 na homologação."""
from contextlib import contextmanager
import logging
import os
import signal
from datetime import date, datetime
from threading import Event

from fastapi import HTTPException

from .rastreio import registrar
from . import agenda, agenda_importacao, paciente_importacao, unimed, tasy
from .db import ame_producao, origin_ok, transaction

# Mesmas colunas do SalutemWorkflowRepository.ImportAsync do IAP Web.
FIELDS=("dt_pedido","nm_paciente","cpf","sexo","dt_nascimento","procedencia","nm_medico","crm_medico",
        "id_exame","exame","prontuario","id_item_pedido","observacao_pedido","material_biologico",
        "importado","celular","nm_social","id_iap","especialidade","convenio")
REQUIRED={"id_item_pedido","nm_paciente","dt_pedido"}
PENDING="status NOT IN ('LAUDADO','CANCELADO','EXCLUIDO')"
BATCH=250


class ImportProblem(Exception):
    """Mensagem operacional, sem valores clínicos ou segredos."""


def sql_fields(c):
    names={r[0].lower() for r in c.execute("SELECT name FROM sys.columns WHERE object_id=OBJECT_ID('dbo.t_pedidos_ame2')")}
    if not REQUIRED.union({"id_origem_int","iap_data_sincronismo"}).issubset(names):
        raise ImportProblem("Confira os campos obrigatórios de t_pedidos_ame2.")
    indexes={}
    for idx,col,predicate in c.execute("""SELECT i.index_id,COL_NAME(k.object_id,k.column_id),i.filter_definition
        FROM sys.indexes i JOIN sys.index_columns k ON i.object_id=k.object_id AND i.index_id=k.index_id
        WHERE i.object_id=OBJECT_ID('dbo.t_pedidos_ame2') AND i.is_unique=1 AND i.is_disabled=0
        AND i.is_hypothetical=0 AND k.key_ordinal>0"""):
        columns,condition=indexes.setdefault(idx,(set(),predicate))
        columns.add(col.lower())
    for columns,condition in indexes.values():
        filt=(condition or "").lower().translate(str.maketrans("",""," []()\r\n\t"))
        if columns in ({"id_item_pedido"},{"id_item_pedido","id_origem_int"}) and filt in (
                "", "id_item_pedidoisnotnull","id_origem_intisnotnullandid_item_pedidoisnotnull",
                "id_item_pedidoisnotnullandid_origem_intisnotnull"):
            return names
    raise ImportProblem("Confira o índice UNIQUE de origem e item usado na importação manual do IAP Web.")


def convert(key,value):
    if value is None:
        return None
    if isinstance(value,str) and len(value)>8000:
        raise ValueError()
    if key in {"dt_pedido","dt_nascimento"}:
        if isinstance(value,datetime):
            return value.date()
        return value if isinstance(value,date) else datetime.fromisoformat(str(value)).date()
    if key in {"id_exame","prontuario","id_item_pedido","material_biologico","id_iap"}:
        n=int(str(value).strip())
        if not -(2**63)<=n<2**63:
            raise ValueError()
        return n
    if key=="importado":
        return str(value).lower() in ("1","true")
    return str(value)


def already_present(c,origin,ids):
    params=",".join("?" for _ in ids)
    rows=c.execute("SELECT id_item_pedido FROM dbo.t_pedidos_ame2 WITH (HOLDLOCK) WHERE id_origem_int=? "
                   +"AND id_item_pedido IN ("+params+")",origin,*ids)
    return {r[0] for r in rows}


def lock_import(c,origin):
    lock=c.execute("""DECLARE @n int; EXEC @n=sys.sp_getapplock @Resource=?,@LockMode='Exclusive',
        @LockOwner='Transaction',@LockTimeout=15000; SELECT @n""","SALUTEM_IMPORT_"+str(origin)).fetchval()
    if lock<0:
        raise ImportProblem("Origem ocupada por outra importação. Tente novamente.")


def insert_salutem(c,origin,key,cols,values,settings,user):
    columns=",".join("["+col+"]" for col in cols)
    markers=",".join("?" for _ in cols)
    c.execute(f"INSERT dbo.t_pedidos_ame2 ({columns},id_origem_int,iap_data_sincronismo) "
              f"VALUES ({markers},?,SYSUTCDATETIME())",*values,origin)
    registrar(c,origin,key,key)
    paciente_importacao.salutem(c,origin,key,dict(zip(cols,values)),settings,user)


def record_batch(run,ids,cols,source,forced_error=None):
    import pyodbc
    try:
        with transaction() as c:
            origin_ok(c,run.origem)
            lock_import(c,run.origem)
            existing=already_present(c,run.origem,ids)
            settings=paciente_importacao.policy(c,run.origem)
            added=failed=0
            for key in ids:
                if key in existing:
                    continue
                rows=source.get(key,[])
                problem=forced_error
                if not problem and len(rows)!=1:
                    problem="Item ausente ou duplicado na view do Salutem."
                if not problem:
                    try:
                        values=[convert(col,val) for col,val in zip(cols,rows[0])]
                    except (ValueError,OverflowError,TypeError):
                        problem="Campo com formato ou tamanho incompatível."
                if problem:
                    failed+=1
                else:
                    insert_salutem(c,run.origem,key,cols,values,settings,run.solicitante or "SISTEMA")
                    added+=1
                c.execute("INSERT dbo.IntegradorImportacaoItem(execucao,item,erro) VALUES(?,?,?)",run.id,key,problem)
            c.execute("""UPDATE dbo.IntegradorImportacaoExecucao SET ultimo_item=?,novos=novos+?,
                existentes=existentes+?,rejeitados=rejeitados+? WHERE id=?""",ids[-1],added,len(existing),failed,run.id)
    except (pyodbc.DataError,pyodbc.IntegrityError):
        # Um dado inválido não impede os demais. O rollback também reverte o cursor e os contadores.
        if forced_error:
            raise
        if len(ids)==1:
            record_batch(run,ids,cols,source,"Registro recusado pelas regras de t_pedidos_ame2.")
        else:
            mid=len(ids)//2
            record_batch(run,ids[:mid],cols,source)
            record_batch(run,ids[mid:],cols,source)


def import_unimed(run,cfg):
    after=run.ultimo_item
    with unimed.mysql_reader(cfg) as cur:
        marker=unimed.legacy_source(cfg,run.origem)
        cur.execute("SELECT MAX(id) FROM receipts")
        ceiling=cur.fetchone()[0] or 0
        while after<ceiling:
            cur.execute("SELECT id FROM receipts WHERE id>%s AND id<=%s ORDER BY id LIMIT %s",(after,ceiling,BATCH))
            ids=[r[0] for r in cur.fetchall()]
            if not ids:
                break
            slots=",".join("?" for _ in ids)
            with transaction() as c:
                unimed.check_origin(c,run.origem,write=True)
                present={r[0] for r in c.execute(f"SELECT pedido FROM dbo.IntegradorPedido WHERE origem=? AND pedido IN ({slots})",
                                                 run.origem,*ids)}
            missing=[key for key in ids if key not in present]
            payloads={}
            if missing:
                params=",".join("%s" for _ in missing)
                cur.execute(f"SELECT id,received_at,CAST(payload AS CHAR CHARACTER SET utf8mb4) FROM receipts WHERE id IN ({params})",missing)
                payloads={key:(received,raw) for key,received,raw in cur.fetchall()}
            skipped=0
            for key in ids:
                if key in present:
                    skipped+=1
                    continue
                try:
                    with transaction() as c:
                        unimed.check_origin(c,run.origem,write=True)
                        if key not in payloads:
                            raise HTTPException(409,"Recebimento removido da origem durante a importação.")
                        result=unimed.persist(c,run.origem,key,run.solicitante or "SISTEMA",marker,*payloads[key])
                        if result["novo"]:
                            c.execute("INSERT dbo.IntegradorImportacaoItem(execucao,item) VALUES(?,?)",run.id,key)
                        c.execute("""UPDATE dbo.IntegradorImportacaoExecucao SET novos=novos+?,existentes=existentes+?,
                                  ultimo_item=? WHERE id=?""",int(result["novo"]),skipped+int(not result["novo"]),key,run.id)
                except HTTPException as error:
                    if error.status_code!=409:
                        raise
                    with transaction() as c:
                        unimed.check_origin(c,run.origem,write=True)
                        c.execute("INSERT dbo.IntegradorImportacaoItem(execucao,item,erro) VALUES(?,?,?)",run.id,key,error.detail[:240])
                        c.execute("""UPDATE dbo.IntegradorImportacaoExecucao SET rejeitados=rejeitados+1,existentes=existentes+?,
                                  ultimo_item=? WHERE id=?""",skipped,key,run.id)
                skipped=0
            after=ids[-1]
            if skipped:
                with transaction() as c:
                    c.execute("UPDATE dbo.IntegradorImportacaoExecucao SET existentes=existentes+?,ultimo_item=? WHERE id=?",
                              skipped,after,run.id)


@contextmanager
def salutem_source(origin,leitura=False):
    import psycopg
    if not leitura and os.getenv("Integracoes__PermitirOperacoesSalutem","false").lower() not in ("true","1"):
        raise ImportProblem("Importação desabilitada na configuração de homologação do IAP Web.")
    with transaction() as c:
        origin_ok(c,origin)
        dest=sql_fields(c)
        config=c.execute("""SELECT BANCO_IP,BANCO_porta,BANCO_database,BANCO_user,BANCO_senha
            FROM dbo.t_config_integracoes WHERE id_origem_int=?""",origin).fetchone()
    if not config or not all(config[i] for i in (0,2,3,4)):
        raise ImportProblem("Configuração PostgreSQL incompleta em t_config_integracoes.")
    with psycopg.connect(host=str(config[0]).strip(),port=config[1] or 5432,dbname=str(config[2]).strip(),
                         user=str(config[3]).strip(),password=config[4],connect_timeout=8,sslmode="prefer",
                         options="-c default_transaction_read_only=on -c statement_timeout=45000") as pg:
        pg.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        meta=pg.execute("SELECT * FROM public.vw_patologia LIMIT 0").description
        available={field.name for field in meta}
        cols=[col for col in FIELDS if col in available and col in dest]
        if not REQUIRED.issubset(cols) or "status" not in available:
            raise ImportProblem("Confira os campos obrigatórios em public.vw_patologia.")
        yield pg,cols


def read_selected(pg,cols,ids):
    source={}
    if ids:
        result=pg.execute("SELECT "+",".join(cols)+" FROM public.vw_patologia WHERE "+PENDING+
                          " AND id_item_pedido=ANY(%s)",(ids,))
        column=cols.index("id_item_pedido")
        for row in result:
            source.setdefault(row[column],[]).append(row)
    return source


def manual_import(c,origin,ids,user):
    try:
        with salutem_source(origin) as (pg,cols):
            source=read_selected(pg,cols,ids)
        if any(len(source.get(key,[]))!=1 for key in ids):
            raise ImportProblem("Pedido ausente, concluído ou duplicado no Salutem. Atualize a lista.")
        lock_import(c,origin)
        existing=already_present(c,origin,ids)
        settings=paciente_importacao.policy(c,origin)
        for key in sorted(set(ids)-existing):
            values=[convert(col,val) for col,val in zip(cols,source[key][0])]
            insert_salutem(c,origin,key,cols,values,settings,user)
    except ImportProblem as exc:
        raise HTTPException(409,str(exc)) from exc
    except (ValueError,TypeError,OverflowError) as exc:
        raise HTTPException(422,"Há um campo incompatível no pedido do Salutem.") from exc
    return {"importados":len(ids)-len(existing),"jaExistiam":len(existing)}


def import_orders(run):
    with transaction() as c:
        system=origin_ok(c,run.origem,unimed=True,tasy=True,sabin=True)
        cfg=unimed.config(c,run.origem) if system=="unimed" else None
    if system=="sabin":
        from . import sabin
        with sabin.simulator_client() as client:
            while True:
                result=sabin.import_pending(client,run.origem,run.solicitante or 'SISTEMA',run.id)
                if not result['restantes']:
                    return
                if not result['sincronizados']:
                    raise ImportProblem('A lista de pendentes não avançou no simulador.')
    if system=="tasy":
        return tasy.import_run(run)
    if system=="unimed":
        return import_unimed(run,cfg)
    with salutem_source(run.origem) as (pg,cols):
        # Cada consulta percorre os itens pendentes independentemente da data do pedido.
        with pg.cursor(name="itens_pendentes") as cursor:
            cursor.execute("SELECT DISTINCT id_item_pedido FROM public.vw_patologia WHERE "+PENDING+
                           " AND id_item_pedido>%s ORDER BY id_item_pedido",(run.ultimo_item,))
            while batch:=cursor.fetchmany(BATCH):
                ids=[r[0] for r in batch]
                with transaction() as c:
                    existing=already_present(c,run.origem,ids)
                missing=[key for key in ids if key not in existing]
                source=read_selected(pg,cols,missing)
                record_batch(run,ids,cols,source)


def tick(now=None):
    with transaction() as guard:
        lock=guard.execute("""DECLARE @n int; EXEC @n=sys.sp_getapplock @Resource='INTEGRADOR_IMPORTACAO_WORKER',
            @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=0; SELECT @n""").fetchone()[0]
        if lock<0:
            return False
        with transaction() as c:
            agenda_importacao.dispatch(c,now or agenda.local_now())
            run=c.execute("""SELECT TOP(1) id,origem,ultimo_item,solicitante FROM dbo.IntegradorImportacaoExecucao
                WHERE fim IS NULL """+("AND origem IN (1,2) " if ame_producao() else "")+"ORDER BY id").fetchone()
            if not run:
                return False
            c.execute("UPDATE dbo.IntegradorImportacaoExecucao SET inicio=ISNULL(inicio,SYSUTCDATETIME()) WHERE id=?",run.id)
        error=None
        try:
            import_orders(run)
        except ImportProblem as exc:
            error=str(exc)
        except HTTPException as exc:
            error=exc.detail
        except Exception as exc:
            logging.error("Falha na importação %s, origem %s (%s)",run.id,run.origem,type(exc).__name__)
            error="Falha ao consultar a origem ou gravar na homologação. Confira a conexão e o esquema da origem."
        with transaction() as c:
            c.execute("UPDATE dbo.IntegradorImportacaoExecucao SET fim=COALESCE(fim,SYSUTCDATETIME()),erro=? WHERE id=?",error,run.id)
        return True


def main():
    stop=Event()
    for sig in (signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,lambda *_:stop.set())
    while not stop.is_set():
        try:
            busy=tick()
        except Exception as error:
            logging.error("Agendador de importação indisponível (%s)",type(error).__name__)
            busy=False
        if not busy:
            stop.wait(10)


if __name__=="__main__":
    main()
