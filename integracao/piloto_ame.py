"""Consulta do legado AME na produção com acesso próprio da Central de Integrações."""
from contextlib import asynccontextmanager, closing, contextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from . import piloto_sessao as sessao
from .acesso import Login, verificar_credencial
from .db import access, connection_string
from .requisicao import same_site


@asynccontextmanager
async def lifespan(app):
    sessao.inicializar()
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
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
        c.execute("""SELECT TOP(0) Id_Usuario,Senha_Usuario,ativo,trocar_senha,p_reserva_exame,
            P_supervisao_adm,P_Administracao_Usuarios,P_Emissao_Laudos,p_integracao_gerenciamento FROM dbo.T_Usuarios""")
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


@app.get("/iap.png")
def marca():
    return FileResponse(Path(__file__).with_name("static") / "iap.png")


@app.post("/login")
def entrar(body: Login, request: Request, response: Response):
    same_site(request)
    conta = body.user.strip()
    ip = request.headers.get("x-real-ip") or request.client.host
    try:
        sessao.registrar_tentativa(conta, ip)
        with leitura() as c:
            usuario = verificar_credencial(c, conta, body.password)
            if not usuario:
                raise HTTPException(401, "Usuário ou senha inválidos.")
            if usuario[1]:
                raise HTTPException(403, "Solicite a troca da senha ao administrador.")
            access(c, usuario[0])
    except HTTPException as exc:
        audit.info("Login AME recusado usuario=%r status=%d", conta, exc.status_code)
        raise
    token = sessao.iniciar(usuario[0], request.cookies.get(sessao.COOKIE, ""), ip)
    response.set_cookie(sessao.COOKIE, token, secure=True, httponly=True, samesite="strict",
                        path=sessao.CAMINHO, max_age=sessao.DURACAO)
    audit.info("Login AME usuario=%r", usuario[0])
    return {"authenticated": True}


@app.post("/logout")
def sair(request: Request, response: Response):
    same_site(request)
    token = request.cookies.get(sessao.COOKIE, "")
    usuario = sessao.identificar(token)
    sessao.encerrar(token)
    response.delete_cookie(sessao.COOKIE, path=sessao.CAMINHO, secure=True, httponly=True, samesite="strict")
    if usuario:
        audit.info("Logout AME usuario=%r", usuario)
    return {"saiu": True}


@app.get("/pedidos")
def pedidos(request: Request, origem: int, busca: str = Query("", max_length=30), pagina: int = Query(1, ge=1, le=100000)):
    if origem not in origens:
        raise HTTPException(404, "Origem indisponível.")
    usuario = sessao.identificar(request.cookies.get(sessao.COOKIE, ""))
    if usuario is None:
        raise HTTPException(401, "Entre na Central de Integrações.")
    with leitura() as c:
        access(c, usuario)
        audit.info("Consulta AME usuario=%r origem=%d pagina=%d", usuario, origem, pagina)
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
