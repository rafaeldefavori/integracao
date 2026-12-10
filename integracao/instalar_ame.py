"""Validação e instalação transacional do recebimento AME em SRV-SQL / EXAMES."""
import argparse
from contextlib import closing
from pathlib import Path
import re

import pyodbc

from .cadastros_reserva import nome_reservado
from .db import connection_string, validar_destino_ame
from .importador import sql_fields

SQL = Path(__file__).resolve().parents[1] / "sql"
# Somente migrações do recebimento Salutem. As de outros hospitais têm dados e rotinas próprios.
COMPARTILHADAS = (1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 15, 16, 27)
ORIGENS = {1: "AME SBO", 2: "AME LIMEIRA"}


def verificar_cadastros(c):
    resultados = []
    unidades = c.execute("SELECT no_unidade, un_nome FROM dbo.t_unidades_iap ORDER BY no_unidade").fetchall()
    nomes = ", ".join(f"{codigo} - {nome}" for codigo, nome in unidades)
    resultados.append((bool(unidades), f"Unidades IAP: {nomes or 'nenhuma unidade cadastrada'}."))

    tipos = c.execute("""SELECT No_Tipo_Exame, Nome_Tipo_Exame, Prefixo_Codigo,
            CASE WHEN Prefixo_Codigo='B' THEN 1 ELSE 0 END
        FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=3 OR Prefixo_Codigo='B' ORDER BY No_Tipo_Exame""").fetchall()
    tipo_base = [t for t in tipos if t[0] == 3]
    tipo_ok = len(tipo_base) == 1 and bool(tipo_base[0][3])
    if len(tipo_base) == 1:
        _, nome, prefixo, _ = tipo_base[0]
        detalhe = f"{nome}, prefixo {prefixo!r} (esperado 'B')"
    else:
        detalhe = "ausente" if not tipo_base else "código duplicado"
    if not tipo_ok:
        alternativas = ", ".join(str(t[0]) for t in tipos if t[0] != 3 and t[3])
        detalhe += f". Outros códigos com prefixo B: {alternativas or 'nenhum'}"
    resultados.append((tipo_ok, f"Tipo de exame 3: {detalhe}."))

    for rotulo, medico, consulta in (
        ("Paciente 0", False, "SELECT Nome_Paciente FROM dbo.T_Pacientes WHERE No_Paciente=0"),
        ("Médico 0", True, "SELECT Nome_Medico FROM dbo.T_Medicos WHERE No_Medico=0"),
    ):
        registros = c.execute(consulta).fetchall()
        marcador = None
        if len(registros) == 1:
            marcador = nome_reservado(registros[0][0], medico=medico)
            situacao = marcador or "cadastro existe com nome diferente do marcador de reserva"
        else:
            situacao = "cadastro ausente" if not registros else "código duplicado"
        resultados.append((bool(marcador), f"{rotulo}: {situacao}."))

    relatorio = "\n".join(f"[{'OK' if ok else 'PENDÊNCIA'}] {mensagem}" for ok, mensagem in resultados)
    if not all(ok for ok, _ in resultados):
        raise ValueError(relatorio)
    print(relatorio)


def verificar(c):
    validar_destino_ame(c)
    c.execute("SET LOCK_TIMEOUT 15000")
    if dict(c.execute("""SELECT id_origem_int, UPPER(LTRIM(RTRIM(NOME_INTEGRACAO)))
            FROM dbo.t_config_integracoes WHERE ativo=1 AND id_origem_int IN (1,2)""").fetchall()) != ORIGENS:
        raise ValueError("Confira as origens ativas 1 (AME SBO) e 2 (AME Limeira).")
    if not c.execute("SELECT HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION')").fetchval():
        raise ValueError("O usuário SQL precisa de VIEW DEFINITION no banco para conferir os vínculos.")
    campos = {
        'T_Exames': 'Id_Exame No_Paciente No_Medico No_Convenio Data_Entrada No_Tipo_Exame Data_Exame Tipo_Convenio Procedencia Local_Entrega Laudo_Liberado Data_Saida oculta_paciente auditoria auditoria_baixa',
        'T_Arq_Exames': 'Id_Exame No_Paciente No_Medico Laudo_Liberado Data_Saida oculta_paciente auditoria auditoria_baixa',
        'T_Exames_Anato': 'Id_Exame Dados_Clinicos Id_Relatorio',
        't_pedidos_ame2': 'id_origem_int id_item_pedido iap_id_exame iap_conferido iap_data_conf iap_resp_conferencia iap_entregue iap_status iap_data_entrega iap_data_sincronismo nm_paciente dt_nascimento dt_pedido observacao_pedido nm_medico exame cpf celular sexo prontuario',
        'T_Pacientes': 'No_Paciente Nome_Paciente Data_Nascimento Representa_Idade Raca Sexo CPF CELULAR Telefone EMAIL Cidade ENDERECO CEP ESTADO CADASTRADO_POR DATA_CADASTRO',
        'T_Medicos': 'No_Medico Nome_Medico CRM', 'T_Convenios': 'No_Convenio Nome_Convenio',
        't_unidades_iap': 'no_unidade un_nome', 'T_Tipos_Exame': 'No_Tipo_Exame Nome_Tipo_Exame Prefixo_Codigo Tipo_Geral',
        't_config_integracoes': 'origem procedencia NOME_SISTEMA BANCO_PORTA',
        'T_Usuarios': 'Id_Usuario Nome_Usuario Senha_Usuario ativo trocar_senha p_reserva_exame P_supervisao_adm P_Administracao_Usuarios p_integracao p_integracao_gerenciamento',
    }
    falhas = []
    for tabela, colunas in campos.items():
        meta = {n.lower(): (t, tamanho) for n,t,tamanho in c.execute("""SELECT name,TYPE_NAME(system_type_id),max_length
            FROM sys.columns WHERE object_id=OBJECT_ID(?)""", "dbo." + tabela)}
        for nome in colunas.split():
            if nome.lower() not in meta:
                falhas.append(tabela + "." + nome + " ausente")
        id_col = "iap_id_exame" if tabela == "t_pedidos_ame2" else "id_exame"
        if id_col in meta:
            tipo, largura = meta[id_col]
            if tipo not in ('varchar','nvarchar','char','nchar') or (largura != -1 and largura < (18 if tipo.startswith('n') else 9)):
                falhas.append(tabela + "." + id_col + " precisa comportar 9 caracteres")
    if falhas:
        raise ValueError("Confira as colunas em produção: " + ", ".join(falhas))
    if c.execute("""SELECT TOP(1) 1 FROM dbo.t_pedidos_ame2 WHERE id_item_pedido IS NOT NULL
        GROUP BY id_origem_int,id_item_pedido HAVING COUNT_BIG(*)>1""").fetchone():
        raise ValueError("Há itens repetidos para a mesma origem e id_item_pedido. Revise antes de instalar.")
    if not c.execute("""SELECT 1 FROM sys.indexes i JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id
        WHERE i.object_id=OBJECT_ID('dbo.T_Exames') AND i.is_unique=1 AND i.has_filter=0 AND i.is_disabled=0 AND i.is_hypothetical=0
        AND k.key_ordinal=1 AND COL_NAME(k.object_id,k.column_id)='Id_Exame' AND NOT EXISTS(
        SELECT 1 FROM sys.index_columns x WHERE x.object_id=i.object_id AND x.index_id=i.index_id AND x.key_ordinal>1)""").fetchone():
        raise ValueError("Confira a chave única de T_Exames.Id_Exame.")
    verificar_cadastros(c)
    for origem, total, vinculados in c.execute("""SELECT id_origem_int,COUNT_BIG(*),
        COUNT_BIG(NULLIF(LTRIM(RTRIM(iap_id_exame)),'')) FROM dbo.t_pedidos_ame2
        WHERE id_origem_int IN (1,2) GROUP BY id_origem_int ORDER BY id_origem_int"""):
        print(f"{ORIGENS[origem]}: {total} itens, {vinculados} com exame.")


def lotes():
    for path in sorted((SQL / "ame").glob("*.sql")):
        for lote in re.split(r"(?im)^GO[ \t]*$", path.read_text(encoding="utf-8-sig")):
            if lote.strip():
                yield path.name, lote.strip()
    for numero in COMPARTILHADAS:
        path, = SQL.glob(f"{numero:03}_*.sql")
        texto = path.read_text(encoding="utf-8-sig")
        if numero != 27:
            origem = "IF DB_NAME() <> N'EXAMES2026'"
            if texto.count(origem) != 1:
                raise RuntimeError(f"Revise a guarda de catálogo da migração {path.name}.")
            texto = texto.replace(origem, "IF DB_NAME() <> N'EXAMES' OR @@SERVERNAME <> N'SRV-SQL'")
        yield path.name, texto


def preparar(c):
    # O ODBC mantém uma transação externa que engloba todos os lotes, inclusive DDL.
    trava = c.execute("""IF @@TRANCOUNT=0 BEGIN TRANSACTION;
        DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource='IAP_CENTRAL_AME_INSTALACAO',
        @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=15000; SELECT @r""").fetchval()
    if trava < 0:
        raise ValueError("Outra instalação AME está em andamento.")
    verificar(c)
    for nome, sql in lotes():
        proc = re.match(r"CREATE OR ALTER PROCEDURE dbo\.(\w+)", sql, re.I)
        if proc:
            objeto, anterior = c.execute("SELECT OBJECT_ID(?),OBJECT_DEFINITION(OBJECT_ID(?))", *["dbo." + proc[1]] * 2).fetchone()
            if objeto is not None:
                if not anterior or definicao(anterior) != definicao(sql):
                    raise ValueError(f"dbo.{proc[1]} já existe com outra definição. Compare as versões antes de ativar.")
                continue
        print("Verificando estrutura:", nome)
        c.execute(sql)
        while c.nextset():
            pass
    sql_fields(c)
    from .main import order_page
    for origem in ORIGENS:
        # Compila a fila real no catálogo de destino. O identificador zero nunca é um pedido válido.
        order_page(c, "salutem", origem, "todos", "", 1, None, None, 0, "pedido")
        c.execute("""IF NOT EXISTS(SELECT 1 FROM dbo.IntegradorImportacaoAgenda WHERE origem=?)
            INSERT dbo.IntegradorImportacaoAgenda(origem,ativo,intervalo,horarios,versao,responsavel)
            VALUES(?,0,5,'',1,'SISTEMA')""", origem, origem)


def definicao(texto):
    return re.sub(r"^(?:CREATE(?: OR ALTER)?|ALTER)\s+PROCEDURE", "PROCEDURE",
                  texto.strip().replace("\r\n","\n"), flags=re.I)


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("modo", choices=("verificar","ativar"))
    opts = parser.parse_args()
    try:
        with closing(pyodbc.connect(connection_string(), autocommit=False, timeout=8,
                                    readonly=opts.modo == "verificar")) as cn:
            cn.timeout = 120
            c = cn.cursor()
            c.execute("SET XACT_ABORT ON; SET NOCOUNT ON; SET LOCK_TIMEOUT 15000")
            if opts.modo == "verificar":
                verificar(c)
                print("Verificação AME concluída. Nenhuma estrutura ou reserva foi criada.")
            else:
                preparar(c)
                cn.commit()
                print("Estrutura AME pronta em SRV-SQL / EXAMES.")
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
