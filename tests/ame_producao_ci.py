"""Recebimento AME com o alocador homologado no SQL Server isolado do CI."""
from contextlib import closing
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pyodbc
from fastapi.testclient import TestClient

from test_sql import SCHEMA
from integracao import instalar_ame, main

base = "Driver={ODBC Driver 18 for SQL Server};Server=127.0.0.1,1433;UID=sa;TrustServerCertificate=yes;PWD=" + os.environ["SQL_CI_PASSWORD"]
os.environ.update(INTEGRACAO_ODBC=base+";Database=EXAMES", PUBLIC_ORIGIN="https://ame.test",
                  INTEGRACAO_ISOLADA="1", Integracoes__PermitirOperacoesSalutem="true", Integracoes__PermitirReservas="true")
assert os.environ["INTEGRACAO_PERFIL"] == "ame-producao"
for _ in range(60):
    try:
        cn = pyodbc.connect(base+";Database=master", autocommit=True, timeout=2)
        break
    except pyodbc.Error:
        time.sleep(2)
else:
    raise RuntimeError("SQL do CI indisponível.")
with closing(cn):
    c = cn.cursor()
    c.execute("CREATE DATABASE EXAMES")
    c.execute("ALTER DATABASE EXAMES SET COMPATIBILITY_LEVEL=100")
    c.execute("USE EXAMES")
    c.execute(SCHEMA)
    while c.nextset(): pass
    c.execute("""DROP TABLE Web_Integracao_Salutem_Auditoria,Web_Salutem_PacienteVinculo,Web_Integracao_Etiquetas;
        ALTER TABLE T_Pacientes ADD Telefone nvarchar(40),EMAIL nvarchar(120),Cidade nvarchar(65),ENDERECO nvarchar(80),CEP nvarchar(10),ESTADO nvarchar(2);
        ALTER TABLE T_Usuarios ADD Nome_Usuario nvarchar(80);
        ALTER TABLE t_config_integracoes ADD origem int,procedencia nvarchar(60)""")
    c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,origem)
        VALUES(1,'AME SBO','SALUTTEM',1,0),(2,'AME LIMEIRA','SALUTTEM',1,0);
        UPDATE T_Usuarios SET Senha_Usuario='ficticia', Nome_Usuario='Operador';
        INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,dt_pedido,iap_data_sincronismo)
        VALUES(1,801,'Paciente Teste','20000101','20260101','20260210'),(2,801,'Paciente Teste','20000101','20260101','20260211'),
        (1,802,'Nome Desconhecido','20010101','20260101','20260211')""")
    c.execute("UPDATE dbo.T_Medicos SET Nome_Medico=N'  RESERVADO SBO  ' WHERE No_Medico=0")
    instalar_ame.verificar(c)
    main.operations.validate_reserved(c, reset_doctor=True)
    # Banco descartável: exercita divergências simultâneas sem alterar a base usada pela reserva.
    c.execute("BEGIN TRANSACTION")
    try:
        c.execute("""DELETE FROM dbo.t_unidades_iap;
            UPDATE dbo.T_Tipos_Exame SET Prefixo_Codigo='C' WHERE No_Tipo_Exame=3;
            INSERT dbo.T_Tipos_Exame VALUES(27,'Outro tipo','B',1);
            DELETE FROM dbo.T_Pacientes WHERE No_Paciente=0;
            UPDATE dbo.T_Medicos SET Nome_Medico=N'Nome privado de teste' WHERE No_Medico=0""")
        try:
            instalar_ame.verificar_cadastros(c)
        except ValueError as erro:
            relatorio = str(erro)
            assert relatorio.count("[PENDÊNCIA]") == 4, relatorio
            for trecho in ("nenhuma unidade", "prefixo 'C'", "prefixo B: 27", "Paciente 0: cadastro ausente",
                           "Médico 0: cadastro existe com nome diferente"):
                assert trecho in relatorio, relatorio
            assert "Nome privado de teste" not in relatorio
        else:
            raise AssertionError("A verificação aceitou cadastros incompatíveis.")
        c.execute("""DELETE FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=3;
            UPDATE dbo.T_Medicos SET Nome_Medico=N'  RESERVADO  ' WHERE No_Medico=0""")
        try:
            instalar_ame.verificar_cadastros(c)
        except ValueError as erro:
            assert "[PENDÊNCIA] Tipo de exame 3: ausente" in str(erro)
            assert "[OK] Médico 0: Reservado." in str(erro)
        else:
            raise AssertionError("A verificação aceitou a ausência do tipo 3.")
    finally:
        c.execute("ROLLBACK TRANSACTION")
    c.execute("""INSERT dbo.T_Arq_Exames(Id_Exame,No_Paciente) VALUES('B2590001',13);
        INSERT dbo.t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,dt_pedido,iap_conferido,iap_id_exame)
        VALUES(1,800,N'Paciente Teste','20000101','20250101',1,'B2590001')""")
    assert c.execute("SELECT OBJECT_ID('dbo.Web_Integracao_ReservarSalutem')").fetchval() is None
for instalacao in range(2):
    with closing(pyodbc.connect(os.environ["INTEGRACAO_ODBC"])) as cn:
        if instalacao:
            import difflib
            _, fonte = next((n, s) for n, s in instalar_ame.lotes() if s.startswith("CREATE OR ALTER PROCEDURE dbo.Web_Integracao_AlocarFaixa"))
            definicao = cn.cursor().execute("SELECT OBJECT_DEFINITION(OBJECT_ID('dbo.Web_Integracao_AlocarFaixa'))").fetchval()
            assert definicao
            print("Comparação de reaplicação do alocador de CI:", list(difflib.unified_diff(
                instalar_ame.definicao(fonte).splitlines(), instalar_ame.definicao(definicao).splitlines(), n=0))[:8])
        instalar_ame.preparar(cn.cursor())
        cn.commit()

client=TestClient(main.app, base_url="https://ame.test", headers={"origin":"https://ame.test"}, raise_server_exceptions=False)
def ok(r):
    assert r.status_code == 200, (r.status_code,r.text[:500])
    return r.json()
ok(client.post("/api/acesso/login", json={"user":"operador","password":"ficticia"}))
# O proxy publica /integracao/ e repassa o cookie da Central para o caminho interno.
client.headers["Cookie"] = "__Secure-integracao-ame="+client.cookies.get("__Secure-integracao-ame")
assert {x["id"] for x in ok(client.get("/api/contexto"))["origens"]} == {1,2}
assert client.get("/api/pedidos?origem=7").status_code == 404
assert client.post("/api/laudos/simular",json={}).status_code == 404
assert client.post("/api/unimed/laudos/enviar",json={}).status_code == 404
assert client.get("/requisicoes/").status_code == 404
assert not any(x["ativo"] for x in ok(client.get("/api/importacoes/agenda"))["origens"])
def reservar(origem, itens):
    return client.post("/api/reservas",json={"origem":origem,"itens":itens,"unidade":2,"tipo":3})
def conferir(origem, item, paciente=13):
    return client.put("/api/integracoes/salutem/conferir",json={"integracaoId":origem,"idItemPedido":item,"conferido":True,"paciente":paciente})
assert ok(reservar(1,[800]))[0]["exame"]=="B2590001"
assert conferir(1,802).status_code==409
assert conferir(1,801,99).status_code==409
ok(conferir(1,801))
assert reservar(1,[801,802]).status_code==409
with ThreadPoolExecutor(max_workers=2) as pool:
    resultados=list(pool.map(lambda _:ok(reservar(1,[801]))[0]["exame"],range(2)))
assert resultados[0]==resultados[1]
ok(conferir(2,801))
assert ok(reservar(2,[801]))[0]["exame"]!=resultados[0]
row=ok(client.get("/api/pedidos?origem=1&item=801&status=reservados"))["items"][0]
assert row["exame"]==resultados[0] and row["reserva"]==2
binding={"origem":1,"item":801,"exame":resultados[0]}
for etapa in ("entrada","execucao"):
    ok(client.post("/api/unidade",json={**binding,"etapa":etapa,"unidade":1,"anterior":None}))
rotulo=client.post("/api/etiquetas",json={"origem":1,"pedidos":[binding],"novasVias":[],
    "layout":{"modelo":"0718","esquerda":7,"topo":5,"intervalo_x":2,"intervalo_y":1,"posicao":1}})
assert rotulo.content.startswith(b"%PDF"), rotulo.text[:300]
ok(client.post("/api/etiquetas/confirmar",json={"origem":1,"lote":rotulo.headers["x-lote"]}))
with closing(pyodbc.connect(os.environ["INTEGRACAO_ODBC"])) as cn:
    c=cn.cursor()
    assert c.execute("SELECT COUNT(*) FROM dbo.T_Exames").fetchval()==2
    assert c.execute("SELECT COUNT(*) FROM dbo.IntegradorEvento WHERE operacao='RESERVA'").fetchval()==2
    assert str(c.execute("SELECT CONVERT(date,Data_Entrada) FROM dbo.T_Exames WHERE Id_Exame=?",resultados[0]).fetchval())=="2026-02-10"
with closing(pyodbc.connect(os.environ["INTEGRACAO_ODBC"], autocommit=True)) as cn:
    c = cn.cursor()
    # Somente na base descartável: uma sessão já aberta acompanha as permissões da conta.
    c.execute("UPDATE dbo.T_Usuarios SET p_integracao_gerenciamento=0 WHERE Id_Usuario='operador'")
    direitos = ok(client.get("/api/contexto"))["permissoes"]
    assert direitos == dict(ler=True, operar=True, cancelar=False, agendar=False)
    assert client.get("/api/configuracoes").status_code == 403
    c.execute("UPDATE dbo.T_Usuarios SET p_reserva_exame=0, P_supervisao_adm=0 WHERE Id_Usuario='operador'")
    assert ok(client.get("/api/contexto"))["permissoes"] == dict(ler=True, operar=False, cancelar=False, agendar=False)
    assert reservar(1,[801]).status_code == 403
    c.execute("""UPDATE dbo.T_Usuarios SET p_integracao=NULL, p_integracao_gerenciamento=1,
        P_Administracao_Usuarios=1, P_Emissao_Laudos=1, p_reserva_exame=1 WHERE Id_Usuario='operador'""")
    assert ok(client.get("/api/acesso/me")) == {"authenticated":False}
    assert client.get("/api/contexto").status_code == 401
    assert client.post("/api/acesso/login",json={"user":"operador","password":"ficticia"}).status_code == 403
print("AME produção simulado: instalação idempotente, login, origens isoladas, conferência, lote revertido e reserva concorrente.")
