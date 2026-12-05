IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

IF OBJECT_ID(N'dbo.IntegradorEvento',N'U') IS NULL
BEGIN
    CREATE TABLE dbo.IntegradorEvento (
        id bigint IDENTITY PRIMARY KEY,
        origem int NOT NULL,
        item bigint NOT NULL,
        exame nvarchar(9) NOT NULL,
        operacao varchar(18) NOT NULL,
        unidade int NULL REFERENCES dbo.t_unidades_iap(no_unidade),
        usuario nvarchar(20) NOT NULL,
        motivo nvarchar(300) NULL,
        em_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
        CONSTRAINT CK_IntegradorEvento_tipo CHECK (operacao IN ('RESERVA','ENTRADA','EXECUCAO','DESASSOCIACAO'))
    );
    CREATE INDEX IX_IntegradorEvento_item ON dbo.IntegradorEvento(origem,item,id DESC);
END;

IF OBJECT_ID(N'dbo.IntegradorEtiqueta',N'U') IS NULL
BEGIN
    CREATE TABLE dbo.IntegradorEtiqueta (
        lote uniqueidentifier NOT NULL, origem int NOT NULL, item bigint NOT NULL,
        exame nvarchar(9) NOT NULL, usuario nvarchar(20) NOT NULL,
        solicitada datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
        confirmada datetime2(3) NULL, cancelada datetime2(3) NULL,
        PRIMARY KEY(lote,origem,item)
    );
    CREATE INDEX IX_IntegradorEtiqueta_exame ON dbo.IntegradorEtiqueta(origem,item,exame);
END;
