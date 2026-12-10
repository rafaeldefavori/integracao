"""Configuração e fila persistente de importação por origem Salutem."""
import re
import unicodedata
from datetime import timedelta
from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from . import agenda
from .db import ORIGENS_CADASTRADAS, access, ame_producao, conflict, origin_ok, records

Clock = Annotated[str,Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]


class Settings(BaseModel, extra="forbid"):
    origem: agenda.Id
    versao: int = Field(ge=0)
    ativo: bool
    intervalo: int | None = Field(default=None,ge=1,le=1440)
    horarios: list[Clock] = Field(max_length=1440)

    @model_validator(mode="after")
    def validate_times(self):
        if self.ativo and self.intervalo is None and not self.horarios:
            raise ValueError("Informe um intervalo ou horário fixo.")
        if len(self.horarios)!=len(set(self.horarios)):
            raise ValueError("Há horários repetidos.")
        return self


def queue_lock(c):
    n=c.execute("""DECLARE @n int; EXEC @n=sys.sp_getapplock @Resource='INTEGRADOR_IMPORTACAO_AGENDA',
        @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=5000; SELECT @n""").fetchone()[0]
    if n<0:
        conflict("A agenda está ocupada. Tente novamente.")


def next_fixed(now,times):
    return min((agenda.next_time(now,t) for t in times),default=None)


def store_settings(c,body,user,now):
    times=sorted(body.horarios)
    clocks=",".join(times)
    old=c.execute("SELECT versao FROM dbo.IntegradorImportacaoAgenda WHERE origem=?",body.origem).fetchone()
    if body.versao!=(old.versao if old else 0):
        conflict("A programação mudou. Atualize a agenda antes de editar.")
    cycle=now+timedelta(minutes=body.intervalo) if body.ativo and body.intervalo else None
    fixed=next_fixed(now,times) if body.ativo else None
    values=(body.ativo,body.intervalo,clocks,cycle,fixed,user,body.origem)
    if old:
        c.execute("""UPDATE dbo.IntegradorImportacaoAgenda SET ativo=?,intervalo=?,horarios=?,proximo_ciclo=?,
            proximo_fixo=?,responsavel=?,versao=versao+1 WHERE origem=?""",*values)
    else:
        c.execute("""INSERT dbo.IntegradorImportacaoAgenda(ativo,intervalo,horarios,proximo_ciclo,proximo_fixo,
            responsavel,origem,versao) VALUES(?,?,?,?,?,?,?,1)""",*values)
    c.execute("""INSERT dbo.IntegradorImportacaoAlteracao(origem,ativo,intervalo,horarios,usuario)
        VALUES(?,?,?,?,?)""",body.origem,body.ativo,body.intervalo,clocks,user)


def save(c,body,user):
    access(c,user,"agendar")
    origin_ok(c,body.origem,consulta=not body.ativo,unimed=True,tasy=True,sabin=True)
    queue_lock(c)
    store_settings(c,body,user,agenda.local_now())


def initial_schedules(c,now):
    queue_lock(c)
    origins=records(c.execute("SELECT id,nome FROM ("+ORIGENS_CADASTRADAS+") o WHERE situacao='salutem'"))
    for o in origins:
        name=unicodedata.normalize("NFKD",o["nome"]).encode("ascii","ignore").decode().upper()
        words=re.findall(r"[A-Z0-9]+",name)
        # Nomes usados no catálogo, sem fixar id_origem_int em uma unidade de processamento.
        city="".join(w for w in words if w not in {"AME","SALUTEM","DE"})
        if city not in {"LIMEIRA","SBO","SANTABARBARA","SANTABARBARADOESTE","STABARBARA","STABARBARADOESTE"}:
            continue
        if not c.execute("SELECT 1 FROM dbo.IntegradorImportacaoAgenda WHERE origem=?",o["id"]).fetchone():
            store_settings(c,Settings(origem=o["id"],versao=0,ativo=True,intervalo=5,horarios=[]),"SISTEMA",now)


def enqueue(c,origin,reason,actor,planned):
    queued=c.execute("SELECT id FROM dbo.IntegradorImportacaoExecucao WHERE origem=? AND fim IS NULL",origin).fetchone()
    if queued:
        return {"id":queued.id,"nova":False}
    key=c.execute("""INSERT dbo.IntegradorImportacaoExecucao(origem,motivo,solicitante,prevista)
        OUTPUT inserted.id VALUES(?,?,?,?)""",origin,reason,actor,planned).fetchone()[0]
    return {"id":key,"nova":True}


def run_now(c,origin,user):
    rights=access(c,user)
    if not rights["agendar"]:
        access(c,user,"operar")
    origin_ok(c,origin,unimed=True,tasy=True,sabin=True)
    queue_lock(c)
    return enqueue(c,origin,"AGORA",user,agenda.local_now())


def dispatch(c,now):
    queue_lock(c)
    due=c.execute("""SELECT origem,intervalo,horarios,proximo_ciclo,proximo_fixo FROM dbo.IntegradorImportacaoAgenda
        WHERE ativo=1 AND (proximo_ciclo<=? OR proximo_fixo<=?) """+
        ("AND origem IN (1,2) " if ame_producao() else "")+"ORDER BY origem",now,now).fetchall()
    for row in due:
        cycle,fixed=row.proximo_ciclo,row.proximo_fixo
        has_cycle=cycle is not None and cycle<=now
        has_fixed=fixed is not None and fixed<=now
        reason="FIXO+CICLO" if has_cycle and has_fixed else "FIXO" if has_fixed else "CICLO"
        enqueue(c,row.origem,reason,None,min(t for t in (fixed,cycle) if t and t<=now))
        if has_cycle:
            period=timedelta(minutes=row.intervalo)
            cycle+=((now-cycle)//period+1)*period
        if has_fixed:
            fixed=next_fixed(now,row.horarios.split(","))
        c.execute("UPDATE dbo.IntegradorImportacaoAgenda SET proximo_ciclo=?,proximo_fixo=? WHERE origem=?",
                  cycle,fixed,row.origem)


def overview(c):
    schedules=records(c.execute("""SELECT a.origem,a.ativo,a.intervalo,a.horarios,a.versao,
        a.proximo_ciclo,a.proximo_fixo,a.responsavel,ultima.inicio AS ultima
        FROM dbo.IntegradorImportacaoAgenda a OUTER APPLY (SELECT TOP(1) inicio FROM dbo.IntegradorImportacaoExecucao
        WHERE origem=a.origem AND inicio IS NOT NULL ORDER BY id DESC) ultima """+
        ("WHERE a.origem IN (1,2) " if ame_producao() else "")+"ORDER BY a.origem"))
    history=records(c.execute("""SELECT TOP(50) id,origem,motivo,solicitante,prevista,inicio,fim,
        novos,existentes,rejeitados,erro FROM dbo.IntegradorImportacaoExecucao """+
        ("WHERE origem IN (1,2) " if ame_producao() else "")+"ORDER BY id DESC"))
    return {"origens":schedules,"execucoes":history}
