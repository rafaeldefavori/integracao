IF DB_NAME() <> N'EXAMES2026' THROW 51200,'Selecione o banco de homologação EXAMES2026.',1;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF COL_LENGTH('dbo.IntegradorPedido','sabin_paciente') IS NULL ALTER TABLE dbo.IntegradorPedido ADD sabin_paciente int NULL;
IF COL_LENGTH('dbo.IntegradorSabinItem','exame_iap') IS NULL ALTER TABLE dbo.IntegradorSabinItem ADD exame_iap nvarchar(9) NULL;
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.IntegradorSabinItem') AND name='UX_SabinExame')
 EXEC(N'CREATE UNIQUE INDEX UX_SabinExame ON dbo.IntegradorSabinItem(exame_iap) WHERE exame_iap IS NOT NULL');
IF OBJECT_ID('dbo.IntegradorSabinAmostra','U') IS NULL CREATE TABLE dbo.IntegradorSabinAmostra(
 origem int NOT NULL,pedido bigint NOT NULL,nome nvarchar(100) NOT NULL,nascimento date NOT NULL,sexo char(1) NULL,
 PRIMARY KEY(origem,pedido));
-- A homologação pode operar sem as tabelas opcionais das prescrições do Sepaco.
IF COL_LENGTH('dbo.T_Tasy_Prescricoes','ID_EXAME') IS NULL
 EXEC(N'CREATE OR ALTER VIEW dbo.IntegradorSabinVinculoDiretoTasy AS SELECT CAST(NULL AS nvarchar(9)) AS exame WHERE 1=0');
ELSE
 EXEC(N'CREATE OR ALTER VIEW dbo.IntegradorSabinVinculoDiretoTasy AS SELECT ID_EXAME AS exame FROM dbo.T_Tasy_Prescricoes WHERE ID_EXAME IS NOT NULL');
EXEC(N'CREATE OR ALTER VIEW dbo.IntegradorFilaSabin AS
SELECT s.origem AS id_origem_int,s.item AS id_item_pedido,s.pedido,s.pedido AS codigo_pai,s.item AS codigo,p.atendimento,
 COALESCE(d.nome,p.nome) AS nm_paciente,COALESCE(d.nascimento,CONVERT(date,JSON_VALUE(s.cabecalho,''$.paciente.dataNascimento''),23)) AS dt_nascimento,
 JSON_VALUE(s.cabecalho,''$.paciente.cpf'') AS cpf,JSON_VALUE(s.cabecalho,''$.paciente.celular'') AS celular,
 COALESCE(d.sexo,JSON_VALUE(s.cabecalho,''$.paciente.sexo'')) AS sexo,JSON_VALUE(s.cabecalho,''$.solicitante.nomePrestador'') AS nm_medico,
 JSON_VALUE(s.material,''$.descricaoExame'') AS exame,JSON_VALUE(s.cabecalho,''$.observacao'') AS observacao_pedido,
 COALESCE(CONVERT(datetime2,JSON_VALUE(s.cabecalho,''$.horaPedido''),120),CONVERT(datetime2,JSON_VALUE(s.cabecalho,''$.dataPedido''),23)) AS dt_pedido,
 CONVERT(datetime2,(p.importado_utc AT TIME ZONE ''UTC'') AT TIME ZONE ''E. South America Standard Time'') AS integrador_recebido_em,
 0 AS integrador_fuso_incerto,p.sabin_paciente AS vinculo,CASE WHEN p.sabin_paciente>0 AND p.sabin_paciente=p.paciente_conferido THEN 1 ELSE 0 END AS iap_conferido,
 s.exame_iap AS iap_id_exame,CONVERT(bigint,JSON_VALUE(s.cabecalho,''$.paciente.codigoPaciente'')) AS prontuario,
 CASE WHEN cancel.item IS NOT NULL THEN ''CANCELADO'' WHEN env.id IS NOT NULL THEN ''OK'' WHEN s.sincronizado_utc IS NULL THEN ''AGUARDANDO SINCRONIZAÇÃO'' END AS iap_status,
 CASE WHEN env.id IS NOT NULL THEN 1 ELSE 0 END AS iap_entregue,env.criado AS iap_data_entrega
FROM dbo.IntegradorSabinItem s JOIN dbo.IntegradorPedido p ON p.origem=s.origem AND p.pedido=s.pedido
LEFT JOIN dbo.IntegradorSabinAmostra d ON d.origem=s.origem AND d.pedido=s.pedido
LEFT JOIN dbo.IntegradorPedidoCancelado cancel ON cancel.origem=s.origem AND cancel.item=s.item
OUTER APPLY(SELECT TOP(1) id,criado FROM dbo.IntegradorEnvioSalutem WHERE origem=s.origem AND item=s.item AND exame=s.exame_iap AND estado=''ENVIADO'' ORDER BY id DESC) env');
COMMIT;
