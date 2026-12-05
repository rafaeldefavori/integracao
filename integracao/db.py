import os
import re
from contextlib import contextmanager
from functools import lru_cache

from fastapi import HTTPException


def conflict(message):
    raise HTTPException(409, message)


@lru_cache
def connection_string():
    if os.getenv("INTEGRACAO_ODBC"):
        return os.environ["INTEGRACAO_ODBC"]
    raw = os.environ.get("SQLSERVER_CONNECTION_STRING", "").strip()
    keys = {"server": "Server", "data source": "Server", "database": "Database",
            "initial catalog": "Database", "user id": "UID", "uid": "UID", "pwd": "PWD",
            "password": "PWD", "encrypt": "Encrypt", "trustservercertificate": "TrustServerCertificate",
            "trust server certificate": "TrustServerCertificate"}
    options = {"Driver": "ODBC Driver 18 for SQL Server"}
    pattern = re.compile(r"""\s*([^=;]+)=\s*(?:"((?:[^"]|"")*)"|'((?:[^']|'')*)'|([^;]*))\s*(?:;|$)""")
    pos = 0
    while pos < len(raw):
        match = pattern.match(raw, pos)
        if not match:
            raise RuntimeError("Configure INTEGRACAO_ODBC.")
        key, double, single, plain = match.groups()
        pos = match.end()
        opt = keys.get(key.strip().lower())
        if opt:
            val = double.replace('""', '"') if double is not None else single.replace("''", "'") if single is not None else plain.strip()
            if opt in ("Encrypt", "TrustServerCertificate"):
                val = {"true": "yes", "false": "no"}.get(val.lower(), val)
            options[opt] = val
    if not all(options.get(k) for k in ("Server", "Database", "UID", "PWD")):
        raise RuntimeError("Configure a conexão SQL de homologação.")
    return ";".join(k + "={" + v.replace("}", "}}") + "}" for k, v in options.items())


@contextmanager
def transaction():
    import pyodbc
    cn = pyodbc.connect(connection_string(), timeout=8, autocommit=False)
    try:
        cn.timeout = 45
        c = cn.cursor()
        c.execute("SET XACT_ABORT ON; SET NOCOUNT ON; SET LOCK_TIMEOUT 15000; SELECT DB_NAME()")
        if c.fetchone()[0].upper() != "EXAMES2026":
            raise RuntimeError("Configure o catálogo de homologação EXAMES2026.")
        yield c
        cn.commit()
    except BaseException:
        cn.rollback()
        raise
    finally:
        cn.close()


def records(cur):
    names = [column[0] for column in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def one(cur, message):
    row = cur.fetchone()
    if row is None:
        conflict(message)
    return row


def lock_source(c, origin):
    # Mesma trava usada pela procedure de reserva legada.
    row = c.execute("""DECLARE @r int;
        EXEC @r=sys.sp_getapplock @Resource=?, @LockMode='Exclusive',
             @LockOwner='Transaction', @LockTimeout=15000; SELECT @r""",
        "SALUTEM_RESERVA_" + str(origin)).fetchone()
    if row[0] < 0:
        conflict("A origem está ocupada. Atualize e tente novamente.")


def access(c, user, mode="ler"):
    row = c.execute("""SELECT p_reserva_exame,P_supervisao_adm,P_Administracao_Usuarios,
        P_Emissao_Laudos,p_integracao_gerenciamento FROM dbo.T_Usuarios
        WHERE Id_Usuario=? AND ativo=1 AND ISNULL(trocar_senha,0)=0""", user).fetchone()
    if row:
        reserve, supervise, admin, reports, manager = row
        operate = bool(reserve or supervise or admin)
        rights = {"ler": bool(operate or reports or manager), "operar": operate,
                  "cancelar": bool(supervise or admin or manager)}
        if rights[mode]:
            return rights
    raise HTTPException(403, "Usuário sem permissão para esta operação.")


ORIGENS = """SELECT id_origem_int AS id, NOME_INTEGRACAO AS nome FROM dbo.t_config_integracoes
    WHERE ISNULL(ativo,1)=1 AND (UPPER(LTRIM(RTRIM(NOME_SISTEMA))) LIKE N'%SALUTEM%'
    OR UPPER(NOME_INTEGRACAO) LIKE N'%SALUTEM%'
    OR (NULLIF(LTRIM(RTRIM(NOME_SISTEMA)),N'') IS NULL AND (UPPER(LTRIM(NOME_INTEGRACAO)) LIKE N'AME[^A-Z]%' OR UPPER(LTRIM(RTRIM(NOME_INTEGRACAO)))=N'AME')))"""


def origin_ok(c, origin):
    if not c.execute("SELECT 1 FROM (" + ORIGENS + ") o WHERE id=?", origin).fetchone():
        raise HTTPException(404, "Origem Salutem indisponível.")


def unit_ok(c, unit):
    one(c.execute("SELECT no_unidade FROM dbo.t_unidades_iap WITH (HOLDLOCK) WHERE no_unidade=?", unit),
        "Selecione uma unidade IAP válida.")


def event(c, origin, item, exam, action, unit, user, reason=None):
    c.execute("""INSERT dbo.IntegradorEvento(origem,item,exame,operacao,unidade,usuario,motivo)
                 VALUES(?,?,?,?,?,?,?)""", origin, item, exam, action, unit, user, reason)
