-- Estrutura local compartilhada com os módulos da Central.
IF OBJECT_ID('dbo.IntegradorReqLogin') IS NULL
BEGIN
 CREATE TABLE dbo.IntegradorReqLogin(id bigint IDENTITY PRIMARY KEY,chave binary(32) NOT NULL, ip varchar(64) NOT NULL,em datetime2 NOT NULL DEFAULT SYSUTCDATETIME());
 CREATE INDEX IX_ReqLoginData ON dbo.IntegradorReqLogin(em);
END;
IF OBJECT_ID('dbo.IntegradorAuditoria') IS NULL BEGIN
 CREATE TABLE dbo.IntegradorAuditoria(id bigint IDENTITY PRIMARY KEY,em datetime2 NOT NULL DEFAULT SYSUTCDATETIME(),canal nvarchar(12) NOT NULL, metodo varchar(8) NOT NULL, operacao nvarchar(240) NOT NULL,usuario nvarchar(100) NULL,referencia nvarchar(400) NULL,http smallint NULL);
 CREATE INDEX IX_Auditoria_Data ON dbo.IntegradorAuditoria(em,id);
END;
IF OBJECT_ID('dbo.IntegradorSessao') IS NULL
 CREATE TABLE dbo.IntegradorSessao(token binary(32) PRIMARY KEY,usuario nvarchar(20) NOT NULL,expira datetime2 NOT NULL);
IF OBJECT_ID('dbo.IntegradorNumeroReq') IS NULL
BEGIN
 CREATE TABLE dbo.IntegradorNumeroReq(numero bigint IDENTITY PRIMARY KEY, origem int NOT NULL,pedido bigint NOT NULL, UNIQUE(origem,pedido));
 CREATE TABLE dbo.IntegradorNumeroFrasco(numero bigint IDENTITY PRIMARY KEY,requisicao bigint NOT NULL REFERENCES dbo.IntegradorNumeroReq(numero),
 chave bigint NOT NULL,seq int NOT NULL,UNIQUE(requisicao,chave), UNIQUE(requisicao,seq));
END;
