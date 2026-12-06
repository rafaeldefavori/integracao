IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID(N'dbo.IntegradorSabinItem',N'U') IS NULL
    CREATE TABLE dbo.IntegradorSabinItem (
        origem int NOT NULL, pedido bigint NOT NULL, item bigint NOT NULL, cabecalho nvarchar(max) NOT NULL,
        material nvarchar(max) NOT NULL, sincronizado_utc datetime2(3) NULL, laudo_teste_utc datetime2(3) NULL,
        PRIMARY KEY(origem,item), FOREIGN KEY(origem,pedido) REFERENCES dbo.IntegradorPedido(origem,pedido)
    );
IF OBJECT_ID(N'dbo.IntegradorSabinHistorico',N'U') IS NULL
    CREATE TABLE dbo.IntegradorSabinHistorico (
        id bigint IDENTITY PRIMARY KEY, origem int NOT NULL, item bigint NOT NULL, usuario nvarchar(128) NOT NULL,
        operacao varchar(20) NOT NULL, sucesso bit NOT NULL, mensagem nvarchar(500) NOT NULL,
        em_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
        FOREIGN KEY(origem,item) REFERENCES dbo.IntegradorSabinItem(origem,item)
    );
COMMIT;
