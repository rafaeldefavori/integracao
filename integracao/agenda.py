"""Agenda diária de devolução de laudos da homologação."""
from datetime import datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from .db import access, conflict, origin_ok, records

Id = Annotated[int, Field(gt=0,le=2147483647)]
SAO_PAULO = ZoneInfo("America/Sao_Paulo")


class Schedule(BaseModel, extra="forbid"):
    id: Id | None = None
    versao: Id | None = None
    tasyModo: Literal["unitario","concatenado"]="unitario"
    horario: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    origens: list[Id] = Field(min_length=1,max_length=500)
    unimedReal: bool = False
    ativo: bool
    cenario: Literal["positivo","negativo"]

    @model_validator(mode="after")
    def check_keys(self):
        if (self.id is None) != (self.versao is None) or len(set(self.origens))!=len(self.origens):
            raise ValueError("Confira as integrações e a versão do horário.")
        return self


def local_now():
    # Datas prevista e próxima são horários de parede de São Paulo no SQL.
    return datetime.now(SAO_PAULO).replace(tzinfo=None)


def next_time(now,clock):
    today = datetime.combine(now.date(),time.fromisoformat(clock))
    return today if today>now else today+timedelta(days=1)


def save(c,body,user,now):
    access(c,user,"agendar")
    retained=set()
    if body.id is not None and not body.ativo:
        retained={r[0] for r in c.execute("SELECT origem FROM dbo.IntegradorAgendaOrigem WHERE agenda=?",body.id)}
    for origin in set(body.origens)-retained:
        origin_ok(c,origin,unimed=True,tasy=True,sabin=True)
    # Serializa as alterações do cadastro e protege a unicidade inclusive na primeira inclusão.
    other = c.execute("""SELECT id FROM dbo.IntegradorAgendaEnvio WITH (UPDLOCK,HOLDLOCK)
        WHERE horario=?""",body.horario).fetchone()
    if other and other.id!=body.id:
        conflict("Este horário já existe. Edite as integrações do horário cadastrado.")
    when = next_time(now,body.horario) if body.ativo else None
    if body.id is None:
        key = c.execute("""INSERT dbo.IntegradorAgendaEnvio(horario,ativo,cenario,proxima,responsavel)
            OUTPUT inserted.id VALUES(?,?,?,?,?)""",body.horario,body.ativo,body.cenario,when,user).fetchone()[0]
    else:
        key=body.id
        changed=c.execute("""UPDATE dbo.IntegradorAgendaEnvio SET horario=?,ativo=?,cenario=?,proxima=?,
            responsavel=?,versao=versao+1 OUTPUT inserted.id WHERE id=? AND versao=?""",
            body.horario,body.ativo,body.cenario,when,user,key,body.versao).fetchone()
        if not changed:
            conflict("Outro usuário alterou o horário. Atualize a agenda.")
        c.execute("DELETE dbo.IntegradorAgendaOrigem WHERE agenda=?",key)
    c.execute("UPDATE dbo.IntegradorAgendaEnvio SET tasy_modo=?,unimed_real=? WHERE id=?",body.tasyModo,body.unimedReal,key)
    c.executemany("INSERT dbo.IntegradorAgendaOrigem(agenda,origem) VALUES(?,?)",
                  [(key,origin) for origin in body.origens])
    c.execute("""INSERT dbo.IntegradorAgendaAlteracao(agenda,horario,ativo,cenario,origens,usuario,tasy_modo,unimed_real)
        VALUES(?,?,?,?,?,?,?,?)""",key,body.horario,body.ativo,body.cenario,",".join(map(str,sorted(body.origens))),user,body.tasyModo,body.unimedReal)
    return {"id":key}


def overview(c):
    schedules=records(c.execute("""SELECT id,horario,ativo,cenario,proxima,responsavel,versao,unimed_real AS unimedReal,tasy_modo AS tasyModo
        FROM dbo.IntegradorAgendaEnvio ORDER BY horario"""))
    by_id={s["id"]:s for s in schedules}
    for s in schedules:
        s["origens"]=[]
    for key,origin in c.execute("SELECT agenda,origem FROM dbo.IntegradorAgendaOrigem ORDER BY agenda,origem"):
        if key in by_id:
            by_id[key]["origens"].append(origin)
    runs=records(c.execute("""WITH recentes AS (
        SELECT TOP(50) id,prevista,origem,cenario,preparada,encerrada,erro,responsavel
        FROM dbo.IntegradorAgendaExecucao ORDER BY id DESC)
        SELECT r.*,n.total,n.aceites,n.falhas,n.ignorados FROM recentes r
        CROSS APPLY (SELECT COUNT(*) AS total,COUNT(CASE WHEN estado='ENVIADO' THEN 1 END) AS aceites,
            COUNT(CASE WHEN estado='FALHA' THEN 1 END) AS falhas,
            COUNT(CASE WHEN estado='IGNORADO' THEN 1 END) AS ignorados
            FROM dbo.IntegradorAgendaItem WHERE execucao=r.id) n ORDER BY r.id DESC"""))
    return {"horarios":schedules,"execucoes":runs}
