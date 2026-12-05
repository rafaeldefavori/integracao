IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID('dbo.IntegradorEtiquetaConfig','U') IS NULL
BEGIN
    CREATE TABLE dbo.IntegradorEtiquetaConfig (
        id int PRIMARY KEY CHECK(id=1),
        simbolo varchar(12) NOT NULL CHECK(simbolo IN ('datamatrix','qr')),
        fonte float NULL CHECK(fonte BETWEEN 4 AND 24),
        lado float NULL CHECK(lado BETWEEN 6 AND 17),
        usuario nvarchar(128), alterado_utc datetime2(3)
    );
    INSERT dbo.IntegradorEtiquetaConfig(id,simbolo) VALUES(1,'datamatrix');
END;
IF OBJECT_ID('dbo.IntegradorPacienteConfig','U') IS NULL
    CREATE TABLE dbo.IntegradorPacienteConfig (
        origem int PRIMARY KEY, conferir bit NOT NULL, cadastrar bit NOT NULL,
        usuario nvarchar(128) NOT NULL, alterado_utc datetime2(3) NOT NULL
    );
IF OBJECT_ID('dbo.IntegradorPacienteImportacao','U') IS NULL
    CREATE TABLE dbo.IntegradorPacienteImportacao (
        origem int NOT NULL, pedido bigint NOT NULL, paciente int NULL,
        novo bit NOT NULL, conferido bit NOT NULL, detalhe nvarchar(200) NOT NULL,
        usuario nvarchar(128) NOT NULL, em_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
        PRIMARY KEY(origem,pedido)
    );
COMMIT;
