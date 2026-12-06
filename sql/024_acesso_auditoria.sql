IF DB_NAME()<>N'EXAMES2026' THROW 51200,'Catalogo inesperado.',1;
IF OBJECT_ID('dbo.IntegradorAuditoria') IS NULL BEGIN
 CREATE TABLE dbo.IntegradorAuditoria(id bigint IDENTITY PRIMARY KEY,em datetime2 NOT NULL DEFAULT SYSUTCDATETIME(),canal nvarchar(12) NOT NULL, metodo varchar(8) NOT NULL, operacao nvarchar(240) NOT NULL,usuario nvarchar(100) NULL,referencia nvarchar(400) NULL,http smallint NULL);
 CREATE INDEX IX_Auditoria_Data ON dbo.IntegradorAuditoria(em,id);
END;
IF OBJECT_ID('dbo.IntegradorSessao') IS NULL
 CREATE TABLE dbo.IntegradorSessao(token binary(32) PRIMARY KEY,usuario nvarchar(20) NOT NULL,expira datetime2 NOT NULL);
EXEC(N'CREATE OR ALTER VIEW dbo.IntegradorPortalSituacao AS
 SELECT m.pedido,m.seq,m.frasco,m.descricao,m.exame,CONVERT(date,COALESCE(e.Data_Saida,a.Data_Saida)) saida,
 CASE WHEN z.item IS NOT NULL THEN N''Cancelado''
 WHEN COALESCE(e.Data_Saida,a.Data_Saida) IS NOT NULL THEN N''Com saída''
 WHEN m.exame IS NOT NULL THEN N''Em andamento''
 WHEN r.conferido>0 THEN N''Conferido'' WHEN r.importado IS NOT NULL THEN N''Recebido''
 ELSE N''Aguardando recebimento'' END situacao
 FROM dbo.IntegradorMaterialManual m JOIN dbo.IntegradorReq r ON r.id=m.pedido
 LEFT JOIN dbo.T_Exames e ON e.Id_Exame=m.exame LEFT JOIN dbo.T_Arq_Exames a ON a.Id_Exame=m.exame
 LEFT JOIN dbo.IntegradorPedidoCancelado z ON z.origem=r.origem AND z.item=m.item WHERE m.ativo=1');
