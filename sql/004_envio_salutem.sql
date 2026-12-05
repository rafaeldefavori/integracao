IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

IF OBJECT_ID(N'dbo.IntegradorEnvioSalutem',N'U') IS NULL
BEGIN
    CREATE TABLE dbo.IntegradorEnvioSalutem (
        id bigint IDENTITY PRIMARY KEY,
        origem int NOT NULL, item bigint NOT NULL, exame nvarchar(9) NOT NULL,
        prontuario bigint NOT NULL, destino nvarchar(255) NOT NULL,
        estado varchar(16) NOT NULL CHECK (estado IN ('FALHA','A_CONFIRMAR','ENVIADO')),
        usuario nvarchar(20) NOT NULL, criado datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
        pdf varbinary(max) NULL, http_status int NULL, detalhe nvarchar(240) NOT NULL,
        revisado_por nvarchar(20) NULL, revisao nvarchar(300) NULL, revisado_em datetime2(3) NULL
    );
    CREATE INDEX IX_IntegradorEnvioSalutem_Pedido ON dbo.IntegradorEnvioSalutem(origem,item,exame,id DESC)
        INCLUDE (estado);
END;
