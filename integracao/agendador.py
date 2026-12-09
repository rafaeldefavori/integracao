"""Worker de homologação. Processa os envios de laudos por origem."""
import logging
import signal
from datetime import timedelta
from threading import Event
from types import SimpleNamespace

from fastapi import HTTPException

from . import agenda, laudos
from .db import mode, access, origin_ok, queue_table, transaction


def enqueue_due(c,now):
    due=c.execute("""SELECT id,horario FROM dbo.IntegradorAgendaEnvio WITH (UPDLOCK)
        WHERE ativo=1 AND proxima<=? ORDER BY proxima,id""",now).fetchall()
    for slot in due:
        following=agenda.next_time(now,slot.horario)
        # Após uma parada longa, uma execução recupera a fila atual por horário.
        planned=following-timedelta(days=1)
        c.execute("""INSERT dbo.IntegradorAgendaExecucao(agenda,prevista,origem,responsavel,cenario,tasy_modo,unimed_real)
            SELECT a.id,?,o.origem,a.responsavel,a.cenario,a.tasy_modo,a.unimed_real FROM dbo.IntegradorAgendaEnvio a
            JOIN dbo.IntegradorAgendaOrigem o ON o.agenda=a.id WHERE a.id=?
            AND NOT EXISTS (SELECT 1 FROM dbo.IntegradorAgendaExecucao r
                WHERE r.agenda=a.id AND r.prevista=? AND r.origem=o.origem)""",planned,slot.id,planned)
        c.execute("UPDATE dbo.IntegradorAgendaEnvio SET proxima=? WHERE id=?",following,slot.id)


def prepare(c,run):
    try:
        access(c,run.responsavel,"agendar")
        situation=origin_ok(c,run.origem,unimed=True,tasy=True,sabin=True)
    except HTTPException as error:
        c.execute("UPDATE dbo.IntegradorAgendaExecucao SET erro=?,encerrada=SYSUTCDATETIME() WHERE id=?",
                  error.detail,run.id)
        return
    if situation=="unimed" and not run.unimed_real:
        c.execute("UPDATE dbo.IntegradorAgendaExecucao SET erro=?,encerrada=SYSUTCDATETIME() WHERE id=?",
                  "Envio real da Unimed desabilitado neste horário.",run.id)
        return
    mv=mode(situation)
    ready=laudos.ready_to_send(mv)
    if situation=="tasy" and getattr(run,"tasy_modo","unitario")=="concatenado":
        ready+=" AND (SELECT COUNT(*) FROM dbo.IntegradorFilaTasy g WHERE g.id_origem_int=p.id_origem_int AND g.sequencia_id=p.sequencia_id)="+(
            "(SELECT COUNT(*) FROM dbo.IntegradorFilaTasy member "+laudos.patient_joins("tasy").replace("p.","member.")+
            " WHERE member.id_origem_int=p.id_origem_int AND member.sequencia_id=p.sequencia_id AND "+
            laudos.ready_to_send("tasy").replace("p.","member.")+")")
    c.execute(f"""INSERT dbo.IntegradorAgendaItem(execucao,item,exame)
        SELECT ?,p.id_item_pedido,p.iap_id_exame FROM {queue_table(situation)} p """
        +laudos.patient_joins(mv)+" WHERE p.id_origem_int=? AND "+ready,run.id,run.origem)
    c.execute("UPDATE dbo.IntegradorAgendaExecucao SET preparada=1 WHERE id=?",run.id)


def tick(now=None):
    # O applock fica em uma conexão sem travas clínicas. A fila e cada baixa têm transações separadas.
    with transaction() as guard:
        lock=guard.execute("""DECLARE @n int; EXEC @n=sys.sp_getapplock
            @Resource='INTEGRADOR_AGENDA_ENVIO', @LockMode='Exclusive', @LockOwner='Transaction',
            @LockTimeout=0; SELECT @n""").fetchone()[0]
        if lock<0:
            return False
        with transaction() as c:
            enqueue_due(c,now or agenda.local_now())
            run=c.execute("""SELECT TOP(1) id,origem,cenario,responsavel,preparada,tasy_modo,unimed_real
                FROM dbo.IntegradorAgendaExecucao WHERE encerrada IS NULL ORDER BY id""").fetchone()
        if not run:
            return False
        if not run.preparada:
            try:
                with transaction() as c:
                    prepare(c,run)
            except Exception as error:
                logging.error("Falha ao consultar a fila da execução %s (%s)",run.id,type(error).__name__)
                with transaction() as c:
                    c.execute("""UPDATE dbo.IntegradorAgendaExecucao SET encerrada=SYSUTCDATETIME(),
                        erro=N'Falha ao consultar os pedidos. Verifique a origem e o banco de homologação.' WHERE id=?""",run.id)
            return True
        with transaction() as c:
            row=c.execute("""SELECT TOP(1) item,exame FROM dbo.IntegradorAgendaItem
                WHERE execucao=? AND estado IS NULL ORDER BY item""",run.id).fetchone()
            if not row:
                c.execute("UPDATE dbo.IntegradorAgendaExecucao SET encerrada=SYSUTCDATETIME() WHERE id=?",run.id)
                return True
        body=SimpleNamespace(origem=run.origem,item=row.item,exame=row.exame.strip(),cenario=run.cenario)
        try:
            with transaction() as c:
                system=origin_ok(c,run.origem,unimed=True,tasy=True,sabin=True)
            if system=="unimed" and run.unimed_real:
                laudos.send_unimed(body,run.responsavel,run=run.id)
            elif system=="unimed":
                raise HTTPException(409,"Envio real da Unimed desabilitado neste horário.")
            elif system=="tasy" and run.tasy_modo=="concatenado":
                laudos.simulate_tasy_group(body,run.responsavel,run=run.id)
            else:
                laudos.simulate(body,run.responsavel,run=run.id)
        except HTTPException as error:
            state="IGNORADO" if error.status_code==409 else "FALHA"
            with transaction() as c:
                laudos.complete_scheduled_item(c,run.id,body,state,error.detail)
        except Exception as error:
            logging.error("Falha ao processar a execução %s (%s)",run.id,type(error).__name__)
            with transaction() as c:
                laudos.complete_scheduled_item(c,run.id,body,"FALHA","Falha no processamento local. Confira a próxima tentativa.")
        return True


def main():
    stop=Event()
    for sig in (signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,lambda *_:stop.set())
    while not stop.is_set():
        try:
            busy=tick()
        except Exception as error:
            logging.error("Agendador indisponível (%s)",type(error).__name__)
            busy=False
        if not busy:
            stop.wait(10)


if __name__=="__main__":
    main()
