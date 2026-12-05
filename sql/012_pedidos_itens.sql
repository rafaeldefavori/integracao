IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID(N'dbo.IntegradorPedido',N'U') IS NULL
BEGIN
    CREATE TABLE dbo.IntegradorPedido (
        origem int NOT NULL, pedido bigint NOT NULL, atendimento bigint NOT NULL,
        nome nvarchar(100) NOT NULL, recebido_utc datetime2(3) NOT NULL,
        importado_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(), importado_por nvarchar(128) NOT NULL,
        paciente_conferido int NULL, conferido_utc datetime2(3) NULL, conferido_por nvarchar(128) NULL,
        PRIMARY KEY(origem,pedido)
    );
    CREATE INDEX IX_IntegradorPedido_atendimento ON dbo.IntegradorPedido(origem,atendimento);
END;
IF OBJECT_ID(N'dbo.IntegradorPedidoItem',N'U') IS NULL
BEGIN
    CREATE TABLE dbo.IntegradorPedidoItem (
        origem int NOT NULL, pedido bigint NOT NULL, codigo_pai bigint NOT NULL, codigo bigint NOT NULL,
        descricao nvarchar(100) NOT NULL, item_legado bigint NOT NULL,
        PRIMARY KEY(origem,codigo_pai,codigo),
        FOREIGN KEY(origem,pedido) REFERENCES dbo.IntegradorPedido(origem,pedido),
        UNIQUE(origem,pedido,item_legado)
    );
END;
IF OBJECT_ID(N'dbo.IntegradorPedidoConferencia',N'U') IS NULL
    CREATE TABLE dbo.IntegradorPedidoConferencia (
        id bigint IDENTITY PRIMARY KEY, origem int NOT NULL, pedido bigint NOT NULL,
        paciente int NOT NULL, usuario nvarchar(128) NOT NULL, em_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
        justificativa nvarchar(300) NULL, FOREIGN KEY(origem,pedido) REFERENCES dbo.IntegradorPedido(origem,pedido)
    );
COMMIT;
