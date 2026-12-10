import os
import re
from contextlib import contextmanager
from functools import lru_cache

from fastapi import HTTPException


def conflict(message):
    raise HTTPException(409, message)


def ame_producao():
    return os.getenv("INTEGRACAO_PERFIL") == "ame-producao"


def validar_destino_ame(c):
    instancia, banco = c.execute("SELECT @@SERVERNAME,DB_NAME()").fetchone()
    if (instancia.upper(), banco.upper()) != ("SRV-SQL", "EXAMES"):
        raise RuntimeError("O perfil AME de produção requer SRV-SQL / EXAMES.")


def tabela_de_vinculo(c, nome):
    """Na implantação AME outros módulos podem ainda não ter sido instalados."""
    if not ame_producao():
        return True
    objeto, visivel = c.execute("""SELECT OBJECT_ID(?, 'U'),
        HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DEFINITION')""", nome).fetchone()
    if objeto is None and not visivel:
        conflict("O usuário SQL precisa visualizar os metadados para conferir os vínculos existentes.")
    return objeto is not None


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
        banco = c.fetchone()[0].upper()
        if ame_producao():
            validar_destino_ame(c)
        elif banco != "EXAMES2026":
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
        manage = bool(supervise or admin or manager)
        rights = {"ler": bool(operate or reports or manager), "operar": operate,
                  "cancelar": manage, "agendar": manage}
        if rights[mode]:
            return rights
    raise HTTPException(403, "Usuário sem permissão para esta operação.")


# O Delphi identificava a origem pela chave. Cadastros antigos podem ter apenas
# o nome da clínica. Os pedidos importados também identificam sua origem AME.
ORIGENS_CADASTRADAS = """
    SELECT c.id_origem_int AS id,
        COALESCE(NULLIF(LTRIM(RTRIM(c.NOME_INTEGRACAO)),N''),N'Origem #'+CONVERT(nvarchar(12),c.id_origem_int)) AS nome,
        CASE
          WHEN s.sistema=N'MANUAL WEB' THEN CASE WHEN c.ativo=1 THEN 'manual' ELSE 'manual_inativa' END
          WHEN s.nome=N'UNIMED PIRACICABA' AND s.sistema IN (N'MV',N'MYSQL',N'')
            THEN CASE WHEN c.ativo=1 THEN 'unimed' ELSE 'unimed_inativa' END
          WHEN s.nome LIKE N'%ALBERT SABIN%' AND s.sistema IN (N'MV',N'CONNECTBIT',N'MV CONNECTBIT',N'')
            THEN CASE WHEN c.ativo=1 THEN 'sabin' ELSE 'sabin_inativa' END
          WHEN s.nome LIKE N'%SEPACO%' AND (s.sistema LIKE N'%TASY%' OR s.sistema=N'')
            THEN CASE WHEN c.ativo=1 THEN 'tasy' ELSE 'tasy_inativa' END
          WHEN s.sistema LIKE N'%TASY%' OR s.sistema LIKE N'MV%' OR s.sistema LIKE N'%MYSQL%'
            OR s.sistema LIKE N'%MANUAL%' OR s.nome LIKE N'%UNIMED PIRACICABA%'
            OR s.nome LIKE N'%ALBERT SABIN%' OR s.nome LIKE N'%SEPACO%' OR s.nome LIKE N'%TASY%'
            OR c.BANCO_PORTA=3306 THEN 'outro'
          WHEN c.ativo=0 THEN 'inativa'
          WHEN s.sistema=N'' OR (N' '+s.sistema+N' ') LIKE N'%[^A-Z0-9]AME[^A-Z0-9]%'
            OR s.sistema LIKE N'%SALUTEM%' OR s.sistema LIKE N'%POSTGRE%'
            OR s.nome LIKE N'%SALUTEM%' OR (N' '+s.nome+N' ') LIKE N'%[^A-Z0-9]AME[^A-Z0-9]%'
            OR c.BANCO_PORTA=5432 OR EXISTS (SELECT 1 FROM dbo.t_pedidos_ame2 p WHERE p.id_origem_int=c.id_origem_int)
            THEN 'salutem'
          ELSE 'indefinida'
        END AS situacao
    FROM dbo.t_config_integracoes c
    CROSS APPLY (SELECT ISNULL(LTRIM(RTRIM(c.NOME_SISTEMA)),N'') COLLATE Latin1_General_CI_AI AS sistema,
        ISNULL(LTRIM(RTRIM(c.NOME_INTEGRACAO)),N'') COLLATE Latin1_General_CI_AI AS nome) s
    WHERE c.id_origem_int>0
"""

ORIGENS = ORIGENS_CADASTRADAS + """
    UNION ALL
    SELECT DISTINCT p.id_origem_int, N'Origem #'+CONVERT(nvarchar(12),p.id_origem_int), 'historica'
    FROM dbo.t_pedidos_ame2 p
    WHERE p.id_origem_int>0 AND NOT EXISTS (
        SELECT 1 FROM dbo.t_config_integracoes c WHERE c.id_origem_int=p.id_origem_int)
"""

if ame_producao():
    ORIGENS_CADASTRADAS += """ AND ((c.id_origem_int=1 AND s.nome=N'AME SBO')
                                OR (c.id_origem_int=2 AND s.nome=N'AME LIMEIRA'))"""
    ORIGENS = ORIGENS_CADASTRADAS


def origin_ok(c, origin, *, consulta=False, unimed=False, tasy=False, sabin=False, manual=False):
    row = c.execute(ORIGENS_CADASTRADAS + " AND c.id_origem_int=?", origin).fetchone()
    if ame_producao() and (not row or row.situacao not in ("salutem", "inativa")):
        raise HTTPException(404, "Origem fora da operação AME.")
    if not row:
        if c.execute("SELECT TOP (1) 1 FROM dbo.t_pedidos_ame2 WHERE id_origem_int=?", origin).fetchone():
            if consulta:
                return "historica"
            raise HTTPException(409, "Esta origem histórica está disponível apenas para consulta.")
        raise HTTPException(404, "Origem não localizada no cadastro ou nos pedidos AME.")
    if row.situacao.startswith("manual"):
        if manual and (consulta or row.situacao=="manual"): return row.situacao
        raise HTTPException(409,"Operação indisponível para a requisição online.")
    if sabin and (row.situacao=="sabin" or (consulta and row.situacao=="sabin_inativa")):
        from .sabin import check
        if not consulta:
            check(c,origin,True)
        return row.situacao
    if unimed and (row.situacao == "unimed" or (consulta and row.situacao == "unimed_inativa")):
        return row.situacao
    if tasy and (row.situacao == "tasy" or (consulta and row.situacao == "tasy_inativa")):
        from .tasy import check_origin
        check_origin(c,origin,write=not consulta)
        return row.situacao
    if row.situacao in ("outro", "unimed", "unimed_inativa", "tasy", "tasy_inativa", "sabin", "sabin_inativa"):
        raise HTTPException(409, "Esta origem utiliza outra integração.")
    if not consulta and row.situacao != "salutem":
        raise HTTPException(409, "A origem está disponível apenas para consultar os pedidos já importados.")
    return row.situacao


def unit_ok(c, unit):
    one(c.execute("SELECT no_unidade FROM dbo.t_unidades_iap WITH (HOLDLOCK) WHERE no_unidade=?", unit),
        "Selecione uma unidade IAP válida.")


def event(c, origin, item, exam, action, unit, user, reason=None):
    c.execute("""INSERT dbo.IntegradorEvento(origem,item,exame,operacao,unidade,usuario,motivo)
                 VALUES(?,?,?,?,?,?,?)""", origin, item, exam, action, unit, user, reason)


def mode(situation):
    system=situation.removesuffix("_inativa")
    return system if system in ("sabin","tasy","manual") else system=="unimed"


def queue_table(situation):
    if situation is True or situation is False:
        situation="unimed" if situation else "salutem"
    if situation.startswith("manual"): return "dbo.IntegradorFilaManual"
    if situation.startswith("sabin"):
        return "dbo.IntegradorFilaSabin"
    if situation.startswith("tasy"):
        return "dbo.IntegradorFilaTasy"
    return "dbo.IntegradorFilaUnimed" if situation.startswith("unimed") else "dbo.t_pedidos_ame2"
