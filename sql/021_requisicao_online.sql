IF DB_NAME() <> N'EXAMES2026' THROW 51200,'Selecione EXAMES2026 na homologação.',1;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID('dbo.IntegradorReq','U') IS NULL
BEGIN
 CREATE TABLE dbo.IntegradorReq (
 id bigint IDENTITY PRIMARY KEY, titular int NOT NULL, origem_pagto int NOT NULL, procedencia nvarchar(50) NOT NULL,
 tipo varchar(5) NOT NULL CHECK(tipo IN ('ANATO','CITO')), dados nvarchar(max) NOT NULL,
 versao int NOT NULL DEFAULT 1, criado datetime2 NOT NULL DEFAULT SYSUTCDATETIME(), alterado datetime2 NOT NULL DEFAULT SYSUTCDATETIME(),
 origem int NULL, importado datetime2 NULL, paciente int NULL, conferido int NULL, exame nvarchar(9) NULL, travada bit NOT NULL DEFAULT 0);
 CREATE INDEX IX_ReqTitular ON dbo.IntegradorReq(titular,id);
 CREATE UNIQUE INDEX UX_ReqExame ON dbo.IntegradorReq(exame) WHERE exame IS NOT NULL;
 CREATE TABLE dbo.IntegradorReqDoc(id uniqueidentifier PRIMARY KEY, pedido bigint NOT NULL REFERENCES dbo.IntegradorReq(id),
 titulo nvarchar(240) NOT NULL, nome nvarchar(180) NOT NULL, mime varchar(64) NOT NULL, bytes bigint NOT NULL, hash char(64) NOT NULL,
 autor nvarchar(50) NOT NULL, criado datetime2 NOT NULL DEFAULT SYSUTCDATETIME(), oficial nvarchar(4000) NULL,
 id_doc numeric(18) NULL, copiado datetime2 NULL, erro nvarchar(300) NULL, tentativa datetime2 NULL);
 CREATE INDEX IX_ReqDocPedido ON dbo.IntegradorReqDoc(pedido,criado);
 CREATE TABLE dbo.IntegradorReqSessao(token binary(32) PRIMARY KEY,titular int NOT NULL,expira datetime2 NOT NULL);
END;
IF OBJECT_ID('dbo.IntegradorReqLogin') IS NULL
BEGIN
 CREATE TABLE dbo.IntegradorReqLogin(id bigint IDENTITY PRIMARY KEY,chave binary(32) NOT NULL, ip varchar(64) NOT NULL,em datetime2 NOT NULL DEFAULT SYSUTCDATETIME());
 CREATE INDEX IX_ReqLoginData ON dbo.IntegradorReqLogin(em);
END;
IF OBJECT_ID('dbo.IntegradorReqHistorico','U') IS NULL CREATE TABLE dbo.IntegradorReqHistorico(
 id bigint IDENTITY PRIMARY KEY,pedido bigint NOT NULL REFERENCES dbo.IntegradorReq(id),acao varchar(30) NOT NULL,
 usuario nvarchar(100) NOT NULL,detalhe nvarchar(300) NULL,em datetime2 NOT NULL DEFAULT SYSUTCDATETIME());
EXEC(N'CREATE OR ALTER VIEW dbo.IntegradorFilaManual AS
 SELECT r.origem id_origem_int,r.id id_item_pedido,r.id pedido,r.id codigo_pai,r.id codigo,r.id atendimento,
 JSON_VALUE(r.dados,''$.nome'') nm_paciente,CONVERT(date,JSON_VALUE(r.dados,''$.nascimento''),23) dt_nascimento,
 JSON_VALUE(r.dados,''$.cpf'') cpf,JSON_VALUE(r.dados,''$.celular'') celular,JSON_VALUE(r.dados,''$.sexo'') sexo,
 JSON_VALUE(r.dados,''$.medico'') nm_medico,JSON_VALUE(r.dados,''$.material'') exame,JSON_VALUE(r.dados,''$.clinica'') observacao_pedido,
 CONVERT(datetime2,(r.criado AT TIME ZONE ''UTC'') AT TIME ZONE ''E. South America Standard Time'') dt_pedido,
 CONVERT(datetime2,(r.importado AT TIME ZONE ''UTC'') AT TIME ZONE ''E. South America Standard Time'') integrador_recebido_em,
 0 integrador_fuso_incerto,r.paciente vinculo,CASE WHEN r.conferido=r.paciente AND r.paciente>0 THEN 1 ELSE 0 END iap_conferido,
 r.exame iap_id_exame,r.id prontuario,CASE WHEN z.item IS NOT NULL THEN ''CANCELADO'' END iap_status,0 iap_entregue,CAST(NULL AS datetime2) iap_data_entrega
 FROM dbo.IntegradorReq r LEFT JOIN dbo.IntegradorPedidoCancelado z ON z.origem=r.origem AND z.item=r.id WHERE r.importado IS NOT NULL');
IF COLUMNPROPERTY(OBJECT_ID('dbo.t_config_integracoes'),'id_origem_int','IsIdentity')=1 AND
 NOT EXISTS(SELECT 1 FROM dbo.t_config_integracoes WHERE NOME_SISTEMA='MANUAL WEB')
 INSERT dbo.t_config_integracoes(NOME_INTEGRACAO,NOME_SISTEMA,ativo) VALUES(N'Requisição online','MANUAL WEB',1);
COMMIT;
