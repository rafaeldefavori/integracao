"""Consulta do legado AME na produção, usando a sessão do Cassetes."""
from contextlib import closing, contextmanager
from hashlib import sha256
import logging
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from .db import connection_string

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
audit = logging.getLogger("uvicorn.error")
origens = {1: "AME SBO", 2: "AME LIMEIRA"}
sem_numero = "NULLIF(LTRIM(RTRIM(iap_id_exame)), '') IS NULL"


@contextmanager
def leitura():
    import pyodbc
    with closing(pyodbc.connect(connection_string(), readonly=True, autocommit=True, timeout=8)) as cn:
        cn.timeout = 20
        c = cn.cursor()
        instancia, catalogo = c.execute("SELECT @@SERVERNAME,DB_NAME()").fetchone()
        if (instancia.upper(), catalogo.upper()) != ("SRV-SQL", "EXAMES"):
            raise RuntimeError("O piloto requer SRV-SQL / EXAMES.")
        yield c


def conferir_base():
    with leitura() as c:
        c.execute("""SELECT TOP(0) s.token_hash,s.expira_em,u.Id_Usuario,u.ativo,u.trocar_senha,u.P_supervisao_adm
            FROM dbo.CasseteSessao s JOIN dbo.T_Usuarios u ON u.Id_Usuario=s.operador""")
        ativos = dict(c.execute("""SELECT id_origem_int,UPPER(LTRIM(RTRIM(NOME_INTEGRACAO)))
            FROM dbo.t_config_integracoes WHERE ativo=1 AND id_origem_int IN (1,2)""").fetchall())
        if ativos != origens:
            raise RuntimeError("Confira os cadastros ativos do AME SBO (1) e Limeira (2).")
        c.execute("""SELECT TOP(0) id_origem_int,id_item_pedido,nm_paciente,dt_pedido,iap_id_exame,iap_status,
            iap_conferido,iap_entregue,iap_data_entrega,iap_data_sincronismo FROM dbo.t_pedidos_ame2""")
    print("Base EXAMES e origens AME verificadas.")


@app.middleware("http")
async def cabecalhos(request: Request, call_next):
    resposta = await call_next(request)
    resposta.headers["Cache-Control"] = "no-store"
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    resposta.headers["Referrer-Policy"] = "no-referrer"
    resposta.headers["X-Frame-Options"] = "DENY"
    return resposta


@app.get("/")
def pagina():
    return FileResponse(Path(__file__).with_name("static") / "piloto_ame.html")


@app.get("/pedidos")
def pedidos(request: Request, origem: int, busca: str = Query("", max_length=30), pagina: int = Query(1, ge=1, le=100000)):
    if origem not in origens:
        raise HTTPException(404, "Origem indisponível.")
    token = request.cookies.get("__Host-cassetes-session", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(401, "Entre no Cassetes e volte a esta página.")
    with leitura() as c:
        usuario = c.execute("""SELECT u.Id_Usuario,u.P_supervisao_adm FROM dbo.CasseteSessao s
            JOIN dbo.T_Usuarios u ON u.Id_Usuario=s.operador WHERE s.token_hash=?
            AND s.expira_em>SYSUTCDATETIME() AND u.ativo=1 AND ISNULL(u.trocar_senha,0)=0""",
            sha256(token.encode()).digest()).fetchone()
        if not usuario:
            raise HTTPException(401, "Entre no Cassetes e volte a esta página.")
        if not usuario[1]:
            raise HTTPException(403, "O piloto requer supervisão administrativa.")
        audit.info("Consulta AME usuario=%s origem=%d pagina=%d", usuario[0], origem, pagina)
        total, com = c.execute(f"""SELECT COUNT_BIG(*),COUNT_BIG(CASE WHEN {sem_numero} THEN NULL ELSE 1 END)
            FROM dbo.t_pedidos_ame2 WHERE id_origem_int=?""", origem).fetchone()
        args = [origem]
        condicao = ""
        busca = busca.strip()
        if busca:
            condicao = " AND (CONVERT(varchar(20),id_item_pedido)=? OR iap_id_exame=?)"
            args += [busca, busca.upper()]
        rows = c.execute("""WITH fila AS (SELECT id_item_pedido,nm_paciente,dt_pedido,iap_id_exame,iap_status,
            iap_conferido,iap_entregue,iap_data_entrega,iap_data_sincronismo,
            ROW_NUMBER() OVER(ORDER BY id_item_pedido DESC) AS linha
            FROM dbo.t_pedidos_ame2 WHERE id_origem_int=?""" + condicao + """)
            SELECT * FROM fila WHERE linha BETWEEN ? AND ? ORDER BY linha""",
            *args, (pagina-1)*40+1, pagina*40+1).fetchall()
        items = [dict(item=str(r.id_item_pedido), paciente=r.nm_paciente, pedido=r.dt_pedido,
                      importacao=r.iap_data_sincronismo, exame=(r.iap_id_exame or '').strip(),
                      situacao=r.iap_status or ("Entregue" if r.iap_entregue or r.iap_data_entrega else
                      "Reservado" if (r.iap_id_exame or '').strip() else "Conferido" if r.iap_conferido else "Em aberto"))
                 for r in rows[:40]]
    return dict(total=total, comExame=com, items=items, proxima=len(rows)>40)


if __name__ == "__main__":
    conferir_base()
