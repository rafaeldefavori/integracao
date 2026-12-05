IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID(N'dbo.IntegradorEtiqueta')
               AND name=N'IX_IntegradorEtiqueta_Confirmada')
    CREATE INDEX IX_IntegradorEtiqueta_Confirmada ON dbo.IntegradorEtiqueta
        (origem,item,exame,confirmada DESC,lote DESC) INCLUDE (usuario,cancelada)
        WHERE confirmada IS NOT NULL AND cancelada IS NULL;
