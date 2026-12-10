"""SQL Server descartável do CI. Nunca aponta para conexões clínicas."""
import json
import os
import time
import unittest
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from integracao import main, operations as op
from integracao.db import transaction

# Somente nomes e tipos necessários ao contrato exercitado, com registros fictícios.
SCHEMA = """
CREATE TABLE T_Usuarios(Id_Usuario nvarchar(20),ativo bit,trocar_senha bit,p_reserva_exame bit,
 P_supervisao_adm bit,P_Administracao_Usuarios bit,P_Emissao_Laudos bit,p_integracao_gerenciamento bit,p_integracao bit);
CREATE TABLE t_config_integracoes(id_origem_int int,NOME_INTEGRACAO nvarchar(100),NOME_SISTEMA nvarchar(100),ativo bit,BANCO_PORTA int);
CREATE TABLE t_unidades_iap(no_unidade int PRIMARY KEY,un_nome nvarchar(50));
CREATE TABLE T_Tipos_Exame(No_Tipo_Exame int,Nome_Tipo_Exame varchar(80),Prefixo_Codigo char(1),Tipo_Geral bit);
CREATE TABLE T_Pacientes(No_Paciente int IDENTITY PRIMARY KEY, Nome_Paciente nvarchar(80),Data_Nascimento date,
 Sexo tinyint,CPF nvarchar(20),CELULAR nvarchar(20));
CREATE TABLE T_Convenios(No_Convenio int PRIMARY KEY,Nome_Convenio nvarchar(200));
CREATE TABLE T_Medicos(No_Medico int PRIMARY KEY, Nome_Medico nvarchar(100), CRM numeric(18,0));
CREATE TABLE T_Exames(Id_Exame nvarchar(9) PRIMARY KEY, No_Paciente int NOT NULL REFERENCES T_Pacientes,
 No_Medico int NOT NULL REFERENCES T_Medicos,Tipo_Convenio int NOT NULL,No_Tipo_Exame int,Data_Exame date,Data_Entrada datetime,
 Laudo_Pronto bit,Laudo_Liberado bit,Laudo_Impresso bit,Data_Saida date,No_Convenio int,Procedencia nvarchar(80),
 Local_Entrega nvarchar(50),Laudo_assinado_1 bit,Laudo_assinado_2 bit,Assinatura_elet_1 bit,Assinatura_elet_2 bit,
 publicado bit,publicado_paciente bit,data_entrega date,Imuno_pronto bit,Imuno_liberado bit,Imuno_assinado bit,
 Imuno_impresso bit,Imuno_assinatura_elet bit,Imuno_conferido bit,data_hora_macro datetime,usuario_macro nvarchar(60),
 id_scanner nvarchar(100),id_mapa_coleta int,id_baixa int,fatura_iap nvarchar(40),fatura_fonte_pagadora nvarchar(40),
 Valor money,conf1 bit,conf2 bit,preconf bit,arquivo image,Nome_arquivo nvarchar(80),nome_completo_arquivo nvarchar(100),
 codigo_convenio nvarchar(20),id_fonte_pagadora int,fonte_pagadora nvarchar(40),senha_temp nvarchar(20),data_exp datetime,
 obs_internet ntext,obs_fat nvarchar(40),conf1_obs nvarchar(40),conf2_obs nvarchar(40),preconf_obs nvarchar(40),
 conf1_obs_medico nvarchar(40),conf2_obs_medico nvarchar(40),data_saida_obs nvarchar(40),urgente bit);
CREATE TABLE T_Arq_Exames(Id_Exame nvarchar(9) PRIMARY KEY);
CREATE TABLE T_Exames_Anato(Id_Exame nvarchar(9) PRIMARY KEY, Dados_Clinicos ntext,Id_Relatorio int,
 Exame_Macro ntext,Exame_Macro_RT ntext,Exame_Macro_Mask ntext,Exame_Micro ntext,Exame_Micro_RT ntext,Exame_Micro_Mask ntext,
 Diagnostico ntext,Diagnostico_RT ntext,Diagnostico_Mask ntext,Diagnostico_imuno ntext,Diagnostico_imuno_RT ntext,
 Diagnostico_imuno_mask ntext,Conclusao_imuno ntext,Conclusao_imuno_RT ntext,Conclusao_imuno_mask ntext,
 Qualidade_Material nvarchar(30),No_Patologista int,No_Patologista2 int,imuno_no_patologista int,
 imuno_no_patologista_conf int,No_Topografia nvarchar(16));
CREATE TABLE t_pedidos_ame2(id_origem_int int,id_item_pedido bigint,iap_id_exame nvarchar(9),iap_entregue bit,
 iap_status nvarchar(100),iap_data_entrega datetime,iap_conferido bit,iap_data_conf datetime,iap_resp_conferencia nvarchar(20),
 nm_paciente nvarchar(80),dt_nascimento date,dt_pedido date,observacao_pedido ntext, nm_medico nvarchar(80),
 exame nvarchar(80),cpf nvarchar(20),celular nvarchar(30),sexo nvarchar(50),PRIMARY KEY(id_origem_int,id_item_pedido));
CREATE TABLE Web_Salutem_PacienteVinculo(IntegracaoId int,IdItemPedido bigint,NoPaciente int,Usuario nvarchar(20),Origem nvarchar(20),PRIMARY KEY(IntegracaoId,IdItemPedido));
CREATE TABLE Web_Integracao_Salutem_Auditoria(IntegracaoId int,IdItemPedido bigint,IdExame nvarchar(9),Operacao nvarchar(32));
CREATE TABLE Web_Integracao_Etiquetas(Id_Exame nvarchar(9),GerarEtiqueta bit);
INSERT t_unidades_iap VALUES(1,'Unidade A'),(2,'Unidade B');
INSERT T_Usuarios VALUES('operador',1,0,1,1,0,0,1,1);
INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,BANCO_PORTA) VALUES(7,'Origem fictícia','Salutem',1,5432);
SET IDENTITY_INSERT T_Pacientes ON;
INSERT T_Pacientes(No_Paciente,Nome_Paciente,Data_Nascimento) VALUES(0,N'Reservado',NULL),(13,N'Paciente Teste','20000101');
SET IDENTITY_INSERT T_Pacientes OFF;
ALTER TABLE T_Pacientes ADD Representa_Idade int,Raca int,CADASTRADO_POR nvarchar(20),DATA_CADASTRO datetime;
INSERT T_Medicos VALUES(0,N'Reservado',NULL),(23,N'Médico Teste',1234);
INSERT T_Tipos_Exame VALUES(3,'Anatomopatológico','B',1);
ALTER TABLE T_Usuarios ADD Senha_Usuario nvarchar(40);
ALTER TABLE t_config_integracoes ADD ENDPOINT_DEVOLUCAO nvarchar(1000),ENDPOINT_LOGIN nvarchar(50),ENDPOINT_SENHA nvarchar(200);
ALTER TABLE t_config_integracoes ADD BANCO_IP varchar(100),BANCO_database nvarchar(100),BANCO_user nvarchar(100),BANCO_senha nvarchar(128);
ALTER TABLE t_pedidos_ame2 ADD iap_data_sincronismo datetime2,prontuario bigint,iap_resp_entrega nvarchar(100),iap_obs_entrega ntext;
ALTER TABLE T_Exames ADD oculta_paciente bit,auditoria bit,auditoria_baixa bit,entregue_em nvarchar(50),ultima_alteracao_caderno nvarchar(250);
ALTER TABLE T_Arq_Exames ADD No_Medico int,No_Paciente int,Laudo_Liberado bit,Data_Saida datetime,oculta_paciente bit,
 auditoria bit,auditoria_baixa bit,entregue_em nvarchar(50),ultima_alteracao_caderno nvarchar(250),data_entrega datetime;
CREATE TABLE T_log_caderno(id_alteracao int PRIMARY KEY,id_exame nvarchar(9),usuario nvarchar(20),data datetime,anterior nvarchar(1000),alteracao nvarchar(1000));
"""
# Dobra de teste para a procedure do IAP. A produção usa a procedure já instalada.
RESERVE_PROC = """
CREATE PROCEDURE Web_Integracao_ReservarSalutem @IntegracaoId int,@ItensXml xml,@Usuario nvarchar(20) AS
BEGIN
 SET NOCOUNT ON;
 DECLARE @ids TABLE (item bigint);
 INSERT @ids SELECT x.n.value('(text())[1]','bigint') FROM @ItensXml.nodes('/itens/id') AS x(n);
 UPDATE p SET iap_id_exame='B26'+RIGHT('00000'+CAST(i.item AS varchar(5)),5)
 FROM t_pedidos_ame2 p JOIN @ids i ON p.id_item_pedido=i.item WHERE p.id_origem_int=@IntegracaoId AND p.iap_id_exame IS NULL;
 INSERT T_Exames(Id_Exame,No_Paciente,No_Medico,Tipo_Convenio,No_Tipo_Exame,Data_Exame,Data_Entrada,Local_Entrega)
 SELECT p.iap_id_exame,13,23,17,3,p.dt_pedido,GETDATE(),N'Internet' FROM t_pedidos_ame2 p JOIN @ids i ON p.id_item_pedido=i.item
 WHERE p.id_origem_int=@IntegracaoId AND NOT EXISTS (SELECT 1 FROM T_Exames WHERE Id_Exame=p.iap_id_exame);
 INSERT T_Exames_Anato(Id_Exame,Dados_Clinicos,Id_Relatorio)
 SELECT p.iap_id_exame,p.observacao_pedido,9 FROM t_pedidos_ame2 p JOIN @ids i ON p.id_item_pedido=i.item
 WHERE p.id_origem_int=@IntegracaoId AND NOT EXISTS (SELECT 1 FROM T_Exames_Anato WHERE Id_Exame=p.iap_id_exame);
 SELECT item FROM @ids;
END
"""


@unittest.skipUnless(os.getenv("SQL_CI_PASSWORD"),"Requer o SQL Server descartável do CI.")
class SQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pyodbc
        from integracao import schema
        base = "Driver={ODBC Driver 18 for SQL Server};Server=127.0.0.1,1433;UID=sa;TrustServerCertificate=yes;PWD="+os.environ["SQL_CI_PASSWORD"]
        for _ in range(60):
            try:
                con = pyodbc.connect(base+";Database=master",autocommit=True,timeout=2)
                break
            except pyodbc.Error:
                time.sleep(2)
        else: raise RuntimeError("SQL Server de CI indisponível.")
        cur=con.cursor()
        cur.execute("CREATE DATABASE EXAMES2026");cur.execute("ALTER DATABASE EXAMES2026 SET COMPATIBILITY_LEVEL=100")
        cur.execute("USE EXAMES2026");cur.execute(SCHEMA)
        for table in ("T_Tasy_Exames_Vinculo","T_Blocos","t_documentos","T_Exames_Cito","T_Solicitacoes"):
            cur.execute(f"CREATE TABLE {table}(ID_EXAME nvarchar(9))")
        cur.execute("""CREATE TABLE ci_numeracao(n int NOT NULL); INSERT ci_numeracao VALUES(60000);
            CREATE TABLE T_Origens_Pagto(Id_Origem_Pagto int PRIMARY KEY); INSERT T_Origens_Pagto VALUES(17);
            ALTER TABLE t_config_integracoes ADD ENDPOINT_LISTAGEM nvarchar(512), ORIGEM nvarchar(100), PROCEDENCIA nvarchar(255)""")
        cur.execute("""CREATE PROCEDURE Web_Integracao_AlocarFaixa @Prefixo char(1),@Ano smallint,@Quantidade int,
            @Inicio int OUTPUT,@Fim int OUTPUT AS BEGIN
            SET NOCOUNT ON; UPDATE ci_numeracao SET @Inicio=n+1,@Fim=n+@Quantidade,n=n+@Quantidade; END""")
        cur.execute("""CREATE VIEW dbo.exames_geral_internet AS
            SELECT id_exame,data_saida,laudo_liberado,oculta_paciente,auditoria,auditoria_baixa FROM dbo.T_Exames
            UNION ALL SELECT id_exame,data_saida,laudo_liberado,oculta_paciente,auditoria,auditoria_baixa FROM dbo.T_Arq_Exames""")
        # Acervo que já existia antes da migração da data de recebimento.
        from pathlib import Path
        cur.execute((Path(__file__).resolve().parents[1]/"sql/008_agenda_importacao.sql").read_text())
        cur.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,dt_pedido,iap_data_sincronismo)
            VALUES(46,501,'20261107','2026-12-06T02:59:00'),(46,502,'20261205','2026-12-05T00:00:00'),
                  (46,503,'20261205',NULL),(46,504,'20261107','2026-12-06T03:00:00');
            INSERT IntegradorImportacaoExecucao(origem,motivo,prevista,inicio,fim)
            VALUES(46,'CICLO','20261205','2026-12-06T02:58:40','2026-12-06T03:00:20');
            DECLARE @run bigint=SCOPE_IDENTITY();
            INSERT IntegradorImportacaoItem(execucao,item) VALUES(@run,501),(@run,504);""")
        cur.execute((Path(__file__).resolve().parents[1]/"sql/002_operacao.sql").read_text())
        cur.execute("""INSERT IntegradorEtiqueta(lote,origem,item,exame,usuario,solicitada,confirmada)
            VALUES(NEWID(),7,964,'B2600964','operador','20261201','20261201'),
                  ('99999999-0000-0000-0000-000000000964',7,964,'B2600964','operador','20261202',NULL);""")
        cur.execute(RESERVE_PROC);con.close()
        cls.env=patch.dict(os.environ,INTEGRACAO_ODBC=base+";Database=EXAMES2026");cls.env.start()
        schema.main();schema.main()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()

    def prepare(self,item):
        with transaction() as c:
            c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,
                dt_pedido,observacao_pedido,iap_conferido) VALUES(7,?,N'Paciente Teste','20000101','20261205',N'Observação fictícia',1)""",item)
            return op.reserve(c,7,[item],1,3,"operador")[0]["exame"]

    @unittest.skipUnless(os.getenv("PG_CI_PASSWORD"),"Requer também o PostgreSQL descartável.")
    def test_import_scheduler_real_databases_and_overlapping_triggers(self):
        from datetime import datetime, timedelta
        import psycopg
        from integracao import agenda_importacao as imp,importador
        start=datetime(2027,1,2,7,55)
        password=os.environ["PG_CI_PASSWORD"]
        with psycopg.connect(host="127.0.0.1",dbname="postgres",user="postgres",password=password) as pg:
            pg.execute("""CREATE TABLE fila_ci(id_item_pedido bigint,status text,nm_paciente text,
                dt_pedido date,dt_nascimento date,cpf text,prontuario text)""")
            pg.execute("CREATE VIEW vw_patologia AS SELECT * FROM fila_ci")
            pg.execute("""INSERT INTO fila_ci SELECT n,'ABERTO','Teste',DATE '2026-12-01',DATE '2000-01-01',
                '00000000001','123' FROM generate_series(1,263) n""")
            pg.execute("UPDATE fila_ci SET status='CANCELADO' WHERE id_item_pedido=260")
            pg.execute("UPDATE fila_ci SET status='LAUDADO' WHERE id_item_pedido=261")
            pg.execute("UPDATE fila_ci SET status='EXCLUIDO' WHERE id_item_pedido=262")
            pg.execute("UPDATE fila_ci SET prontuario='invalido' WHERE id_item_pedido=257")
            pg.execute("INSERT INTO fila_ci SELECT * FROM fila_ci WHERE id_item_pedido=258")
        with transaction() as c:
            for origin,name in [(71,'AME Limeira'),(72,"AME Santa Bárbara d'Oeste"),(73,"Outro AME")]:
                c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,
                    BANCO_IP,BANCO_PORTA,BANCO_database,BANCO_user,BANCO_senha)
                    VALUES(?,?,'Salutem',1,'127.0.0.1',5432,'postgres','postgres',?)""",origin,name,password)
            imp.initial_schedules(c,start)
            self.assertEqual([tuple(r) for r in c.execute("""SELECT origem,intervalo,proximo_ciclo FROM IntegradorImportacaoAgenda
                    WHERE origem IN (71,72,73) ORDER BY origem""")],[(71,5,start+timedelta(minutes=5)),(72,5,start+timedelta(minutes=5))])
            combined=imp.Settings(origem=71,versao=1,ativo=True,intervalo=5,horarios=["08:00","15:00"])
            fixed=imp.Settings(origem=72,versao=1,ativo=True,intervalo=None,horarios=["08:03"])
            with patch("integracao.agenda.local_now",return_value=start):
                imp.save(c,combined,"operador")
                imp.save(c,fixed,"operador")
            imp.initial_schedules(c,start)
            # Isola as origens sintéticas deste teste das criadas pelos testes de catálogo.
            c.execute("UPDATE IntegradorImportacaoAgenda SET ativo=0 WHERE origem NOT IN (71,72)")
            c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,iap_conferido)
                VALUES(71,1,N'Já conferido',1)""")
        now=start+timedelta(minutes=5)
        with transaction() as c:
            imp.dispatch(c,now)
            first=imp.run_now(c,71,"operador")
            self.assertFalse(first["nova"])
            self.assertEqual(c.execute("SELECT motivo FROM IntegradorImportacaoExecucao WHERE id=?",first["id"]).fetchone()[0],"FIXO+CICLO")
        with patch.dict(os.environ,Integracoes__PermitirOperacoesSalutem="true"):
            self.assertTrue(importador.tick(now))
            self.assertFalse(importador.tick(now))
            with transaction() as c:
                row=c.execute("""SELECT novos,existentes,rejeitados,erro FROM IntegradorImportacaoExecucao WHERE id=?""",first["id"]).fetchone()
                self.assertEqual(tuple(row),(257,1,2,None))
                self.assertEqual(tuple(c.execute("""SELECT nm_paciente,iap_conferido FROM t_pedidos_ame2
                    WHERE id_origem_int=71 AND id_item_pedido=1""").fetchone()),("Já conferido",True))
                self.assertEqual(tuple(c.execute("""SELECT cpf,prontuario,iap_id_exame,iap_conferido FROM t_pedidos_ame2
                    WHERE id_origem_int=71 AND id_item_pedido=259""").fetchone()),("00000000001",123,None,None))
                self.assertEqual(c.execute("SELECT COUNT(*) FROM IntegradorImportacaoItem WHERE execucao=? AND erro IS NOT NULL",first["id"]).fetchone()[0],2)
                second=imp.run_now(c,71,"operador")
                self.assertTrue(second["nova"])
                self.assertFalse(imp.run_now(c,71,"operador")["nova"])
            # O operador importa o mesmo item depois da leitura inicial e antes da gravação do worker.
            from concurrent.futures import ThreadPoolExecutor
            from threading import Event
            with psycopg.connect(host="127.0.0.1",dbname="postgres",user="postgres",password=password) as pg:
                pg.execute("INSERT INTO fila_ci SELECT 264,status,nm_paciente,dt_pedido,dt_nascimento,cpf,prontuario FROM fila_ci WHERE id_item_pedido=1")
            ready=Event()
            locked=Event()
            write=importador.record_batch
            def while_manual_writes(run,ids,cols,source,*args):
                if 264 in source:
                    ready.set()
                    self.assertTrue(locked.wait(10))
                return write(run,ids,cols,source,*args)
            with patch.object(importador,"record_batch",side_effect=while_manual_writes),ThreadPoolExecutor(1) as pool:
                worker=pool.submit(importador.tick,now)
                self.assertTrue(ready.wait(15))
                with transaction() as c:
                    c.execute("""DECLARE @n int; EXEC @n=sys.sp_getapplock @Resource='SALUTEM_IMPORT_71',
                        @LockMode='Exclusive',@LockOwner='Transaction'; SELECT @n""").fetchone()
                    locked.set()
                    c.execute("INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,iap_conferido) VALUES(71,264,1)")
                self.assertTrue(worker.result(15))
            with transaction() as c:
                self.assertEqual(tuple(c.execute("""SELECT novos,existentes,rejeitados FROM IntegradorImportacaoExecucao WHERE id=?""",second["id"]).fetchone()),(0,259,2))
            self.assertTrue(importador.tick(start+timedelta(minutes=8)))
            with transaction() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM t_pedidos_ame2 WHERE id_origem_int=72").fetchone()[0],259)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM t_pedidos_ame2 WHERE id_origem_int=73").fetchone()[0],0)
            main.save_patient_policy(73,main.PatientPolicy(conferir=True,cadastrar=False),'operador')
            with psycopg.connect(host="127.0.0.1",dbname="postgres",user="postgres",password=password) as pg:
                pg.execute("INSERT INTO fila_ci VALUES(265,'ABERTO','Paciente Teste','20261201','20000101',NULL,'777')")
            selection=main.ImportSelection(itens=[265])
            self.assertEqual(main.salutem_import(73,selection,'operador')['importados'],1)
            self.assertEqual(main.salutem_import(73,selection,'operador')['jaExistiam'],1)
            with transaction() as c:
                self.assertTrue(c.execute("SELECT iap_conferido FROM t_pedidos_ame2 WHERE id_origem_int=73 AND id_item_pedido=265").fetchval())
            main.save_patient_policy(72,main.PatientPolicy(conferir=True,cadastrar=False),'operador')
            with transaction() as c:
                runid=imp.run_now(c,72,"operador")["id"]
                run=c.execute("SELECT id,origem,ultimo_item,solicitante FROM IntegradorImportacaoExecucao WHERE id=?",runid).fetchone()
            importador.import_orders(run)
            with transaction() as c:
                self.assertTrue(c.execute("SELECT iap_conferido FROM t_pedidos_ame2 WHERE id_origem_int=72 AND id_item_pedido=265").fetchval())
                c.execute("UPDATE IntegradorImportacaoExecucao SET fim=SYSUTCDATETIME() WHERE id=?",runid)


    def test_patient_automation_and_global_settings(self):
        from datetime import date,datetime
        from concurrent.futures import ThreadPoolExecutor
        from integracao import importador,labels,unimed

        def policy(origin,check,create):
            main.save_patient_policy(origin,main.PatientPolicy(conferir=check,cadastrar=create),'operador')

        def row(origin,receipt):
            return main.orders('operador',origin,'todos',str(receipt),1,None,None,None,'pedido')['items'][0]

        with transaction() as c:
            c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo)
                VALUES(141,'AME CI A','Salutem',1),(142,'AME CI B','Salutem',1),(143,'Unimed Piracicaba','MV',1)""")
        def deactivate_fixtures():
            with transaction() as c:
                c.execute('UPDATE t_config_integracoes SET ativo=0 WHERE id_origem_int IN (141,142,143)')
        self.addCleanup(deactivate_fixtures)
        cfg=main.settings('operador')
        self.assertFalse(next(o for o in cfg['origens'] if o['id']==141)['cadastrar'])
        with self.assertRaises(HTTPException):
            main.save_label_style(labels.Style(simbolo='qr'),'inexistente')
        main.save_label_style(labels.Style(simbolo='qr',lado=8,fonte=7.5),'operador')
        self.assertEqual(main.settings('operador')['etiqueta'],labels.Style(simbolo='qr',lado=8,fonte=7.5))
        main.save_label_style(cfg['etiqueta'],'operador')
        policy(141,False,True)
        policy(142,True,False)
        name='ÁGATA DAS HORTÊNSIAS'
        birthday=date(1981,4,17)
        cpf='45612378901'
        def add(origin,key,who=name,doc=cpf):
            from integracao.paciente_importacao import policy as read_policy
            cols=['id_item_pedido','nm_paciente','dt_nascimento','cpf','sexo']
            with transaction() as c:
                importador.lock_import(c,origin)
                if key not in importador.already_present(c,origin,[key]):
                    importador.insert_salutem(c,origin,key,cols,[key,who,birthday,doc,'F'],read_policy(c,origin),'SISTEMA')

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda key:add(141,key),[30001,30002]))
        with transaction() as c:
            entries=c.execute("""SELECT pedido,paciente FROM IntegradorPacienteImportacao
                WHERE origem=141 AND novo=1""").fetchall()
            self.assertEqual(len(entries),1)
            key,number=entries[0]
            self.assertEqual(tuple(c.execute("SELECT Nome_Paciente,CPF,CADASTRADO_POR FROM T_Pacientes WHERE No_Paciente=?",number).fetchone()),
                             ('Ágata Das Hortênsias',cpf,'SISTEMA'))
        r=row(141,key)
        self.assertEqual((r['noPaciente'],r['pacienteNovo'],bool(r['conferido'])),(number,1,False))
        self.assertIn('CADASTRO AUTOMÁTICO',[ev['operacao'] for ev in main.history('operador',141,key)])
        add(142,30003)
        r=row(142,30003)
        self.assertEqual((r['noPaciente'],r['pacienteNovo'],r['conferido']),(number,0,True))
        add(142,30004,'Nome Sem Correspondência','')
        self.assertFalse(row(142,30004)['conferido'])
        add(141,30005,'Ágata Hortênsias','')
        self.assertFalse(row(141,30005)['pacienteNovo'])
        add(142,30006,doc='98712365401')
        review=row(142,30006)
        self.assertFalse(review['conferido'])
        self.assertIn('divergentes',review['revisaoPaciente'])
        policy(141,True,True)
        add(141,key)
        self.assertFalse(row(141,key)['conferido'])
        with transaction() as c:
            c.execute("INSERT T_Pacientes(Nome_Paciente,Data_Nascimento) VALUES(?,?)",name,birthday)
        add(141,30007)
        self.assertFalse(row(141,30007)['conferido'])
        policy(143,True,True)
        payload=dict(paciente='SUELI OUTRA FICTÍCIA',dtNascimento='1974-08-20',sexo='F',atendimento=91,
                     itens=[dict(codigoPai=30456,codigo=i,descricao='Material') for i in (1,2)])
        for _ in range(2):
            with transaction() as c:
                unimed.persist(c,143,30456,'operador','mysql:ci',datetime(2026,12,4),json.dumps(payload))
        rows=main.orders('operador',143,'todos','30456',1,None,None,None,'pedido')['items']
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r['conferido'] and r['pacienteNovo'] for r in rows))
        self.assertEqual(len({r['noPaciente'] for r in rows}),1)
        self.assertIn('CADASTRO AUTOMÁTICO',[e['operacao'] for e in main.history('operador',143,int(rows[0]['item']))])

    @patch.dict(os.environ,Integracoes__PermitirOperacoesSalutem="true")
    def test_associar_exame_do_paciente_e_reservado(self):
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime
        from integracao import unimed
        def body(origin,item,exam,reserved=False):
            return main.ExistingExam(origem=origin,item=item,exame=exam,paciente=13,unidade=2,reservado=reserved)
        def search(origin,item,text=''):
            return {r['exame'] for r in main.existing_exams(origin,item,13,'operador',text)['items']}
        def detach(b):
            main.unlink(main.Unlink(origem=b.origem,item=b.item,exame=b.exame,motivo="Conferência de teste"),'operador')
        def deactivate():
            with transaction() as c:
                c.execute("UPDATE t_config_integracoes SET ativo=0 WHERE id_origem_int=185")
        self.addCleanup(deactivate)
        with transaction() as c:
            c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,ORIGEM,PROCEDENCIA)
                VALUES(185,'Unimed Piracicaba','MV',1,'17','Origem de teste')""")
            for i in range(4):
                c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,
                    iap_conferido,nm_medico,observacao_pedido) VALUES(7,?,'Paciente Teste','20000101',1,N'Médico Teste',N'Clínica do pedido')""",28101+i)
            for n,pat in [(1,13),(2,0),(3,13),(4,13),(5,13),(6,13),(7,0)]:
                c.execute("""INSERT T_Exames(Id_Exame,No_Paciente,No_Medico,Tipo_Convenio,Data_Exame,No_Tipo_Exame,
                          unidade_reserva,Procedencia) VALUES(?,?,0,17,'20261201',3,1,'Prévia')""",'B268810'+str(n),pat)
            c.execute("UPDATE T_Exames SET Id_Exame=N'B2688101 ',No_Medico=23 WHERE Id_Exame='B2688101'")
            c.execute("INSERT T_Arq_Exames(Id_Exame,No_Paciente) VALUES('B2688199',13),('B2688198',0)")
            c.execute("""UPDATE T_Exames SET Data_Saida='20261203',Laudo_Liberado=1
                WHERE Id_Exame IN ('B2688101','B2688103','B2688104','B2688107')""")
            c.execute("INSERT T_Tasy_Exames_Vinculo(ID_EXAME) VALUES('B2688104')")
            c.execute("INSERT T_Exames_Anato(Id_Exame,Dados_Clinicos,Diagnostico) VALUES('B2688101',N'Ficha existente',N'Laudo de teste')")
            c.execute("INSERT T_Blocos(ID_EXAME) VALUES('B2688101')")
            data=dict(atendimento=18,nrCarteira='000054',codigoFaturamento=123,convenio='Convênio fictício',paciente='Paciente Teste',dtNascimento='2000-01-01',
                      naturezaMaterial='Material clínico',itens=[dict(codigoPai=880001,codigo=i,descricao='Material '+str(i))
                            for i in range(1,44)])
            unimed.persist(c,185,880001,'operador','mysql:teste',datetime(2026,12,3),json.dumps(data))
            unimed.confirm(c,185,880001,0,13,'','operador')
            items=[r[0] for r in c.execute("SELECT item_legado FROM IntegradorPedidoItem WHERE origem=185 ORDER BY codigo")]
            # Reproduz a retirada individual de uma versão anterior à conferência por solicitação.
            from pathlib import Path
            migration=(Path(__file__).resolve().parents[1]/'sql/017_conferencia_por_solicitacao.sql').read_text()
            c.execute('SAVE TRANSACTION conferencia_legada')
            c.execute("""INSERT IntegradorPedidoConferencia(origem,pedido,item,paciente,usuario,acao)
                VALUES(185,880001,?,13,'operador',N'CONFERÊNCIA RETIRADA')""",items[0])
            c.execute("UPDATE IntegradorPedidoItem SET paciente_conferido=13 WHERE origem=185 AND item_legado=?",items[1])
            c.execute(migration)
            header="SELECT paciente_conferido FROM IntegradorPedido WHERE origem=185 AND pedido=880001"
            self.assertEqual(c.execute(header).fetchval(),13)
            c.execute("UPDATE IntegradorPedidoItem SET paciente_conferido=NULL WHERE origem=185 AND pedido=880001")
            for _ in range(2):
                c.execute(migration)
                self.assertIsNone(c.execute(header).fetchval())
            c.execute('ROLLBACK TRANSACTION conferencia_legada')
        self.assertIn('B2688101',search(7,28101,'B26881'))
        self.assertNotIn('B2688102',search(7,28101,'B26881'))
        self.assertEqual(search(7,28101,'b2688102'),{'B2688102'})
        result=main.existing_exams(7,28101,13,'operador','B2688103')
        self.assertEqual([(r['exame'],r['dataSaida'].isoformat()) for r in result['items']],[('B2688103','2026-12-03')])
        self.assertFalse(search(7,28101,'B2688104'))
        self.assertIn('B2688101',search(185,items[0]))
        self.assertEqual(search(185,items[0],'2688101'),{'B2688101'})
        self.assertFalse(search(185,items[0],'2688102'))  # Ficha 0 requer a letra e o número completo.
        for number,reason in [('B2688107','reservada'),('2688104','Tasy')]:
            result=main.existing_exams(185,items[0],13,'operador',number)
            self.assertEqual(result['items'],[])
            self.assertIn(reason,result['indisponiveis'][0]['motivo'])
        archived=main.existing_exams(185,items[0],13,'operador','2688199')['items']
        self.assertEqual([(r['exame'],r['arquivado']) for r in archived],[('B2688199',1)])
        ar=body(185,items[0],'B2688199')
        for _ in range(2):main.associate_exam(ar,'operador')
        with self.assertRaises(HTTPException):main.associate_exam(body(7,28101,ar.exame),'operador')
        detach(ar)
        with transaction() as c:
            self.assertEqual(c.execute('SELECT No_Paciente FROM T_Arq_Exames WHERE Id_Exame=?',ar.exame).fetchval(),13)
            self.assertIsNone(c.execute('SELECT 1 FROM T_Exames WHERE Id_Exame=?',ar.exame).fetchone())
        self.assertEqual(main.existing_exams(185,items[0],13,'operador','B2688198')['indisponiveis'],[])
        with self.assertRaises(HTTPException):
            main.associate_exam(body(185,items[0],'B2688107',True),'operador')
        own=body(7,28101,'B2688101')
        with self.assertRaises(HTTPException):
            main.associate_exam(own.model_copy(update={'paciente':14}),'operador')
        for _ in range(2):
            main.associate_exam(own,'operador')
        with self.assertRaises(HTTPException):
            main.associate_exam(body(185,items[0],own.exame),'operador')
        detach(own)
        with transaction() as c:
            self.assertEqual(tuple(c.execute("""SELECT No_Paciente,unidade_reserva,CONVERT(nvarchar(100),Dados_Clinicos),
                CONVERT(char(10),Data_Saida,23),Laudo_Liberado,CONVERT(nvarchar(100),Diagnostico)
                FROM T_Exames e JOIN T_Exames_Anato a ON a.Id_Exame=e.Id_Exame WHERE e.Id_Exame=?""",own.exame).fetchone()),
                             (13,1,'Ficha existente','2026-12-03',True,'Laudo de teste'))
        mv_own=body(185,items[2],own.exame)
        main.associate_exam(mv_own,'operador')
        with transaction() as c:
            self.assertEqual(c.execute('SELECT No_Medico FROM T_Exames WHERE Id_Exame=?',own.exame).fetchval(),23)
        req=main.unimed_receipt_detail(185,880001,'operador')
        self.assertEqual(req['dados']['nrCarteira'],'000054')
        self.assertEqual(req['dados']['codigoFaturamento'],'123')
        self.assertEqual(req['importadoPor'],'operador')
        self.assertEqual(len(req['itens']),43)
        material=next(i for i in req['itens'] if i['item']==str(items[2]))
        self.assertEqual(material['dadosOrigem']['descricao'],'Material 3')
        self.assertEqual(material['medicoIap'],'Médico Teste')
        self.assertIsNone(req['itens'][0]['medicoIap'])
        self.assertNotIn('medico',req['dados'])
        with self.assertRaises(HTTPException):
            main.unimed_receipt_detail(7,880001,'operador')
        sal_detail=main.salutem_order_detail(7,28101,'operador')
        self.assertEqual(sal_detail['nm_medico'],'Médico Teste')
        self.assertEqual(sal_detail['observacao_pedido'],'Clínica do pedido')
        self.assertNotIn('iap_resp_conferencia',sal_detail)
        with self.assertRaises(HTTPException):
            main.salutem_order_detail(7,880001,'operador')
        with transaction() as c:
            for simulated,state in [(1,'ENVIADO'),(0,'A_CONFIRMAR')]:
                attempt=c.execute("""INSERT IntegradorEnvioSalutem(origem,item,exame,usuario,prontuario,destino,simulado,estado,detalhe)
                    OUTPUT inserted.id VALUES(185,?,?,N'operador',12,N'teste',?,?,N'teste')""",
                    mv_own.item,mv_own.exame,simulated,state).fetchval()
        with self.assertRaises(HTTPException):
            detach(mv_own)
        with transaction() as c:
            c.execute("UPDATE IntegradorEnvioSalutem SET estado='FALHA' WHERE id=?",attempt)
        detach(mv_own)
        with transaction() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM IntegradorEnvioSalutem WHERE origem=185 AND item=? AND exame=? AND simulado=1",
                                       mv_own.item,mv_own.exame).fetchval(),1)
            self.assertEqual(c.execute("SELECT No_Paciente FROM T_Exames WHERE Id_Exame=?",mv_own.exame).fetchval(),13)
        # Uma descrição legada do médico 0 e um padrão sem cadastro não impedem a associação.
        with transaction() as c:
            c.execute("UPDATE t_config_integracoes SET NO_MEDICO_PADRAO=94981 WHERE id_origem_int=185")
            c.execute("UPDATE T_Medicos SET Nome_Medico=N'A informar' WHERE No_Medico=0")
        reserved=body(185,items[0],'B2688102',True)
        with self.assertRaises(HTTPException):
            main.associate_exam(reserved.model_copy(update={'reservado':False}),'operador')
        main.associate_exam(reserved,'operador')
        with transaction() as c:
            marker=c.execute('SELECT origem,item,exame,paciente,reservado FROM IntegradorExameAssociado WHERE exame=?',reserved.exame).fetchone()
            self.assertIsNotNone(marker)
            self.assertEqual(tuple(marker),(185,items[0],reserved.exame,13,True))
            self.assertEqual(tuple(c.execute('SELECT No_Paciente,No_Medico FROM T_Exames WHERE Id_Exame=?',reserved.exame).fetchone()),(13,0))
        main.associate_exam(reserved,'operador')
        queue=main.orders('operador',185,'todos','',1,None,None,None,'pedido',True)
        self.assertEqual(len(queue['items']),43)
        self.assertFalse(queue['proxima'])
        self.assertEqual([(r['exame'],r['origemVinculo']) for r in queue['items'] if r['exame']],[(reserved.exame,'reservado')])
        with transaction() as c:
            self.assertEqual(tuple(c.execute("SELECT No_Paciente,Procedencia FROM T_Exames WHERE Id_Exame=?",reserved.exame).fetchone()),
                             (13,'Origem de teste'))
            self.assertIn('Material 1',c.execute("SELECT CONVERT(nvarchar(max),Dados_Clinicos) FROM T_Exames_Anato WHERE Id_Exame=?",reserved.exame).fetchval())
            c.execute("INSERT T_Blocos(ID_EXAME) VALUES(?)",reserved.exame)
        with self.assertRaises(HTTPException):
            detach(reserved)
        with transaction() as c:
            self.assertEqual(c.execute("SELECT IdItem FROM T_Unimed_Exames_Vinculo WHERE IdExame=?",reserved.exame).fetchval(),items[0])
            c.execute("DELETE T_Blocos WHERE ID_EXAME=?",reserved.exame)
        detach(reserved)
        with transaction() as c:
            self.assertEqual(tuple(c.execute("SELECT No_Paciente,Procedencia,unidade_reserva FROM T_Exames WHERE Id_Exame=?",reserved.exame).fetchone()),
                             (0,'Prévia',1))
            self.assertIsNone(c.execute("SELECT CONVERT(nvarchar(max),Dados_Clinicos) FROM T_Exames_Anato WHERE Id_Exame=?",reserved.exame).fetchval())
            c.execute("UPDATE T_Medicos SET Nome_Medico=N'Reservado' WHERE No_Medico=0")
        # Dois materiais em origens diferentes concorrem pela mesma ficha.
        race=[body(7,28102,'B2688105'),body(185,items[1],'B2688105')]
        def link(b):
            try:
                main.associate_exam(b,'operador')
                return True
            except HTTPException as exc:
                self.assertEqual(exc.status_code,409)
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(link,race)),[False,True])
        with transaction() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM IntegradorEvento WHERE exame='B2688105' AND operacao='ASSOCIACAO'").fetchval(),1)
        # O número volta a poder preencher outra reserva, desta vez do Salutem.
        sal=body(7,28103,reserved.exame,True)
        main.associate_exam(sal,'operador')
        with transaction() as c:
            self.assertEqual(c.execute("SELECT No_Medico FROM T_Exames WHERE Id_Exame=?",sal.exame).fetchval(),23)
        main.cancel_orders(main.Cancelamento(origem=7,pedidos=[dict(item=28103,exame=sal.exame)],motivo='Teste'),'operador')
        with transaction() as c:
            self.assertEqual(c.execute("SELECT No_Paciente FROM T_Exames WHERE Id_Exame=?",sal.exame).fetchval(),0)
        with transaction() as c:
            for i in range(40):
                key=881000+i
                payload=dict(data,itens=[dict(codigoPai=key,codigo=1,descricao='Outro material')])
                unimed.persist(c,185,key,'operador','mysql:teste',datetime(2026,12,2),json.dumps(payload))
        page1=main.orders('operador',185,'todos','',1,None,None,None,'pedido',True)
        page2=main.orders('operador',185,'todos','',2,None,None,None,'pedido',True)
        self.assertTrue(page1['proxima'])
        self.assertFalse(page2['proxima'])
        self.assertEqual(len(page1['items']),82)
        self.assertEqual(len(page2['items']),1)
        self.assertTrue({r['pedido'] for r in page1['items']}.isdisjoint({r['pedido'] for r in page2['items']}))

    def test_catalog_with_legacy_names_and_imported_orders(self):
        from integracao.db import origin_ok
        with transaction() as c:
            c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,BANCO_PORTA) VALUES
                (21,N'Clínica Limeira',NULL,NULL,NULL),
                (22,N'SBO',N'Antigo',1,5432),
                (23,N'Unidade Oeste',N'Legado hospitalar',1,5544),
                (24,N'AME desativado',N'Salutem',0,5432),
                (25,N'Serviço MV',N'MV',1,3306),
                (26,N'Unidade hospitalar',N'Sistema distinto',1,NULL),
                (27,N'Clínica AME - Leste',N'Legado',1,NULL)""")
            c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente) VALUES
                (23,1302,N'Paciente Teste'),(28,1303,N'Paciente Teste')""")
        catalog = {o["id"]:o for o in main.context("operador")["origens"]}
        self.assertEqual([catalog[i]["situacao"] for i in range(21,29)],
                         ["salutem","salutem","salutem","inativa","outro","indefinida","salutem","historica"])
        self.assertEqual(main.orders("operador",23,"todos","",1,None,None)["items"][0]["item"],"1302")
        self.assertEqual(main.orders("operador",28,"todos","",1,None,None)["items"][0]["item"],"1303")
        with transaction() as c:
            for i in (24,26,28):
                origin_ok(c,i,consulta=True)
                with self.assertRaises(HTTPException):
                    origin_ok(c,i)
            with self.assertRaises(HTTPException):
                origin_ok(c,25,consulta=True)

    def test_import_and_order_date_filters_old_and_new(self):
        from datetime import date, datetime
        today=date(2026,12,5)
        def rows(basis, start=None, end=None):
            return main.orders("operador",46,"todos","",1,start,end,dataPor=basis)["items"]
        selected=rows("importacao",today,today)
        self.assertEqual([r["item"] for r in selected],["501","502"])
        self.assertEqual(selected[0]["importadoEm"],datetime(2026,12,5,23,59))
        self.assertEqual(selected[0]["data"],date(2026,11,7))
        self.assertTrue(selected[1]["fusoIncerto"])
        self.assertEqual([r["item"] for r in rows("pedido",today,today)],["503","502"])
        self.assertEqual([r["item"] for r in rows("importacao")],["504","501","502","503"])
        self.assertIsNone(rows("importacao")[-1]["importadoEm"])
        with transaction() as c:
            c.execute("INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,dt_pedido) VALUES(46,505,'20261107')")
            self.assertLessEqual(abs(c.execute("""SELECT DATEDIFF(second,integrador_recebido_em,
                CONVERT(datetime2,(SYSUTCDATETIME() AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time'))
                FROM t_pedidos_ame2 WHERE id_origem_int=46 AND id_item_pedido=505""").fetchone()[0]),5)

    def test_cancel_batch_is_atomic_audited_and_retry_safe(self):
        exam=self.prepare(91)
        with transaction() as c:
            c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,iap_entregue)
                VALUES(7,92,0),(7,93,1),(7,94,0),(8,92,0)""")
        def cancel(ids, reason="Material não coletado", user="operador"):
            request=main.Cancelamento(origem=7,pedidos=[dict(item=k,exame=v) for k,v in ids.items()],motivo=reason)
            return main.cancel_orders(request,user)
        with self.assertRaises(HTTPException):
            cancel({92:None,91:None})
        with self.assertRaises(HTTPException):
            cancel({92:None,91:exam,93:None})
        with transaction() as c:
            c.execute("INSERT T_Blocos VALUES(?)",exam)
        with self.assertRaises(HTTPException):
            cancel({92:None,91:exam})
        with transaction() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM IntegradorPedidoCancelado WHERE item IN (91,92)").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT iap_id_exame FROM t_pedidos_ame2 WHERE id_origem_int=7 AND id_item_pedido=91").fetchone()[0],exam)
            c.execute("DELETE FROM T_Blocos WHERE ID_EXAME=?",exam)
        with self.assertRaises(HTTPException) as denied:
            cancel({92:None},user="sem_permissao")
        self.assertEqual(denied.exception.status_code,403)
        self.assertEqual(cancel({92:None,91:exam}),{"cancelados":2,"jaCancelados":0})
        self.assertEqual(cancel({92:None,91:exam},"Repetição"),{"cancelados":0,"jaCancelados":2})
        self.assertEqual(cancel({94:None}),{"cancelados":1,"jaCancelados":0})
        for status in ("abertos","reservados","pendentes","prontos","enviados","falhas","desassociados"):
            self.assertFalse(main.orders("operador",7,status,"",1,None,None,91)["items"])
        for item in (91,92,94):
            row=main.orders("operador",7,"cancelados","",1,None,None,item)["items"][0]
            self.assertEqual((row["statusEnvio"],row["exame"],row["canceladoPor"]),("CANCELADO",None,"operador"))
            events=[e for e in main.history("operador",7,item) if e["operacao"]=="CANCELAMENTO DO PEDIDO"]
            self.assertEqual([(e["motivo"],e["usuario"]) for e in events],[("Material não coletado","operador")])
        with transaction() as c:
            self.assertEqual(tuple(c.execute("SELECT No_Paciente,No_Medico FROM T_Exames WHERE Id_Exame=?",exam).fetchone()),(0,0))
            self.assertIsNone(c.execute("SELECT iap_status FROM t_pedidos_ame2 WHERE id_origem_int=8 AND id_item_pedido=92").fetchone()[0])
        with self.assertRaises(HTTPException),transaction() as c:
            op.reserve(c,7,[92],1,3,"operador")

    def test_page_then_identify_only_the_requested_row(self):
        with transaction() as c:
            c.execute("INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,BANCO_PORTA) VALUES(44,'Fila teste','Salutem',1,5432)")
            c.execute("SET IDENTITY_INSERT T_Pacientes ON; INSERT T_Pacientes(No_Paciente,Nome_Paciente,Data_Nascimento) VALUES(88,N'Paciente Único','20010101'),(89,N'Paciente Unico','20010101')")
            for item in range(2001,2044):
                c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,
                    dt_pedido,observacao_pedido) VALUES(44,?,N'Paciente Unico','20010101','20261205',N'Dados da fila')""",item)
            c.execute("UPDATE t_pedidos_ame2 SET cpf=N'00000000000',celular=N'19000000000',sexo=N'F' WHERE id_origem_int=44 AND id_item_pedido=2042")
            c.execute("INSERT Web_Salutem_PacienteVinculo(IntegracaoId,IdItemPedido,NoPaciente) VALUES(44,2042,88)")
        def page(number=1, item=None):
            return main.orders("operador",44,"abertos","",number,None,None,item)
        first, second = page(), page(2)
        self.assertTrue(first["proxima"])
        self.assertFalse(second["proxima"])
        self.assertEqual([int(r["item"]) for r in first["items"] + second["items"]], list(range(2043,2000,-1)))
        ambiguous = first["items"][0]
        self.assertEqual(ambiguous["correspondencias"],2)
        self.assertIsNone(ambiguous["noPaciente"])
        linked = page(item=2042)["items"]
        self.assertEqual(len(linked),1)
        self.assertEqual((linked[0]["cpf"],linked[0]["celular"],linked[0]["sexo"]),("00000000000","19000000000","F"))
        self.assertEqual((linked[0]["noPaciente"],linked[0]["correspondencias"],linked[0]["clinica"]),(88,1,"Dados da fila"))

    def test_patient_search_ranks_before_limiting_and_uses_the_typed_name(self):
        with transaction() as c:
            c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,cpf)
                VALUES(7,5400,N'Lívia de Farias','19960725','01234567890'),
                      (7,5401,N'Carlos Lusitano',NULL,NULL)""")
            c.execute("""SET IDENTITY_INSERT T_Pacientes ON; INSERT T_Pacientes(No_Paciente,Nome_Paciente,Data_Nascimento,CPF) VALUES
                (3001,N'Lívia de Farias','19960725',NULL),
                (3002,N'Livia Souza Fárias','19960725',NULL),
                (3003,N'Carlos Lusitano','19960725',NULL),
                (3004,N'Livia de Farias','19960726',NULL),
                (3005,N'Outro Cadastro','19900701','012.345.678-90'),
                (3006,N'Cadastro Vinculado',NULL,NULL)""")
            c.execute("INSERT Web_Salutem_PacienteVinculo(IntegracaoId,IdItemPedido,NoPaciente) VALUES(7,5400,3006)")
            c.execute("""WITH numeros AS (SELECT TOP(180) ROW_NUMBER() OVER(ORDER BY object_id) AS n
                FROM sys.all_objects)
                INSERT T_Pacientes(No_Paciente,Nome_Paciente,Data_Nascimento)
                SELECT 3100+n,N'Ana Teixeira '+CAST(n AS nvarchar(4)),'19960725' FROM numeros""")

        def lookup(query, item=5400):
            return main.patient_search("operador",7,item,query)["candidatos"]

        rows = lookup("  LIVIA DE FARIAS  ")
        self.assertEqual(len(rows),80)
        self.assertEqual([(r["noPaciente"],r["criterio"]) for r in rows[:2]],
                         [(3001,"nomeData"),(3002,"semelhanteData")])
        self.assertEqual(rows[0]["classificacao"],"OK")
        self.assertEqual(rows[1]["classificacao"],"POSSIVEIS")
        self.assertEqual(rows,lookup(""))
        reasons = {r["noPaciente"]:r["criterio"] for r in rows}
        self.assertEqual((reasons[3004],reasons[3005],reasons[3006]),("nome","cpf","vinculo"))
        self.assertEqual(rows[-1]["criterio"],"data")
        self.assertEqual(lookup("Livia de Fariass")[0]["noPaciente"],3001)
        edited = lookup("Carlos Lusitano")[0]
        self.assertEqual((edited["noPaciente"],edited["criterio"],edited["classificacao"]),
                         (3003,"nomeData","POSSIVEIS"))
        missing_birth = lookup("Carlos Lusitano",5401)[0]
        self.assertEqual((missing_birth["noPaciente"],missing_birth["criterio"]), (3003,"nome"))
        with self.assertRaises(HTTPException) as error:
            main.patient_search("operador",7,999999,"Carlos")
        self.assertEqual(error.exception.status_code,404)

    def test_batch_reservation_mixed_with_already_reserved(self):
        self.prepare(70)
        with transaction() as c:
            c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,dt_pedido,iap_conferido)
                 VALUES(7,71,N'Paciente Teste','20000101','20261205',1),(7,72,N'Paciente Teste','20000101','20261205',1)""")
            rows=op.reserve(c,7,[72,70,71],2,3,"operador")
            self.assertEqual([r["item"] for r in rows],["72","70","71"])
            self.assertEqual(list(map(tuple,c.execute("""SELECT item,unidade FROM IntegradorEvento
                WHERE operacao='RESERVA' AND item IN (70,71,72) ORDER BY item"""))),[(70,1),(71,2),(72,2)])

    def delivery(self,item):
        exam=self.prepare(item)
        with transaction() as c:
            c.execute("UPDATE T_Usuarios SET Senha_Usuario='teste' WHERE Id_Usuario='operador'")
            c.execute("UPDATE t_pedidos_ame2 SET prontuario=123 WHERE id_origem_int=7 AND id_item_pedido=?",item)
            c.execute("UPDATE T_Exames SET Laudo_Liberado=1,Data_Saida=GETDATE() WHERE Id_Exame=?",exam)
        return main.SimulateReport(origem=7,item=item,exame=exam,cenario="positivo")

    def test_scheduler_multiple_origins_resume_and_retry_without_transmission(self):
        from datetime import datetime
        from integracao import agenda,agendador
        today=datetime(2026,12,5,8,0)
        for origin,item in [(61,191),(62,192)]:
            self.delivery(item)
            with transaction() as c:
                c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,ENDPOINT_DEVOLUCAO)
                    VALUES(?,N'AME teste',N'Salutem',1,'https://ame.invalid/receber')""",origin)
                c.execute("UPDATE t_pedidos_ame2 SET id_origem_int=? WHERE id_origem_int=7 AND id_item_pedido=?",origin,item)
        decline=agenda.Schedule(horario="08:01",origens=[61,62],ativo=True,cenario="negativo")
        accept=agenda.Schedule(horario="08:02",origens=[61],ativo=True,cenario="positivo")
        with transaction() as c:
            slot=agenda.save(c,decline,"operador",today)["id"]
            agenda.save(c,accept,"operador",today)
        with self.assertRaises(HTTPException),transaction() as c:
            agenda.save(c,decline,"operador",today)
        with self.assertRaises(HTTPException),transaction() as c:
            agenda.save(c,decline,"sem_permissao",today)
        def drain(now):
            for _ in range(30):
                if not agendador.tick(now):
                    return
            self.fail("A execução não encerrou.")
        seen=[]
        def delphi(req):
            self.assertEqual((req.method,req.url.host,req.url.port),("POST","127.0.0.1",8088))
            seen.append(req.url.path)
            if req.url.path=="/api/v1/auth/login":
                return httpx.Response(200,json={"token":"teste"})
            self.assertEqual(req.url.path,"/api/v1/laudos/gerar-pdf")
            return httpx.Response(200,json={"id_exame":json.loads(req.content)["id_exame"],
                "mime_type":"application/pdf","pdf_base64":"JVBERi0xLjQ="})
        client=httpx.Client
        with patch.dict(os.environ,MedicalPdf__BaseUrl="http://127.0.0.1:8088"),patch.object(
                main.laudos.httpx,"Client",side_effect=lambda **kw:client(transport=httpx.MockTransport(delphi),**kw)):
            self.assertFalse(agendador.tick(today))
            now=today.replace(minute=1)
            self.assertTrue(agendador.tick(now))  # A fila persiste antes do primeiro PDF.
            drain(now)
            self.assertEqual(len(seen),4)
            runs=main.agenda_overview("operador")["execucoes"]
            self.assertEqual({r["origem"] for r in runs},{61,62})
            for r in runs:
                self.assertEqual((r["total"],r["falhas"],r["aceites"]),(1,1,0))
                self.assertIsNotNone(r["encerrada"])
                self.assertEqual(main.scheduled_items(r["id"],"operador",0)["items"][0]["estado"],"FALHA")
            now=today.replace(minute=2)
            drain(now)
            self.assertFalse(agendador.tick(now))
            self.assertEqual(len(seen),6)
        with transaction() as c:
            statuses=c.execute("""SELECT origem,estado,http_status,simulado FROM IntegradorEnvioSalutem
                WHERE execucao IS NOT NULL ORDER BY origem,id""").fetchall()
            self.assertEqual(list(map(tuple,statuses)),[(61,"FALHA",422,True),(61,"ENVIADO",200,True),(62,"FALHA",422,True)])
            updated=decline.model_copy(update={"id":slot,"versao":1,"ativo":False,"origens":[62]})
            agenda.save(c,updated,"operador",now)
        with self.assertRaises(HTTPException),transaction() as c:
            agenda.save(c,updated,"operador",now)
        self.assertIn("SIMULAÇÃO AGENDADA",[r["operacao"] for r in main.history("operador",61,191)])
        self.assertTrue(main.orders("operador",62,"prontos","",1,None,None,192)["items"])
        # Uma parada de vários dias recupera só a última ocorrência de cada horário ativo.
        drain(datetime(2026,12,8,9))
        runs=main.agenda_overview("operador")["execucoes"]
        self.assertEqual(len(runs),4)
        self.assertEqual((runs[0]["origem"],runs[0]["total"],runs[0]["prevista"]),(61,0,datetime(2026,12,8,8,2)))

    def test_simulated_refusal_then_acceptance_only_calls_delphi(self):
        body=self.delivery(80)
        allowed=["/api/v1/auth/login","/api/v1/laudos/gerar-pdf"]
        seen=[]
        pdf=b"%PDF-1.4"
        client=httpx.Client
        def backend(request):
            self.assertEqual((request.url.host,request.url.port),("127.0.0.1",8088))
            seen.append(request.url.path)
            self.assertIn(request.url.path,allowed)
            if request.url.path==allowed[0]:
                return httpx.Response(200,json={"token":"teste"})
            return httpx.Response(200,json={"id_exame":body.exame,"mime_type":"application/pdf","pdf_base64":"JVBERi0xLjQ="})

        def rows(status):
            return main.orders("operador",7,status,"",1,None,None,80)["items"]

        with transaction() as c:
            c.execute("""UPDATE t_config_integracoes SET ENDPOINT_DEVOLUCAO='https://ame.invalid/receber',
                ENDPOINT_LOGIN=NULL,ENDPOINT_SENHA=NULL WHERE id_origem_int=7""")
        with patch.dict(os.environ,MedicalPdf__BaseUrl="http://127.0.0.1:8088"),patch.object(
                main.laudos.httpx,"Client",side_effect=lambda **kw:client(transport=httpx.MockTransport(backend),**kw)):
            self.assertEqual(main.prepare_simulation("operador",7,80,body.exame),{"simulado":True,"prontuario":"123"})
            result=main.simulate_report(body.model_copy(update={"cenario":"negativo"}),"operador")
            self.assertEqual((result["simulado"],result["estado"],result["http_status"]),(True,"FALHA",422))
            self.assertEqual([r["item"] for r in rows("prontos")],["80"])
            self.assertTrue(rows("falhas")[0]["envioSimulado"])
            self.assertFalse(rows("falhas")[0]["enviado"])
            with transaction() as c:
                self.assertEqual(tuple(c.execute("""SELECT iap_status,ISNULL(iap_entregue,0),iap_data_entrega
                    FROM t_pedidos_ame2 WHERE id_origem_int=7 AND id_item_pedido=80""").fetchone()),(None,False,None))
                self.assertEqual(c.execute("SELECT COUNT(*) FROM T_log_caderno WHERE id_exame=?",body.exame).fetchone()[0],0)
            self.assertEqual(seen,allowed)
            result=main.simulate_report(body,"operador")
            self.assertEqual((result["simulado"],result["estado"],result["http_status"]),(True,"ENVIADO",200))
            with self.assertRaises(HTTPException):
                main.simulate_report(body,"operador")
            self.assertEqual(main.sent_report("operador",7,80,body.exame).body,pdf)
        self.assertEqual(seen,allowed*2)
        self.assertFalse(rows("prontos"))
        self.assertFalse(rows("falhas"))
        self.assertTrue(rows("enviados")[0]["envioSimulado"])
        with transaction() as c:
            row=c.execute("""SELECT iap_status,iap_entregue,iap_resp_entrega,CONVERT(nvarchar(max),iap_obs_entrega),iap_data_entrega
                FROM t_pedidos_ame2 WHERE id_origem_int=7 AND id_item_pedido=80""").fetchone()
            self.assertEqual(tuple(row)[:3],("OK",True,"operador"))
            self.assertEqual(json.loads(row[3]),main.laudos.envelope(80,123,pdf))
            self.assertIsNotNone(row[4])
            logs=c.execute("SELECT usuario,alteracao FROM T_log_caderno WHERE id_exame=?",body.exame).fetchall()
            self.assertEqual(list(map(tuple,logs)),[("operador","Entrega simulada via Salutem")])
            self.assertEqual(c.execute("SELECT entregue_em FROM T_Exames WHERE id_exame=?",body.exame).fetchone()[0],"INTEGRACAO")
            attempts=c.execute("SELECT simulado,estado,http_status,usuario,pdf FROM IntegradorEnvioSalutem WHERE item=80 ORDER BY id")
            self.assertEqual(list(map(tuple,attempts)),[(True,"FALHA",422,"operador",pdf),(True,"ENVIADO",200,"operador",pdf)])
        history=main.history("operador",7,80)
        self.assertEqual(sum(r["operacao"]=="SIMULAÇÃO DE ENVIO" for r in history),2)

    def test_ready_filter_before_pagination_and_delivery_guards(self):
        # Um exame arquivado liberado, depois de mais de uma página de pedidos sem laudo.
        with transaction() as c:
            c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo)
                VALUES (45,'AME Teste','Salutem',1)""")
            c.execute("""WITH novos AS (SELECT TOP (50) ROW_NUMBER() OVER (ORDER BY object_id) AS n FROM sys.all_objects)
                INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,dt_pedido)
                SELECT 45,n,'20261205' FROM novos""")
            c.execute("""UPDATE t_pedidos_ame2 SET iap_id_exame='B2611001',prontuario=123,
                dt_nascimento='20000101',nm_paciente=N'Paciente Teste' WHERE id_origem_int=45 AND id_item_pedido=1""")
            c.execute("""INSERT T_Arq_Exames(Id_Exame,No_Paciente,Laudo_Liberado,Data_Saida)
                VALUES('B2611001',13,1,'20261205')""")
        def ready():
            return main.orders("operador",45,"prontos","",1,None,None)
        page=ready()
        self.assertEqual(([r["item"] for r in page["items"]],page["proxima"]),(["1"],False))
        self.assertFalse(main.orders("operador",45,"prontos","Outro nome",1,None,None)["items"])
        for field, blocked, released in [("Laudo_Liberado",0,1),("Data_Saida",None,"20261205"),
                                        ("auditoria",1,0),("oculta_paciente",1,0),("No_Paciente",0,13)]:
            with transaction() as c:
                c.execute(f"UPDATE T_Arq_Exames SET {field}=? WHERE Id_Exame='B2611001'",blocked)
            self.assertFalse(ready()["items"],field)
            with transaction() as c:
                c.execute(f"UPDATE T_Arq_Exames SET {field}=? WHERE Id_Exame='B2611001'",released)
        with transaction() as c:
            c.execute("INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,iap_id_exame) VALUES(7,15101,'B2611001')")
        self.assertFalse(ready()["items"])
        with transaction() as c:
            c.execute("DELETE t_pedidos_ame2 WHERE id_origem_int=7 AND id_item_pedido=15101")
            c.execute("""INSERT IntegradorEnvioSalutem(origem,item,exame,prontuario,destino,estado,usuario,detalhe)
                VALUES(45,1,'B2611001',123,'teste','A_CONFIRMAR','operador','Pendente')""")
        self.assertFalse(ready()["items"])

    def test_review_legacy_uncertain_delivery(self):
        body=self.delivery(81)
        with transaction() as c:
            c.execute("""INSERT dbo.IntegradorEnvioSalutem(origem,item,exame,usuario,prontuario,destino,estado,detalhe,pdf)
                VALUES(7,81,?,'operador',123,'ame.invalid','A_CONFIRMAR','Resposta desconhecida.',?)""",body.exame,b"%PDF-test")
            c.execute("UPDATE dbo.t_pedidos_ame2 SET iap_status='ENVIO WEB' WHERE id_origem_int=7 AND id_item_pedido=81")
        row=main.orders("operador",7,"falhas","",1,None,None,81)["items"][0]
        self.assertFalse(row["envioSimulado"])
        with self.assertRaises(HTTPException):
            main.simulate_report(body,"operador")
        review=main.ReviewDelivery(**body.model_dump(),tentativa=row["tentativaEnvio"],recebido=True,motivo="Recebimento confirmado no teste")
        self.assertEqual(main.review_delivery(review,"operador")["estado"],"ENVIADO")
        self.assertEqual(main.sent_report("operador",7,81,body.exame).body,b"%PDF-test")
        with self.assertRaises(HTTPException):
            main.review_delivery(review,"operador")
        self.assertIn("CONFERÊNCIA DE ENTREGA",[r["operacao"] for r in main.history("operador",7,81)])

    def test_audit_and_delphi_failure_prevent_delivery(self):
        body=self.delivery(82)
        with transaction() as c:
            c.execute("UPDATE T_Exames SET auditoria=1 WHERE Id_Exame=?",body.exame)
        with patch.object(main.laudos,"generate",side_effect=HTTPException(502,"Gerador indisponível.")) as gen:
            with self.assertRaises(HTTPException):
                main.simulate_report(body,"operador")
            gen.assert_not_called()
            with transaction() as c:
                c.execute("UPDATE T_Exames SET auditoria_baixa=1 WHERE Id_Exame=?",body.exame)
            with self.assertRaises(HTTPException):
                main.simulate_report(body,"operador")
            gen.assert_called_once()
        row=main.orders("operador",7,"falhas","",1,None,None,82)["items"][0]
        self.assertEqual((row["envioEstado"],row["envioSimulado"],row["enviado"]),("FALHA",True,0))

    def test_reserva_cadastros_por_crm_nome_e_convenio(self):
        from integracao import cadastros_reserva as cad
        with transaction() as c:
            c.execute("INSERT T_Medicos VALUES (41001,N'Outro solicitante',91001),(41002,N'Nome repetido',91002),(41003,N'Nome repetido',91002)")
            c.execute("INSERT T_Convenios VALUES (41001,N'Convênio teste'),(41002,N'Convênio repetido'),(41003,N'Convênio repetido')")
            self.assertEqual(cad.medico(c,'CRM 091001-SP','Médico Teste'),41001)
            self.assertEqual(cad.medico(c,'91002',' medico teste '),23)
            self.assertEqual(cad.medico(c,None,'Nome repetido'),0)
            self.assertEqual(cad.convenio(c,' convenio teste '),41001)
            self.assertIsNone(cad.convenio(c,'Convênio repetido'))
            self.assertIsNone(cad.convenio(c,'Desconhecido'))

            c.execute("""INSERT dbo.t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,
                    dt_pedido,iap_conferido,nm_medico,crm_medico,convenio,integrador_recebido_em)
                VALUES(7,41001,'Paciente Teste','20000101','20261001',1,'Médico Teste','091001','Convenio teste','20261129')""")
            exame=op.reserve(c,7,[41001],1,3,'operador')[0]['exame']
            ficha=c.execute("SELECT No_Medico,No_Convenio,CONVERT(char(8),Data_Entrada,112) FROM dbo.T_Exames WHERE Id_Exame=?",exame).fetchone()
            self.assertEqual(tuple(ficha),(41001,41001,'20261129'))

    def test_stages_are_independent(self):
        exam=self.prepare(31)
        with transaction() as c:
            op.reserve(c,7,[31],2,3,"operador")
            row=c.execute("SELECT unidade_reserva,unidade_entrada,unidade_execucao,Data_Entrada FROM T_Exames WHERE Id_Exame=?",exam).fetchone()
            self.assertEqual(tuple(row[:3]),(1,None,None))
            entrada=c.execute('SELECT CAST(integrador_recebido_em AS datetime) FROM t_pedidos_ame2 WHERE id_origem_int=7 AND id_item_pedido=31').fetchval()
            self.assertIsNotNone(entrada)
            self.assertEqual(row[3],entrada)
            op.register_unit(c,7,31,exam,"entrada",2,None,"operador")
            op.register_unit(c,7,31,exam,"execucao",1,None,"operador")
        with self.assertRaises(HTTPException),transaction() as c:
            op.unlink(c,7,31,exam,"teste","operador")
        with transaction() as c:
            self.assertEqual(c.execute("SELECT No_Paciente FROM T_Exames WHERE Id_Exame=?",exam).fetchone()[0],13)

    def test_cancel_preserves_exam_resets_patient_and_doctor_and_reopens_order(self):
        exam=self.prepare(32)
        with transaction() as c:
            op.unlink(c,7,32,exam,"Pedido incorreto","operador")
            op.unlink(c,7,32,exam,"Repetição","operador")
            self.assertEqual(tuple(c.execute("""SELECT No_Paciente,No_Medico,unidade_reserva
                FROM T_Exames WHERE Id_Exame=?""",exam).fetchone()),(0,0,1))
            self.assertIsNone(c.execute("SELECT Dados_Clinicos FROM T_Exames_Anato WHERE Id_Exame=?",exam).fetchone()[0])
            self.assertEqual(tuple(c.execute("SELECT iap_id_exame,iap_conferido FROM t_pedidos_ame2 WHERE id_origem_int=7 AND id_item_pedido=32").fetchone()),(None,False))
            self.assertEqual(c.execute("SELECT COUNT(*) FROM IntegradorEvento WHERE item=32 AND operacao='DESASSOCIACAO'").fetchone()[0],1)
        rows=main.orders("operador",7,"desassociados","",1,None,None)["items"]
        self.assertIn("32",[r["item"] for r in rows])

    def test_rollback_and_shared_exam(self):
        exam=self.prepare(33)
        with transaction() as c:
            c.execute("INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,iap_id_exame) VALUES(8,333,?)",exam)
        with self.assertRaises(HTTPException),transaction() as c:
            op.unlink(c,7,33,exam,"teste","operador")
        with transaction() as c:
            self.assertEqual(c.execute("SELECT No_Paciente FROM T_Exames WHERE Id_Exame=?",exam).fetchone()[0],13)

    def test_cleanup_rolls_back_if_last_audit_write_fails(self):
        exam=self.prepare(35)
        with self.assertRaises(RuntimeError),transaction() as c,patch.object(op,"event",side_effect=RuntimeError("falha sintética")):
            op.unlink(c,7,35,exam,"teste rollback","operador")
        with transaction() as c:
            self.assertEqual(tuple(c.execute("SELECT No_Paciente,No_Medico FROM T_Exames WHERE Id_Exame=?",exam).fetchone()),(13,23))
            self.assertEqual(c.execute("SELECT iap_id_exame FROM t_pedidos_ame2 WHERE id_origem_int=7 AND id_item_pedido=35").fetchone()[0],exam)
            self.assertTrue(c.execute("SELECT Dados_Clinicos FROM T_Exames_Anato WHERE Id_Exame=?",exam).fetchone()[0])

    def test_material_blocks_cleanup(self):
        exam=self.prepare(36)
        with transaction() as c:
            c.execute("INSERT T_Blocos VALUES(?)", exam)
        with self.assertRaises(HTTPException),transaction() as c:
            op.unlink(c,7,36,exam,"teste material","operador")

    def test_printable_datamatrix_lot(self):
        from integracao.labels import Layout
        from uuid import UUID
        exam=self.prepare(34)
        body=main.LabelRun(origem=7,pedidos=[main.Binding(origem=7,item=34,exame=exam)],
              layout=Layout(modelo="0925",esquerda=7,topo=5,intervalo_x=1.5,intervalo_y=1,posicao=225))
        response=main.label_run(body,"operador")
        self.assertTrue(response.body.startswith(b"%PDF"))
        confirmation=main.Confirmation(origem=7,lote=UUID(response.headers["x-lote"]))
        main.confirm_labels(confirmation,"operador")
        self.assertIn("ETIQUETA CONFIRMADA",[r["operacao"] for r in main.history("operador",7,34)])

    def test_label_queues_follow_current_binding_and_physical_confirmation(self):
        from datetime import date
        from uuid import UUID
        from integracao.labels import Layout
        with transaction() as c:
            c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo)
                VALUES(88,'Etiquetas A','Salutem',1),(89,'Etiquetas B','Salutem',1)""")
            c.execute("INSERT T_Usuarios(Id_Usuario,ativo,p_reserva_exame,p_integracao) VALUES('etiquetador',1,1,1)")
            c.executemany("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,iap_id_exame,dt_pedido)
                VALUES(88,?,?,'20261101')""",[(i,f"B28{i:05}") for i in range(1,45)])
            c.execute("""INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,iap_id_exame,iap_status)
                VALUES(88,45,NULL,NULL),(88,46,'B2800046','CANCELADO'),(89,1,'B2800001',NULL)""")
            c.execute("""INSERT IntegradorEtiqueta(lote,origem,item,exame,usuario,confirmada)
                VALUES(NEWID(),89,1,'B2800001','operador',GETUTCDATE()),
                      (NEWID(),88,1,'B2899999','operador',GETUTCDATE())""")

        def queue(status, page=1, **opts):
            return main.orders("operador",88,"etiquetas_"+status,opts.pop("busca",""),page,**opts)
        pending=queue("pendentes")
        self.assertTrue(pending["proxima"])
        self.assertEqual(len(pending["items"]),40)
        self.assertEqual([r["item"] for r in queue("pendentes",2)["items"]],["4","3","2","1"])
        self.assertFalse(queue("impressas")["items"])

        layout=Layout(modelo="0718",esquerda=7,topo=5,intervalo_x=2,intervalo_y=1,posicao=1)
        rows=[main.Binding(origem=88,item=i,exame=f"B28{i:05}") for i in (1,2)]
        request=main.LabelRun(origem=88,pedidos=rows,layout=layout,novasVias=[])
        def generate(body):
            return main.Confirmation(origem=88,lote=UUID(main.label_run(body,"operador").headers["x-lote"]))
        lot=generate(request)
        self.assertEqual(queue("pendentes",item=1)["items"][0]["etiquetaLotePendente"].lower(),str(lot.lote))
        self.assertFalse(queue("impressas")["items"])
        with self.assertRaises(HTTPException):
            generate(request)
        one=lot.model_copy(update={"item":1})
        with self.assertRaises(HTTPException):
            main.confirm_labels(one,"etiquetador")
        main.confirm_labels(one,"operador")
        main.confirm_labels(one,"operador")
        self.assertEqual([r["item"] for r in queue("impressas")["items"]],["1"])
        self.assertFalse(queue("pendentes",item=1)["items"])
        self.assertTrue(queue("pendentes",item=2)["items"])
        main.confirm_labels(lot,"operador")

        with transaction() as c:
            c.execute("""UPDATE IntegradorEtiqueta SET confirmada=CASE item
                WHEN 1 THEN '2026-12-06T02:59:00' ELSE '2026-12-06T03:00:00' END WHERE lote=?""",str(lot.lote))
        today=date(2026,12,5)
        filtered=queue("impressas",inicio=today,fim=today,dataPor="impressao")["items"]
        self.assertEqual([r["item"] for r in filtered],["1"])
        self.assertEqual(filtered[0]["etiquetaImpressaPor"],"operador")
        self.assertEqual([r["item"] for r in queue("impressas",dataPor="impressao")["items"]],["2","1"])
        repeat=generate(request.model_copy(update={"pedidos":rows[:1],"novasVias":[1],"motivo":"Etiqueta danificada"}))
        self.assertTrue(queue("impressas",item=1)["items"][0]["etiquetaLotePendente"])
        with transaction() as c:
            c.execute("UPDATE t_pedidos_ame2 SET iap_id_exame=NULL WHERE id_origem_int=88 AND id_item_pedido=1")
        with self.assertRaises(HTTPException):
            main.confirm_labels(repeat,"operador")
        self.assertFalse(queue("impressas",item=1)["items"])
        self.assertEqual([e["operacao"] for e in main.history("operador",88,1)].count("ETIQUETA CONFIRMADA"),2)

    def test_reprint_reason_audits_each_confirmed_exam_once(self):
        from datetime import timedelta
        from uuid import UUID
        layout=main.labels.Layout(esquerda=7,topo=5,intervalo_x=2,intervalo_y=1,posicao=1)
        items=[main.Binding(origem=7,item=i,exame=self.prepare(i)) for i in (961,962,963)]
        reason="Rolo d'etiquetas danificado"
        def request(rows,**opts):
            return main.LabelRun(origem=7,pedidos=rows,layout=layout,**opts)
        def generate(rows,user,**opts):
            response=main.label_run(request(rows,**opts),user)
            return main.Confirmation(origem=7,lote=UUID(response.headers["x-lote"]))
        original=generate(items[:2],"operador")
        main.confirm_labels(original,"operador")
        with transaction() as c:
            c.execute("INSERT T_Usuarios(Id_Usuario,ativo,p_reserva_exame,p_integracao) VALUES('impressao',1,1,1)")
        for opts in ({}, {"novasVias":[961,962],"motivo":"  "}):
            with self.assertRaises(HTTPException) as exc:
                generate(items,"impressao",**opts)
            self.assertEqual(exc.exception.status_code,422)
        mixed=generate(items,"impressao",novasVias=[961,962],motivo=" "+reason+" ")
        def audit():
            with transaction() as c:
                return c.execute("""SELECT log.id_exame,log.usuario,log.alteracao,log.data,l.confirmada
                    FROM T_log_caderno log JOIN IntegradorEtiqueta l ON l.exame=log.id_exame
                    WHERE l.lote=? ORDER BY log.id_exame""",str(mixed.lote)).fetchall()
        self.assertEqual(audit(),[])
        partial=mixed.model_copy(update={"item":961})
        with self.assertRaises(HTTPException):
            main.confirm_labels(partial,"operador")
        main.confirm_labels(partial,"impressao")
        self.assertEqual([r[0] for r in audit()],[items[0].exame])
        main.confirm_labels(mixed,"impressao")
        main.confirm_labels(mixed,"impressao")
        rows=audit()
        self.assertEqual([tuple(r)[:3] for r in rows],[(x.exame,"impressao","Reimpressão de etiqueta. Motivo: "+reason) for x in items[:2]])
        for row in rows:
            self.assertLess(abs(row[4]-timedelta(hours=3)-row[3]),timedelta(milliseconds=4))
        for x in items:
            events=[e for e in main.history("operador",7,x.item) if e["usuario"]=="impressao"]
            self.assertEqual(len(events),2)
            if x.item==963:
                self.assertTrue(all(e["motivo"] is None for e in events))
            else:
                self.assertEqual({e["operacao"] for e in events},{"REIMPRESSÃO SOLICITADA","REIMPRESSÃO CONFIRMADA"})
                self.assertTrue(all(e["motivo"]==reason for e in events))

    def test_pending_reprint_before_migration_requests_reason_on_confirmation(self):
        from uuid import UUID
        self.prepare(964)
        lot=main.Confirmation(origem=7,lote=UUID("99999999-0000-0000-0000-000000000964"))
        row=main.orders("operador",7,"todos","",1,None,None,964)["items"][0]
        self.assertTrue(row["etiquetaReimpressao"])
        self.assertIsNone(row["etiquetaMotivo"])
        with self.assertRaises(HTTPException) as exc:
            main.confirm_labels(lot,"operador")
        self.assertEqual(exc.exception.status_code,422)
        main.confirm_labels(lot.model_copy(update={"motivo":"Falha no avanço"}),"operador")
        main.confirm_labels(lot,"operador")
        with transaction() as c:
            self.assertEqual([r[0] for r in c.execute("SELECT alteracao FROM T_log_caderno WHERE id_exame='B2600964'")],
                             ["Reimpressão de etiqueta. Motivo: Falha no avanço"])

    def test_unimed_mysql_import_confirm_and_reserve_three_items_twice(self):
        import pymysql
        from concurrent.futures import ThreadPoolExecutor
        password=os.environ['MYSQL_CI_PASSWORD']
        db=dict(host='127.0.0.1',database='unimed_iap',user='origem_ci',password=password)
        payload=dict(paciente='Paciente Teste',dtNascimento='2000-01-01',sexo='F',atendimento=141,
                     nrCpf='',telefone='19000000000',naturezaMaterial='Material fictício',
                     medicoSolicitante='Médico de teste',crmSolicitante='001234',
                     itens=[dict(codigoPai=90,codigo=n,descricao=f'Item {n}') for n in (1,2,3)])
        for _ in range(60):
            try:
                cn=pymysql.connect(**db,autocommit=True)
                break
            except pymysql.MySQLError:
                time.sleep(1)
        else: self.fail('MySQL descartável indisponível.')
        with cn,cn.cursor() as cur:
            cur.execute("""CREATE TABLE receipts(id INT PRIMARY KEY,paciente VARCHAR(100),atendimento INT,
                received_at DATETIME(3),payload JSON,imported_at DATETIME NULL)""")
            for receipt,items in [(541,payload['itens']),(542,payload['itens'][:1]),(543,[payload['itens'][0]]*2)]:
                cur.execute("""INSERT receipts VALUES(%s,'Paciente Teste',141,'2026-12-04 23:19:12.123',%s,NULL)""",
                            (receipt,json.dumps(dict(payload,itens=items))))
        with transaction() as c:
            c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,BANCO_IP,BANCO_PORTA,
                BANCO_DATABASE,BANCO_USER,BANCO_SENHA,ORIGEM,PROCEDENCIA) VALUES
                (85,'Unimed Piracicaba','MV',1,'127.0.0.1',3306,'unimed_iap','origem_ci',?,'17','Unimed')""",password)
        import subprocess
        import sys
        from pathlib import Path
        from integracao import mysql_unimed
        # Mesmo modo de execução por stdin usado pelo script no contêiner já instalado.
        script=Path(mysql_unimed.__file__).read_text()
        probe=subprocess.run([sys.executable,'-'],input=script,capture_output=True,text=True,timeout=20)
        self.assertEqual(probe.returncode,0,probe.stdout)
        self.assertIn('SELECT em receipts OK',probe.stdout)
        with transaction() as c:
            c.execute("UPDATE t_config_integracoes SET BANCO_SENHA='credencial_ficticia_invalida' WHERE id_origem_int=85")
        with self.assertRaises(HTTPException) as failure:
            main.unimed_receipts(85,'operador',None,'')
        self.assertEqual(failure.exception.status_code,503)
        self.assertIn('conexão, MySQL 1045',failure.exception.detail)
        self.assertNotIn('credencial_ficticia',failure.exception.detail)
        with transaction() as c:
            c.execute('UPDATE t_config_integracoes SET BANCO_SENHA=? WHERE id_origem_int=85',password)
        self.assertEqual(main.unimed_receipts(85,'operador',None,'141')['items'][0]['item'],'543')
        with self.assertRaises(HTTPException):
            main.unimed_import(7,541,'operador')
        self.assertEqual(main.orders('operador',85,'todos','',1,None,None)['items'],[])
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:main.unimed_import(85,541,'operador'),range(2)))
        self.assertEqual(sorted(r['novo'] for r in results),[False,True])
        self.assertEqual([r['itens'] for r in results],[3,3])
        for receipt in (542,543):
            with self.assertRaises(HTTPException): main.unimed_import(85,receipt,'operador')
        res=main.UnimedReservation(paciente=13,unidade=2,tipo=3)
        with self.assertRaises(HTTPException): main.unimed_reserve(85,541,res,'operador')
        self.assertEqual(main.unimed_candidates(85,541,'operador','Paciente Teste')['candidatos'][0]['noPaciente'],13)
        main.unimed_confirm(85,541,main.UnimedPatient(anterior=0,paciente=13),'operador')
        with ThreadPoolExecutor(2) as pool:
            first,second=pool.map(lambda _:main.unimed_reserve(85,541,res,'operador'),range(2))
        self.assertEqual(first,second)
        self.assertEqual(len(set(first['exames'])),3)
        self.assertFalse(main.unimed_import(85,541,'operador')['novo'])
        with transaction() as c:
            for exam in first['exames']:
                self.assertEqual(c.execute('SELECT No_Medico FROM T_Exames WHERE Id_Exame=?',exam).fetchval(),23)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM IntegradorPedido WHERE origem=85').fetchval(),1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM IntegradorPedidoItem WHERE origem=85').fetchval(),3)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM IntegradorEvento WHERE origem=85 AND operacao='RESERVA'").fetchval(),3)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM T_Unimed_Recebimentos WHERE IdRecebimento IN (542,543)').fetchval(),0)
        orders=main.unimed_orders(85,'operador',None,'141','reservados')['items']
        self.assertEqual(len(orders),1)
        self.assertTrue(orders[0]['conferido'])
        self.assertEqual([i['reserva'] for i in orders[0]['itens']],[2]*3)
        self.assertEqual([i['codigo'] for i in orders[0]['itens']],['1','2','3'])
        self.assertEqual(main.unimed_orders(85,'operador',None,'','pendentes')['items'],[])
        self.assertTrue(main.unimed_receipts(85,'operador',None,'541')['items'][0]['importado'])
        with pymysql.connect(**db) as cn,cn.cursor() as cur:
            cur.execute('SELECT COUNT(*) FROM receipts WHERE imported_at IS NOT NULL')
            self.assertEqual(cur.fetchone()[0],0)
        self.exercise_unimed_operations(db,payload)

    def exercise_unimed_operations(self,db,payload):
        import pymysql
        from datetime import datetime
        from types import SimpleNamespace
        from integracao import agenda,agendador,importador,agenda_importacao,labels
        def queue(status,search=''):
            return main.orders('operador',85,status,search,1,None,None)['items']
        rows=sorted(queue('reservados','541'),key=lambda r:r['codigo'])
        self.assertEqual([(r['pedido'],r['codigoPai'],r['codigo']) for r in rows],[('541','90',str(i)) for i in (1,2,3)])
        self.assertTrue(all((r['medico'],r['crmSolicitante'])==('Médico de teste','001234') for r in rows))
        binding=[main.Binding(origem=85,item=r['item'],exame=r['exame']) for r in rows]
        layout=labels.Layout(modelo='0925',esquerda=0,topo=0,intervalo_x=0,intervalo_y=0,posicao=1)
        def label(motivo=None):
            pdf=main.label_run(main.LabelRun(origem=85,pedidos=binding[:2],layout=layout,motivo=motivo),'operador')
            return main.Confirmation(lote=pdf.headers['x-lote'],origem=85)
        main.confirm_labels(label(),'operador')
        with self.assertRaises(HTTPException): label()
        main.confirm_labels(label('Teste de segunda via'),'operador')
        self.assertEqual(len(queue('etiquetas_impressas')),2)
        self.assertEqual(len(queue('etiquetas_pendentes')),1)
        b=binding[0]
        self.assertTrue(any(ev['motivo']=='Teste de segunda via' for ev in main.history('operador',85,b.item)))
        for stage,unit in [('entrada',1),('execucao',2)]:
            main.change(main.UnitChange(**b.model_dump(),etapa=stage,unidade=unit,anterior=None),'operador')
        def unlink(i):
            main.unlink(main.Unlink(**binding[i].model_dump(),motivo='Revisão da reserva'),'operador')
        with self.assertRaises(HTTPException): unlink(0)
        unlink(1)
        self.assertTrue(queue('desassociados')[0]['conferido'])
        self.assertEqual(len(queue('desassociados')),1)
        self.assertEqual(len(queue('reservados')),2)
        preview=main.unimed_cancellation_preview(85,main.ReceiptSelection(pedidos=[541]),'operador')
        self.assertEqual(len(preview),3)
        def cancel(indices):
            return main.cancel_orders(main.Cancelamento(origem=85,motivo='Material não recebido',pedidos=[
                dict(item=binding[i].item,exame=None if i==1 else binding[i].exame) for i in indices]),'operador')
        with self.assertRaises(HTTPException): cancel([2,0])
        self.assertEqual(queue('cancelados'),[])
        self.assertEqual(cancel([1,2])['cancelados'],2)
        self.assertEqual(len(queue('cancelados')),2)
        self.assertTrue(all(r['conferido'] and r['vinculo']==13 for r in queue('todos','541')))
        with transaction() as c:
            self.assertEqual(tuple(c.execute('SELECT No_Paciente,No_Medico FROM T_Exames WHERE Id_Exame=?',binding[2].exame).fetchone()),(0,0))
            c.execute("UPDATE T_Exames SET Data_Saida=GETDATE(),Laudo_Liberado=1 WHERE Id_Exame=?",b.exame)
            c.execute("UPDATE T_Usuarios SET Senha_Usuario='ficticia' WHERE Id_Usuario='operador'")
        self.assertEqual([r['exame'] for r in queue('prontos')],[b.exame])
        with patch.object(main.laudos,'generate',return_value=b'%PDF-ci'), patch.dict(os.environ,UNIMED_AUTHORIZATION='teste'), patch.object(main.laudos,'post_unimed',side_effect=[('FALHA',422,'Recusado'),('ENVIADO',200,'Aceito')]) as post:
            with self.assertRaises(HTTPException):
                main.simulate_report(main.SimulateReport(**b.model_dump(),cenario='negativo'),'operador')
            main.send_unimed_report(b,'operador')
            self.assertEqual(len(queue('falhas')),1)
            now=datetime(2026,12,5,0,1)
            with transaction() as c:
                cfg=agenda.Schedule(horario='00:02',origens=[85],unimedReal=True,ativo=True,cenario='positivo')
                slot=agenda.save(c,cfg,'operador',now)['id']
                agendador.enqueue_due(c,now.replace(minute=2))
                run=c.execute('SELECT id,origem,responsavel,cenario,preparada,unimed_real FROM IntegradorAgendaExecucao WHERE agenda=?',slot).fetchone()
                agendador.prepare(c,run)
                self.assertEqual(c.execute('SELECT item FROM IntegradorAgendaItem WHERE execucao=?',run.id).fetchval(),b.item)
            main.laudos.send_unimed(b,'operador',run=run.id)
            self.assertEqual(post.call_count,2)
        self.assertEqual(queue('prontos'),[])
        self.assertEqual(queue('enviados')[0]['exame'],b.exame)
        self.assertEqual(main.sent_report('operador',85,b.item,b.exame).body,b'%PDF-ci')
        with pymysql.connect(**db,autocommit=True) as cn,cn.cursor() as cur:
            new=dict(payload,paciente='NOVO PACIENTE UNIMED',itens=[dict(codigo=n,codigoPai=9921,descricao='Material novo') for n in (1,2)])
            cur.execute("INSERT receipts VALUES(545,'NOVO PACIENTE UNIMED',141,NOW(),%s,NULL)",json.dumps(new))
        with transaction() as c:
            agenda_importacao.save(c,agenda_importacao.Settings(origem=85,versao=0,ativo=True,intervalo=7,horarios=['15:05']),'operador')
            runid=agenda_importacao.run_now(c,85,'operador')['id']
            run=c.execute('SELECT id,origem,ultimo_item,solicitante FROM IntegradorImportacaoExecucao WHERE id=?',runid).fetchone()
        importador.import_orders(run)
        with transaction() as c:
            counts=c.execute('SELECT novos,existentes,rejeitados FROM IntegradorImportacaoExecucao WHERE id=?',run.id).fetchone()
            self.assertEqual(tuple(counts),(1,1,2))
        self.assertEqual(len(main.unimed_receipt_items(85,545,'operador')),2)
        newrow,sibling=queue('pendentes','545')
        self.assertEqual(newrow['pedido'],sibling['pedido'])
        newbody=main.NewPatient(nome='NOVO PACIENTE UNIMED',nascimento='2000-01-01',sexo=1)
        pat=main.unimed_create_order_patient(85,545,newbody,'operador')['noPaciente']
        self.assertTrue(all(r['conferido'] and r['vinculo']==pat for r in queue('pendentes','545')))
        with self.assertRaises(HTTPException):
            main.unimed_create_patient(85,int(newrow['item']),newbody,'operador')
        with transaction() as c:
            self.assertEqual(c.execute('SELECT Nome_Paciente FROM T_Pacientes WHERE No_Paciente=?',pat).fetchval(),'Novo Paciente Unimed')
        main.unimed_item_conference(85,int(newrow['item']),main.UnimedConference(anterior=pat,paciente=pat,conferido=False),'operador')
        self.assertTrue(all(not r['conferido'] and r['vinculo']==pat for r in queue('pendentes','545')))
        confirmation=main.UnimedPatient(anterior=pat,paciente=pat)
        main.unimed_confirm(85,545,confirmation,'operador')
        main.unimed_item_conference(85,int(sibling['item']),main.UnimedConference(anterior=pat,paciente=pat),'operador')
        with transaction() as c:
            audit=c.execute('SELECT item,usuario,acao FROM IntegradorPedidoConferencia WHERE origem=85 AND pedido=545 ORDER BY id').fetchall()
            self.assertEqual([tuple(r) for r in audit],[(None,'operador',None),(None,'operador','CONFERÊNCIA RETIRADA'),(None,'operador',None)])

        batch=main.UnimedBatch(itens=[{'item':newrow['item'],'paciente':pat}],unidade=1,tipo=3)
        self.assertEqual(main.unimed_batch(85,batch,'operador'),main.unimed_batch(85,batch,'operador'))
        with self.assertRaises(HTTPException):
            main.unimed_unconfirm(85,545,confirmation,'operador')
        pending=queue('pendentes','545')
        self.assertEqual(len(pending),1)
        self.assertEqual((pending[0]['item'],pending[0]['conferido'],pending[0]['exame']),(sibling['item'],1,None))
        with transaction() as c:
            audit=c.execute("SELECT codigo_pai,codigo FROM IntegradorEnvioSalutem WHERE origem=85 AND estado='ENVIADO'").fetchone()
            self.assertEqual(tuple(audit),(90,1))
        with transaction() as c:
            c.execute('UPDATE t_config_integracoes SET ativo=0 WHERE id_origem_int=85')
        with self.assertRaises(HTTPException): main.unimed_import(85,541,'operador')
        self.assertEqual(len(main.unimed_orders(85,'operador',None,'','todos')['items']),2)

    def test_portal_autenticacao_independente(self):
        from fastapi.testclient import TestClient
        with transaction() as c:
            c.execute("ALTER TABLE dbo.T_Usuarios ADD Nome_Usuario nvarchar(60)")
            c.execute("UPDATE dbo.T_Usuarios SET Nome_Usuario='Operador',Senha_Usuario='Amostra' WHERE Id_Usuario='operador'")
        base='https://portal.test'
        with patch.dict(os.environ,PUBLIC_ORIGIN=base,INTEGRACAO_ISOLADA='1'),TestClient(main.app,base_url=base,headers={'Origin':base}) as app:
            self.assertEqual(app.post('/api/acesso/login',json={'user':'operador','password':'Errada'}).status_code,401)
            self.assertEqual(app.post('/api/acesso/login',json={'user':'operador','password':'Amostra'}).status_code,200)
            self.assertTrue(app.get('/api/acesso/me').json()['authenticated'])
            self.assertEqual(app.get('/api/contexto').status_code,200)
            with transaction() as c:
                c.execute("INSERT t_pedidos_ame2(id_origem_int,id_item_pedido,nm_paciente,dt_nascimento,dt_pedido) VALUES(7,794,N'Paciente Teste','20000101','20261205')")
            with patch.dict(os.environ,Integracoes__PermitirOperacoesSalutem='true',Integracoes__PermitirReservas='true'),patch.object(main,'iap_get',side_effect=AssertionError('Dependência do IAP Web')):
                self.assertEqual(app.put('/api/integracoes/salutem/conferir',json=dict(integracaoId=7,idItemPedido=794,conferido=True)).status_code,200)
                reserve=app.post('/api/reservas',json=dict(origem=7,itens=[794],unidade=1,tipo=3))
                self.assertEqual(reserve.status_code,200,reserve.text)
            self.assertEqual(app.get('/api/auditoria',params={'busca':'operador'}).status_code,200)
            self.assertEqual(app.post('/api/acesso/logout').status_code,200)
            self.assertEqual(app.get('/api/contexto').status_code,401)

    def test_z_tasy_sepaco_importacao_e_vinculos(self):
        from integracao import tasy, agenda_importacao, importador
        from test_tasy import fixture, soap
        with transaction() as c:
            cols=[]
            for name in tasy.FIELDS:
                kind='bigint' if name in tasy.NUMBERS else 'datetime2' if name.startswith('DT_') else 'nvarchar(200)'
                cols.append(name+' '+kind)
            c.execute(f"""CREATE TABLE dbo.T_Tasy_Prescricoes(ID bigint IDENTITY PRIMARY KEY,
                {','.join(cols)}, ID_EXAME nvarchar(9), XML_REGISTRO nvarchar(max) NOT NULL,
                DT_RECEBIMENTO datetime2 DEFAULT SYSDATETIME(),USUARIO_RECEBIMENTO varchar(100),
                CANCELADO bit DEFAULT 0,MOTIVO_CANCELAMENTO nvarchar(300),DT_CANCELAMENTO datetime2,USUARIO_CANCELAMENTO nvarchar(100), DT_ULTIMA_CONSULTA datetime2, UNIQUE(NR_PRESCRICAO,NR_SEQUENCIA))""")
            c.execute("""ALTER TABLE dbo.T_Tasy_Exames_Vinculo ADD ID_TASY_PRESCRICAO bigint,
                NR_PRESCRICAO bigint,NR_SEQUENCIA int,STATUS_ENVIO varchar(20),ID bigint IDENTITY,
                USUARIO_VINCULO nvarchar(100),DT_ETIQUETA_SOLICITADA datetime2,USUARIO_SOLICITACAO_ETIQUETA nvarchar(100),QT_SOLICITACOES_ETIQUETA int,DT_ETIQUETA_IMPRESSA datetime2,USUARIO_CONFIRMACAO_ETIQUETA nvarchar(100)""")
            from pathlib import Path
            c.execute((Path(__file__).resolve().parents[1]/'sql/018_operacao_tasy.sql').read_text())
            while c.nextset(): pass
            c.execute("""INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo,
                ENDPOINT_LISTAGEM,ENDPOINT_LOGIN,ENDPOINT_SENHA,BANCO_USER)
                VALUES(96,'Hospital Sepaco','Tasy',1,'https://sepaco.invalid','ci','teste','leitor')""")
            old=c.execute("""INSERT T_Tasy_Prescricoes (NR_PRESCRICAO,NR_SEQUENCIA,ID_EXAME,NM_PACIENTE,XML_REGISTRO)
                OUTPUT inserted.ID VALUES(5500,1,'B2688881',N'Paciente Fictício','<EXAME/>')""").fetchval()
            c.execute("""INSERT T_Tasy_Exames_Vinculo (ID_EXAME,ID_TASY_PRESCRICAO,NR_PRESCRICAO,NR_SEQUENCIA,STATUS_ENVIO)
                VALUES ('B2688881',?,5500,1,'ENVIADO'),('B2688882',NULL,5500,1,'PENDENTE')""",old)
            agenda_importacao.save(c,agenda_importacao.Settings(origem=96,versao=0,ativo=True,intervalo=7,horarios=['16:15']),'operador')
        def listing(search='',status='todos'):
            return main.tasy_orders(96,'operador',None,search,status)['items']
        def execute():
            with transaction() as c:
                runid=agenda_importacao.run_now(c,96,'operador')['id']
                self.assertFalse(agenda_importacao.run_now(c,96,'operador')['nova'])
                run=c.execute('SELECT id,origem,solicitante FROM IntegradorImportacaoExecucao WHERE id=?',runid).fetchone()
            with patch.object(tasy,'read_pending',return_value=tasy.parse_response(soap(fixture()))) as remote:
                importador.import_orders(run)
                remote.assert_called_once_with(('https://sepaco.invalid','ci','teste','leitor'))
            with transaction() as c:
                counts=c.execute('SELECT novos,existentes FROM IntegradorImportacaoExecucao WHERE id=? AND fim IS NOT NULL',runid).fetchone()
                return runid,tuple(counts)
        self.assertEqual(len(listing('B2688882')[0]['itens'][0]['exames']),2)
        run,first=execute()
        self.assertEqual((first,execute()[1]),((1,1),(0,2)))
        audit=main.import_items(run,'operador',0)['items'][0]
        self.assertEqual((audit['prescricao'],audit['sequencia']),('5500',2))
        for status in ('todos','pendentes','reservados'):
            group=listing('5500',status)[0]
            self.assertEqual([r['sequencia'] for r in group['itens']],[1,2])
            self.assertEqual(group['itens'][0]['exames'],[dict(numero='B2688881',status='ENVIADO'),dict(numero='B2688882',status='PENDENTE')])
        self.assertFalse(listing(status='cancelados'))
        self.exercise_tasy_operations()
        with transaction() as c:
            self.assertEqual(c.execute('SELECT XML_REGISTRO FROM T_Tasy_Prescricoes WHERE ID=?',old).fetchval(),'<EXAME/>')
            c.execute('UPDATE t_config_integracoes SET ativo=0 WHERE id_origem_int=96')
        self.assertEqual(len(listing('5500')),1)
        with self.assertRaises(HTTPException): main.import_now(96,'operador')
        with self.assertRaises(HTTPException): main.tasy_orders(7,'operador',None,'','todos')

    def test_manual_portal_receive_reserve_document_and_supplement(self):
        from fastapi.testclient import TestClient
        from pathlib import Path,PureWindowsPath
        from contextlib import contextmanager
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        import pyodbc
        from integracao import requisicao as rq, req_docs as docs,labels
        with pyodbc.connect(os.environ['INTEGRACAO_ODBC'],autocommit=True) as cn:
            c=cn.cursor()
            c.execute('CREATE DATABASE INTERNET')
            c.execute("""CREATE TABLE INTERNET.dbo.t_usuarios_internet(no_usuario int,login varchar(40),senha varchar(40),nome_usuario nvarchar(50),
                tipo varchar(20),ativo bit,libera_requisicao_online bit,libera_cito bit,libera_anato bit);
                CREATE TABLE INTERNET.dbo.t_usuarios_internet_perm(id_usuario_internet int,id_origens_pagto int);
                CREATE TABLE INTERNET.dbo.t_usuarios_internet_perm_procedencia(id_usuario_internet int,id_procedencia nvarchar(50));
                INSERT INTERNET.dbo.t_usuarios_internet VALUES(1,'clinica','teste','Clínica A','ATENDIMENTO',1,1,0,1),
                 (2,'outra','teste','Clínica B','ATENDIMENTO',1,1,1,1),(3,'bloqueado','teste','Médico','MEDICO',1,1,1,1),
                 (4,'sem','teste','Sem liberação','ATENDIMENTO',1,0,1,1);
                INSERT INTERNET.dbo.t_usuarios_internet_perm VALUES(1,17),(2,17);
                INSERT INTERNET.dbo.t_usuarios_internet_perm_procedencia VALUES(1,'Teste'),(2,'Teste');
                CREATE TABLE dbo.T_Procedencia_Entrega(Denominacao nvarchar(50));
                INSERT dbo.T_Procedencia_Entrega VALUES('Teste');
                ALTER TABLE dbo.T_Origens_Pagto ADD Denominacao nvarchar(50);
                ALTER TABLE dbo.t_documentos ADD id_doc int IDENTITY, path nvarchar(4000),data datetime,tipo nvarchar(50),ult_resp nvarchar(50),Descricao nvarchar(250);
                INSERT dbo.t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo) VALUES(298,'Requisição online','MANUAL WEB',1);""")
            c.execute("UPDATE dbo.T_Origens_Pagto SET Denominacao='Origem teste' WHERE Id_Origem_Pagto=17")
        base='https://teste.local';api='/requisicoes/api'
        with TemporaryDirectory() as temp,patch.dict(os.environ,PUBLIC_ORIGIN=base),patch.object(docs,'STAGE',Path(temp)),TestClient(main.app,base_url=base,headers={'Origin':base}) as app:
            def login(name):return app.post(api+'/login',json={'login':name,'senha':'teste'})
            def form(t='ANATO'):
                return dict(tipo=t,origem=17,procedencia='Teste',nome='Paciente Teste',nascimento='2000-01-01',sexo='F',medico='Médico Teste',material='Material de teste',clinica='Hipótese',data='2026-12-06')
            self.assertEqual(login('bloqueado').status_code,401)
            self.assertEqual(login('sem').status_code,401)
            self.assertEqual(login('clinica').status_code,200)
            self.assertEqual(app.get(api+'/contexto').json()['tipos'],['ANATO'])
            for f in [form('CITO'),form()|dict(origem=99),form()|dict(procedencia='Outra')]:
                self.assertEqual(app.post(api+'/pedidos',json=f).status_code,403)
            resp=app.post(api+'/pedidos',json=form());self.assertEqual(resp.status_code,200,resp.text)
            key=resp.json()['id'];url=f'{api}/pedidos/{key}'
            def upload(data=b'%PDF-1.4\nExemplo'):
                return app.post(url+'/anexos',headers={'X-Requisicao-Nome':'Teste.pdf','X-Requisicao-Descricao':'Laudo%20complementar','X-Requisicao-Tipo':'Tomografia'},content=data)
            self.assertEqual(upload(b'<html>').status_code,415)
            doc=upload().json()['id']
            self.assertEqual(app.get(url+'/anexos/'+doc).content,b'%PDF-1.4\nExemplo')
            main.manual_receive(298,key,'operador');main.manual_receive(298,key,'operador')
            rows=main.orders('operador',298,'pendentes','',1,None,None,None,'pedido',True)['items']
            self.assertEqual(len(rows),1)
            check=main.UnimedPatient(anterior=0,paciente=13)
            main.manual_conference(298,key,'conferir',check,'operador')
            self.assertEqual(app.put(url,json=form()|dict(versao=1)).status_code,200)
            batch=main.UnimedBatch(itens=[dict(item=key,paciente=13)],unidade=1,tipo=3)
            with self.assertRaises(HTTPException):main.manual_reserve(298,batch,'operador')
            main.manual_conference(298,key,'conferir',check,'operador')
            exam=main.manual_reserve(298,batch,'operador')[0]['exame']
            self.assertEqual(main.manual_reserve(298,batch,'operador')[0]['exame'],exam)
            self.assertEqual(app.put(url,json=form()|dict(versao=2)).status_code,409)
            second=upload().json()['id']
            layout=labels.Layout(modelo='0925',esquerda=0,topo=0,intervalo_x=0,intervalo_y=0,posicao=1)
            lot=main.label_run(main.LabelRun(origem=298,pedidos=[dict(origem=298,item=key,exame=exam)],layout=layout),'operador')
            main.confirm_labels(main.Confirmation(origem=298,lote=lot.headers['x-lote']),'operador')
            remote=Path(temp)/'oficial';remote.mkdir()
            def local(p):return remote.joinpath(*PureWindowsPath(p).parts[1:])
            @contextmanager
            def fixture(cfg):
                yield SimpleNamespace(makedirs=lambda p,**k:local(p).mkdir(parents=True,exist_ok=True),open_file=lambda p,m,**k:local(p).open(m),
                      rename=lambda a,b,**k:local(a).rename(local(b)),path=SimpleNamespace(exists=lambda p,**k:local(p).exists())),{}
            with patch.object(docs,'smb_config',return_value=(PureWindowsPath(r'\\servidor\DOCUMENTOS'),'conta','teste')),patch.object(docs,'share',fixture):
                self.assertTrue(docs.process(key));self.assertTrue(docs.process(key));self.assertFalse(docs.process(key))
                self.assertEqual(app.get(url+'/anexos/'+second).content,b'%PDF-1.4\nExemplo')
                self.assertEqual(app.get(url+'/anexos/'+second,headers={'Range':'bytes=0-3'}).content,b'%PDF')
                self.assertFalse((Path(temp)/second.lower()).exists())
            self.assertEqual([d['situacao'] for d in main.manual_detail(298,key,'operador')['documentos']],['Importado','Importado'])
            with transaction() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM dbo.t_documentos WHERE id_exame=? AND ult_resp='clinica' AND data IS NOT NULL AND tipo='Tomografia' AND Descricao='Laudo complementar'",exam).fetchval(),2)
            if os.environ.get('SMB_CI_PASSWORD'):
                # O mesmo worker e o mesmo driver SMB do container de homologação.
                conf=(PureWindowsPath(r'\\127.0.0.1\DOCUMENTOS'),'fixture',os.environ['SMB_CI_PASSWORD'])
                for attempt in range(45):
                    try:
                        with docs.share(conf) as (smb,kw): smb.stat(str(conf[0]),**kw)
                        break
                    except Exception:
                        if attempt==44: raise
                        time.sleep(3)
                with transaction() as c:
                    c.execute('CREATE TABLE dbo.t_config_geral(path_documentos nvarchar(255),usuario_documentos nvarchar(60),senha_documentos nvarchar(200))')
                    c.execute('INSERT dbo.t_config_geral VALUES(?,?,?)',str(conf[0]),conf[1],conf[2])
                third=upload().json()['id'];self.assertTrue(docs.process(key))
                self.assertEqual(app.get(url+'/anexos/'+third).content,b'%PDF-1.4\nExemplo')
                with docs.share(conf) as (smb,kw):
                    self.assertTrue(smb.path.isfile(str(docs.target(conf[0],exam,third,'pdf')),**kw))
                self.assertFalse(docs.process(key))
            multi=app.post(api+'/pedidos',json=form()|dict(frascos=[{'descricao':'Frasco proximal'},{'descricao':'Frasco distal'}])).json()
            jars=multi['frascos']
            self.assertEqual([j['seq'] for j in jars],[1,2]);self.assertNotEqual(jars[0]['frasco'],jars[1]['frasco'])
            self.assertNotEqual(multi['numero'],resp.json()['numero'])
            self.assertEqual(main.rastrear('F'+str(jars[1]['frasco']),'operador')[0]['requisicao'],multi['numero'])
            main.manual_receive(298,multi['id'],'operador')
            main.manual_conference(298,multi['id'],'conferir',check,'operador')
            items=main.UnimedBatch(itens=[dict(item=j['item'],paciente=13) for j in jars],unidade=1,tipo=3)
            exams=main.manual_reserve(298,items,'operador')
            self.assertEqual(exams,main.manual_reserve(298,items,'operador'))
            self.assertNotEqual(exams[0]['exame'],exams[1]['exame'])
            self.assertEqual(len(main.orders('operador',298,'todos','R'+str(multi['numero']),1,None,None,None,'pedido',True)['items']),2)
            # Os dois exames recebem o mesmo documento, sem repetir a cópia após nova tentativa.
            urlmulti=f"{api}/pedidos/{multi['id']}"
            anex=app.post(urlmulti+'/anexos',headers={'X-Requisicao-Nome':'Teste.pdf','X-Requisicao-Descricao':'Compartilhado','X-Requisicao-Tipo':'Outros'},content=b'%PDF-1.4 arquivo').json()['id']
            with patch.object(docs,'smb_config',return_value=(PureWindowsPath(r'\\servidor\DOCUMENTOS'),'conta','teste')),patch.object(docs,'share',fixture):
                self.assertTrue(docs.process(multi['id']))
                self.assertTrue((Path(temp)/anex.lower()).is_file())
                self.assertTrue(docs.process(multi['id']))
                self.assertFalse(docs.process(multi['id']))
                self.assertFalse((Path(temp)/anex.lower()).exists())
            with transaction() as c:
                from integracao.rastreio import registrar
                a=tuple(registrar(c,71,501,1));b=tuple(registrar(c,85,501,1))
                self.assertNotEqual(a[0],b[0]);self.assertNotEqual(a[1],b[1])
                self.assertEqual(tuple(registrar(c,71,501,1)),a)
                self.assertEqual([a[2],b[2]],[1,1])
            with transaction() as c:
                c.execute("UPDATE dbo.T_Exames SET Data_Saida='20261207' WHERE Id_Exame=?",exams[0]['exame'])
            res=app.get(api+'/pedidos',params=dict(busca=exams[0]['exame'],situacao='Com saída',tipo='ANATO')).json()
            self.assertEqual([r['id'] for r in res],[multi['id']])
            self.assertEqual([(m['situacao'],m['saida']) for m in res[0]['materiais']],[('Com saída','2026-12-07'),('Em andamento',None)])
            self.assertEqual(app.get(api+'/pedidos',params=dict(busca=exams[0]['exame'],tipo='CITO')).json(),[])
            self.assertTrue(any(x['usuario']=='clinica' and x['http']==200 for x in main.audit_list('operador','pedidos','Clínica','Sucesso',None,None)['items']))
            perfil=api+'/meus-dados'
            with transaction() as c:c.execute('ALTER TABLE INTERNET.dbo.t_usuarios_internet ADD email nvarchar(100)')
            info=dict(nome='Atendimento A',email='teste@example.invalid',crm='123/SP',telefone='19 99999-0000')
            self.assertEqual(app.put(perfil,json=info).json(),info)
            self.assertEqual(app.get(perfil).json(),info)
            troca=dict(atual='errada',nova='segredo-novo',confirmacao='segredo-novo')
            self.assertEqual(app.post(perfil+'/senha',json=troca).status_code,400)
            self.assertEqual(app.post(perfil+'/senha',json=troca|dict(atual='teste')).status_code,200)
            self.assertEqual(app.get(perfil).status_code,401)
            self.assertEqual(login('clinica').status_code,401)
            self.assertEqual(app.post(api+'/login',json=dict(login='clinica',senha='segredo-novo')).status_code,200)
            self.assertEqual(login('outra').status_code,200)
            self.assertNotEqual(app.get(perfil).json()['nome'],info['nome'])
            self.assertEqual(app.get(api+'/pedidos',params=dict(busca=exams[0]['exame'])).json(),[])
            self.assertEqual(app.get(url).status_code,404);self.assertEqual(app.get(url+'/anexos/'+doc).status_code,404)
            cyt=app.post(api+'/pedidos',json=form('CITO')|dict(dados={'Método':'Convencional','Exame atual':'Sangramento'}))
            self.assertEqual(cyt.status_code,200,cyt.text)
            ck=cyt.json()['id']
            main.manual_receive(298,ck,'operador')
            main.manual_conference(298,ck,'conferir',check,'operador')
            wrong=main.UnimedBatch(itens=[dict(item=ck,paciente=13)],unidade=2,tipo=3)
            with self.assertRaises(HTTPException):main.manual_reserve(298,wrong,'operador')
            with transaction() as c:
                c.execute("INSERT dbo.T_Tipos_Exame VALUES(882,'Cito teste','C',0)")
            cyt_exam=main.manual_reserve(298,wrong.model_copy(update={'tipo':882}),'operador')[0]['exame']
            self.assertTrue(cyt_exam.startswith('C'))
            with transaction() as c:
                self.assertEqual(tuple(c.execute("SELECT Tipo_Convenio,Procedencia,unidade_reserva FROM dbo.T_Exames WHERE Id_Exame=?",cyt_exam).fetchone()),(17,'Teste',2))
                c.execute("DELETE FROM INTERNET.dbo.t_usuarios_internet_perm_procedencia WHERE id_usuario_internet=2")
            self.assertEqual(app.get(api+'/pedidos/'+str(ck)).status_code,404)
            with transaction() as c:c.execute("UPDATE INTERNET.dbo.t_usuarios_internet SET libera_requisicao_online=0 WHERE no_usuario=2")
            self.assertEqual(app.get(api+'/contexto').status_code,401)

    def test_sabin_registration_script(self):
        from pathlib import Path
        import pyodbc
        script=(Path(__file__).resolve().parents[1]/'deploy'/'configurar-sabin.sql').read_text()
        with pyodbc.connect(os.environ['INTEGRACAO_ODBC'],autocommit=True) as conn:
            c=conn.cursor()
            c.execute("""CREATE TABLE #origens(id_origem_int int IDENTITY(31,1) PRIMARY KEY,
                NOME_INTEGRACAO nvarchar(100),NOME_SISTEMA nvarchar(100),ativo bit)""")
            def configure():
                c.execute(script.replace('dbo.t_config_integracoes','#origens'))
                result=[]
                while True:
                    if c.description:
                        result.extend(c.fetchall())
                    if not c.nextset():
                        break
                self.assertEqual(len(result),1)
                return tuple(result[0])
            expected=(31,'Hospital Albert Sabin','MV',True)
            self.assertEqual(configure(),expected)
            self.assertEqual(configure(),expected)
            c.execute("UPDATE #origens SET ativo=0,NOME_SISTEMA=NULL")
            self.assertEqual(configure(),expected)
            c.execute("INSERT #origens VALUES(N'Albert Sabin - antigo',N'MV',0)")
            self.assertEqual(configure(),expected)
            c.execute("UPDATE #origens SET ativo=1")
            with self.assertRaises(pyodbc.Error):
                configure()
            self.assertEqual(c.execute("SELECT COUNT(*) FROM #origens WHERE ativo=1").fetchval(),2)

    def test_sabin_simulator_recovers_confirmation_and_retries_report(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from fastapi.testclient import TestClient
        from integracao import sabin, sabin_simulador
        with transaction() as c:
            c.execute("INSERT t_config_integracoes(id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo) VALUES(297,'Hospital Albert Sabin','MV',1)")
        with TemporaryDirectory() as d, patch.dict(os.environ,SABIN_SIM_DB=d+'/sim.db',SABIN_TOKEN_FILE=d+'/token'):
            Path(d+'/token').write_text('ficticio')
            with TestClient(sabin_simulador.app,headers={'Authorization':'Bearer ficticio'}) as gateway:
                actual=sabin.call
                def lose_reply(client,method,path,**kw):
                    result=actual(client,method,path,**kw)
                    if path.endswith('exames-sincronizados'):
                        raise HTTPException(502,'Conexão interrompida no teste.')
                    return result
                with patch.object(sabin,'call',side_effect=lose_reply),self.assertRaises(HTTPException):
                    sabin.import_pending(gateway,297,'operador')
                rows=main.sabin_orders(297,'operador',1,'')['items']
                self.assertEqual(len(rows),3)
                self.assertFalse(any(r['sincronizado'] for r in rows))
                self.assertEqual(sabin.import_pending(gateway,297,'operador'),dict(importados=0,sincronizados=3,restantes=0))
                self.assertEqual(sabin.import_pending(gateway,297,'operador')['sincronizados'],0)
                with patch.object(sabin,'simulator_client',return_value=TestClient(sabin_simulador.app,headers={'Authorization':'Bearer ficticio'})):
                    self.assertEqual(main.sabin_report(297,int(rows[0]['item']),'recusa','operador')['status'],'RECUSA_SIMULADA')
                item=int(rows[0]['item'])
                self.assertEqual(sabin.send_sample(gateway,297,item,'operador',False)['status'],'LAUDO_RECEBIDO')
                self.assertEqual(sabin.send_sample(gateway,297,item,'operador',False)['status'],'LAUDO_RECEBIDO')
                self.assertTrue(main.sabin_orders(297,'operador',1,str(item))['items'][0]['laudoRecebido'])
                history=main.sabin_history(297,item,'operador')
                self.assertTrue(any(r['operacao']=='TESTE_RECUSA' and r['sucesso'] for r in history))
                self.assertTrue(all(r['usuario']=='operador' for r in history))
                with self.assertRaises(HTTPException):
                    main.sabin_orders(7,'operador',1,'')
                with patch.object(sabin,'call',side_effect=sabin.ConnectBitError(422,'Outro campo',[{'campo':'codigoExame'}])), self.assertRaises(sabin.ConnectBitError):
                    sabin.send_sample(gateway,297,item,'operador',True)
                self.exercise_sabin_clinical(gateway)

    def exercise_sabin_clinical(self,gateway):
        from integracao import sabin,sabin_operacao,labels
        origin=297
        def queue(status='todos',search=''):
            return main.orders('operador',origin,status,search,1,None,None,None,'importacao',True)['items']
        with transaction() as c:
            c.execute("INSERT dbo.T_Pacientes(Nome_Paciente,Data_Nascimento,Sexo) VALUES(N'Pessoa Sabin Homologada','19830405',2),(N'Pessoa Sabin Teste','19840506',1)")
            batch=sabin_operacao.batch(c,gateway,origin,True)
        self.assertEqual(batch['pacientesLocais'],2)
        self.assertEqual(sabin.import_pending(gateway,origin,'operador')['importados'],3)
        self.assertEqual(sabin.import_pending(gateway,origin,'operador')['importados'],0)
        key=batch['codigosPedidos'][0]
        rows=queue('pendentes',str(key))
        self.assertEqual(len(rows),2)
        self.assertFalse(rows[0]['conferido'])
        self.assertTrue(main.sabin_detail(origin,key,'operador')['amostraLocal'])
        self.assertNotEqual(main.sabin_detail(origin,key,'operador')['pedido']['paciente']['nome'],rows[0]['paciente'])
        patient=rows[0]['noPaciente']
        self.assertGreater(patient,0)
        self.assertEqual(main.sabin_candidates(origin,key,'operador',rows[0]['paciente'])['candidatos'][0]['noPaciente'],patient)
        body=main.UnimedBatch(itens=[dict(item=r['item'],paciente=patient) for r in rows],unidade=1,tipo=3)
        with self.assertRaises(HTTPException):
            main.sabin_reserve(origin,body,'operador')
        main.sabin_conference(origin,key,'conferir',main.UnimedPatient(anterior=0,paciente=patient),'operador')
        self.assertTrue(all(r['conferido'] for r in queue('pendentes',str(key))))
        reserved=main.sabin_reserve(origin,body,'operador')
        self.assertEqual(len({r['exame'] for r in reserved}),2)
        self.assertEqual(main.sabin_reserve(origin,body,'operador'),reserved)
        self.assertEqual(len(queue('etiquetas_pendentes',str(key))),2)
        layout=labels.Layout(modelo='zebra',esquerda=0,topo=0,intervalo_x=0,intervalo_y=0,posicao=1)
        def print_labels(reason=None):
            pdf=main.label_run(main.LabelRun(origem=origin,pedidos=[dict(origem=origin,**r) for r in reserved],layout=layout,motivo=reason),'operador')
            self.assertTrue(pdf.body.startswith(b'%PDF-'))
            main.confirm_labels(main.Confirmation(origem=origin,lote=pdf.headers['x-lote']),'operador')
        print_labels()
        self.assertEqual(len(queue('etiquetas_impressas',str(key))),2)
        with self.assertRaises(HTTPException): print_labels()
        print_labels('Etiqueta ilegível')
        for r in reserved:
            self.assertTrue(any(ev['motivo']=='Etiqueta ilegível' and ev['usuario']=='operador' for ev in main.history('operador',origin,int(r['item']))))
        with self.assertRaises(HTTPException):
            main.sabin_conference(origin,key,'retirar-conferencia',main.UnimedPatient(anterior=patient,paciente=patient),'operador')
        first=reserved[0]
        with transaction() as c:
            main.operations.unlink(c,origin,int(first['item']),first['exame'],'Teste de desassociação','operador',mv='sabin')
            self.assertEqual(c.execute('SELECT No_Paciente FROM dbo.T_Exames WHERE Id_Exame=?',first['exame']).fetchval(),0)
        self.assertEqual(len(queue('desassociados',str(key))),1)
        # Reutiliza a ficha reservada e depois um exame do próprio paciente que já teve saída.
        binding=dict(origem=origin,item=first['item'],exame=first['exame'])
        def associate(reserved):
            return main.associate_exam(main.ExistingExam(**binding,paciente=patient,reservado=reserved,unidade=1),'operador')
        associate(True)
        main.unlink(main.Unlink(**binding,motivo='Teste de número reservado'),'operador')
        with transaction() as c:
            c.execute('UPDATE T_Exames SET No_Paciente=?,No_Medico=0,Data_Saida=GETDATE(),Laudo_Liberado=1 WHERE Id_Exame=?',patient,first['exame'])
            c.execute("UPDATE T_Usuarios SET Senha_Usuario='ficticia' WHERE Id_Usuario='operador'")
        associate(False)
        self.assertEqual([r['exame'] for r in queue('prontos',str(key))],[first['exame']])
        with patch.object(main.laudos,'generate',return_value=b'%PDF-SABIN-SIMULADO') as generator:
            for outcome,expected in [('negativo','FALHA'),('positivo','ENVIADO')]:
                result=main.simulate_report(main.SimulateReport(**binding,cenario=outcome),'operador')
                self.assertEqual(result['estado'],expected)
                self.assertTrue(result['simulado'])
            self.assertEqual(generator.call_args.args[-1],'Albert Sabin')
        self.assertEqual(len(queue('enviados',str(key))),1)
        self.assertEqual(main.sent_report('operador',origin,int(first['item']),first['exame']).body,b'%PDF-SABIN-SIMULADO')
        with transaction() as c:
            main.sabin_operacao.batch(c,gateway,origin,True)
        main.save_patient_policy(origin,main.PatientPolicy(conferir=True,cadastrar=False),'operador')
        sabin.import_pending(gateway,origin,'operador')
        self.assertTrue(any(r['conferido'] and r['vinculo']==patient for r in queue('pendentes')))
        # Agenda com os mesmos controles da importação manual. Cada item aparece uma vez.
        from types import SimpleNamespace
        from fastapi.testclient import TestClient
        from integracao import importador,sabin_simulador
        main.save_patient_policy(origin,main.PatientPolicy(conferir=True,cadastrar=True),'operador')
        with transaction() as c:
            fake=sabin_operacao.batch(c,gateway,origin,False)
        job=main.import_now(origin,'operador')
        self.assertFalse(main.import_now(origin,'operador')['nova'])
        run=SimpleNamespace(origem=origin,id=job['id'],solicitante='operador')
        with patch.object(sabin,'simulator_client',side_effect=lambda:TestClient(sabin_simulador.app,headers={'Authorization':'Bearer ficticio'})):
            importador.import_orders(run)
            importador.import_orders(run)
        tracked=main.import_items(run.id,'operador',0)['items']
        self.assertEqual(len(tracked),3)
        self.assertTrue(all(i['data'] and i['importadoEm'] for i in tracked))
        new=queue('pendentes',str(fake['codigosPedidos'][0]))
        self.assertEqual(len(new),2)
        self.assertTrue(all(r['pacienteNovo'] and r['conferido'] and r['vinculo']>0 for r in new))
        self.assertEqual(len({r['vinculo'] for r in new}),1)
        with transaction() as c:
            c.execute('UPDATE dbo.IntegradorImportacaoExecucao SET fim=SYSUTCDATETIME() WHERE id=?',run.id)



    def exercise_tasy_operations(self):
        from types import SimpleNamespace
        from integracao import laudos
        from uuid import UUID
        user='operador'
        def queue(status='todos'):
            return main.orders(user,96,status,'5501',1,None,None,None,'importacao',True)['items']
        with transaction() as c:
            key=c.execute("""INSERT T_Tasy_Prescricoes(NR_PRESCRICAO,NR_SEQUENCIA,NM_PACIENTE,DT_NASCIMENTO,NR_PRONTUARIO,
                DS_DADO_CLINICO,DT_PRESCRICAO,XML_REGISTRO) OUTPUT inserted.ID VALUES(5501,1,'Paciente Teste','20000101','123',
                N'Clínica fictícia',GETDATE(),'<EXAME/>')""").fetchval()
        self.assertEqual(main.tasy_candidates(96,5501,user,'Paciente Teste')['candidatos'][0]['noPaciente'],13)
        main.tasy_conference(96,5501,'conferir',main.UnimedPatient(anterior=0,paciente=13),user)
        self.assertEqual(queue('pendentes')[0]['conferido'],1)
        body=main.TasyBatch(itens=[dict(sequencia=key,paciente=13,quantidade=2)],unidade=2,tipo=3)
        exams=main.tasy_reserve(96,body,user)
        self.assertEqual(exams,main.tasy_reserve(96,body,user))
        a,b=queue('reservados')
        self.assertEqual(a['totalExames'],2)
        self.assertEqual(a['reserva'],2)
        self.assertTrue(all(x['exame'] for x in (a,b)))
        def binding(row):return dict(origem=96,item=row['item'],exame=row['exame'])
        main.change(main.UnitChange(**binding(a),anterior=None,unidade=1,etapa='entrada'),user)
        main.change(main.UnitChange(**binding(a),anterior=None,unidade=2,etapa='execucao'),user)
        def labels(rows,reason=None):
            req=main.LabelRun(origem=96,pedidos=[binding(r) for r in rows],layout=dict(modelo='zebra',esquerda=0,topo=0,intervalo_x=1,intervalo_y=0,posicao=1),motivo=reason)
            return main.label_run(req,user)
        label=labels([a,b])
        main.confirm_labels(main.Confirmation(origem=96,lote=UUID(label.headers['X-Lote'])),user)
        self.assertEqual(len(queue('etiquetas_impressas')),2)
        with self.assertRaises(HTTPException): labels([a,b])
        label=labels([a,b],'Teste de reimpressão')
        main.confirm_labels(main.Confirmation(origem=96,lote=UUID(label.headers['X-Lote'])),user)
        main.unlink(main.Unlink(**binding(b),motivo='Revisão de vínculo'),user)
        with transaction() as c:
            self.assertEqual(c.execute('SELECT No_Paciente FROM T_Exames WHERE Id_Exame=?',b['exame']).fetchval(),0)
            c.execute("UPDATE T_Exames SET Data_Saida=GETDATE(),Laudo_Liberado=1 WHERE Id_Exame=?",a['exame'])
        req=main.ExistingExam(origem=96,item=key,exame=b['exame'],paciente=13,unidade=1,reservado=True)
        with self.assertRaises(HTTPException) as search:
            main.existing_exams(96,key,13,user,b['exame'],None)
        self.assertEqual(search.exception.status_code,409)
        with self.assertRaises(HTTPException) as attach:
            main.associate_exam(req,user)
        self.assertEqual(attach.exception.status_code,409)
        self.assertEqual([row['exame'] for row in queue('reservados')],[a['exame']])
        with transaction() as c:
            self.assertEqual(c.execute('SELECT No_Paciente FROM T_Exames WHERE Id_Exame=?',b['exame']).fetchval(),0)
        main.tasy_reserve(96,body,user)
        b=next(row for row in queue('reservados') if row['exame']!=a['exame'])
        self.assertEqual(len(queue('reservados')),2)
        self.assertEqual(queue('prontos')[0]['exame'],a['exame'])
        from io import BytesIO
        from datetime import datetime
        from pypdf import PdfReader,PdfWriter
        from integracao import agenda,agendador
        with transaction() as c:
            c.execute("UPDATE T_Usuarios SET Senha_Usuario=N'teste' WHERE Id_Usuario=?",user)
            slot=agenda.save(c,agenda.Schedule(horario='23:48',origens=[96],ativo=True,cenario='negativo',tasyModo='concatenado'),user,datetime(2026,12,5))['id']
            runid=c.execute("""INSERT IntegradorAgendaExecucao(agenda,prevista,origem,responsavel,cenario,tasy_modo)
                OUTPUT inserted.id VALUES(?,GETDATE(),96,?,'negativo','concatenado')""",slot,user).fetchval()
            run=SimpleNamespace(id=runid,origem=96,responsavel=user,tasy_modo='concatenado')
            agendador.prepare(c,run)
            self.assertFalse(c.execute('SELECT 1 FROM IntegradorAgendaItem WHERE execucao=?',runid).fetchone())
            c.execute('UPDATE T_Exames SET Data_Saida=GETDATE(),Laudo_Liberado=1 WHERE Id_Exame=?',b['exame'])
            agendador.prepare(c,run)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM IntegradorAgendaItem WHERE execucao=?',runid).fetchval(),2)
        writer=PdfWriter();writer.add_blank_page(width=200,height=200)
        pdf=BytesIO();writer.write(pdf)
        with patch.object(laudos,'generate',return_value=pdf.getvalue()):
            laudos.simulate_tasy_group(main.SimulateReport(**binding(a),cenario='negativo',modo='concatenado'),user,run=runid)
        with transaction() as c:
            stored=c.execute("SELECT pdf FROM IntegradorEnvioSalutem WHERE execucao=? AND estado='FALHA'",runid).fetchall()
            self.assertEqual(len(stored),2)
            self.assertEqual(len(PdfReader(BytesIO(stored[0][0])).pages),2)
            c.execute('UPDATE T_Exames SET Data_Saida=NULL,Laudo_Liberado=0 WHERE Id_Exame=?',b['exame'])
        with patch.object(laudos,'generate',return_value=b'%PDF-ci'):
            for scenario in ('negativo','positivo'):
                response=main.simulate_report(main.SimulateReport(**binding(a),cenario=scenario),user)
                self.assertTrue(response['simulado'])
        self.assertEqual(main.sent_report(user,96,int(a['item']),a['exame']).body,b'%PDF-ci')
        self.assertEqual(len(queue('enviados')),1)
        self.assertTrue(any(row['operacao']=='DESASSOCIACAO' for row in main.history(user,96,int(b['item']))))
        self.assertEqual(len(main.tasy_detail(96,5501,user)[0]['exames']),2)

        # Pedido novo com duas sequências: uma identificação, uma reserva de cada e cancelamento auditado em lote.
        from integracao import tasy_operacao
        with transaction() as c:
            keys=[]
            for seq in (1,2):
                keys.append(c.execute("""INSERT T_Tasy_Prescricoes(NR_PRESCRICAO,NR_SEQUENCIA,NM_PACIENTE,DT_NASCIMENTO,
                    IE_SEXO,DS_DADO_CLINICO,XML_REGISTRO) OUTPUT inserted.ID VALUES(5502,?,N'NOVA PESSOA SEPACO',
                    '19990214','F',N'Novo material','<EXAME/>')""",seq).fetchval())
            tasy_operacao.auto_patient(c,96,5502,user,(True,True))
            tasy_operacao.auto_patient(c,96,5502,user,(True,True))
        added=main.orders(user,96,'pendentes','5502',1,None,None,None,'importacao',True)['items']
        self.assertEqual(len(added),2)
        self.assertTrue(all(row['pacienteNovo'] and row['conferido'] for row in added))
        number=added[0]['noPaciente']
        with transaction() as c:
            self.assertEqual(c.execute('SELECT Nome_Paciente FROM T_Pacientes WHERE No_Paciente=?',number).fetchval(),'Nova Pessoa Sepaco')
            c.execute("""INSERT T_Exames(Id_Exame,No_Paciente,No_Medico,Tipo_Convenio,Data_Saida)
                VALUES('B2699904',?,0,0,GETDATE())""",number)
        other=main.ExistingExam(origem=96,item=keys[0],exame='B2699904',paciente=number,unidade=1,reservado=False)
        with transaction() as c:
            c.execute('UPDATE T_Tasy_Prescricoes SET ID_EXAME=? WHERE ID=?',other.exame,keys[0])
        with self.assertRaises(HTTPException) as legacy:
            main.associate_exam(req.model_copy(update={'item':keys[0],'paciente':number}),user)
        self.assertEqual(legacy.exception.status_code,409)
        self.assertIn('já tem exame vinculado',legacy.exception.detail)
        with transaction() as c:
            c.execute('UPDATE T_Tasy_Prescricoes SET ID_EXAME=NULL WHERE ID=?',keys[0])
        self.assertEqual(main.existing_exams(96,keys[0],number,user,'B2699904',None)['items'][0]['exame'],other.exame)
        main.associate_exam(other,user)
        main.associate_exam(other,user)
        reserved=req.model_copy(update={'item':keys[1],'paciente':number})
        self.assertEqual(main.existing_exams(96,keys[1],number,user,reserved.exame,None)['items'][0]['exame'],reserved.exame)
        main.associate_exam(reserved,user)
        batch=main.tasy_reserve(96,main.TasyBatch(itens=[dict(sequencia=keys[1],paciente=number,quantidade=2)],unidade=1,tipo=3),user)
        with transaction() as c:
            actual={row[0] for row in c.execute('SELECT ID_EXAME FROM T_Tasy_Exames_Vinculo WHERE ID_TASY_PRESCRICAO=?',keys[1])}
            self.assertEqual(actual,{row['exame'] for row in batch})
            self.assertEqual(len(actual),2,batch)
        selection=main.tasy_cancel_items(96,main.TasySelection(sequencias=keys),user)
        self.assertEqual(len({x['exame'] for x in selection}),3,selection)
        request=main.Cancelamento(origem=96,pedidos=[dict(item=x['item'],exame=x['exame']) for x in selection],motivo='Lote de teste')
        result=main.cancel_orders(request,user)
        self.assertEqual(result,dict(cancelados=2,jaCancelados=0,examesDesassociados=3))
        self.assertEqual(main.cancel_orders(request,user)['jaCancelados'],2)
        self.assertEqual(len(main.orders(user,96,'cancelados','5502',1,None,None,None,'pedido',True)['items']),2)
        with transaction() as c:
            self.assertEqual(c.execute('SELECT No_Paciente FROM T_Exames WHERE Id_Exame=?',other.exame).fetchval(),number)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM T_Tasy_Prescricoes WHERE NR_PRESCRICAO=5502 AND MOTIVO_CANCELAMENTO=?',request.motivo).fetchval(),2)
