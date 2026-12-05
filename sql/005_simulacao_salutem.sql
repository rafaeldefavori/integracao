IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

IF COL_LENGTH(N'dbo.IntegradorEnvioSalutem', N'simulado') IS NULL
    ALTER TABLE dbo.IntegradorEnvioSalutem
        ADD simulado bit NOT NULL CONSTRAINT DF_IntegradorEnvioSalutem_Simulado DEFAULT (0) WITH VALUES;
