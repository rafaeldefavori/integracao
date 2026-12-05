IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF COL_LENGTH(N'dbo.IntegradorEtiqueta', N'reimpressao') IS NULL
BEGIN
    ALTER TABLE dbo.IntegradorEtiqueta ADD
        reimpressao bit NOT NULL CONSTRAINT DF_IntegradorEtiqueta_Reimpressao DEFAULT (0) WITH VALUES,
        motivo_reimpressao nvarchar(200) NULL;
    -- Lotes que já aguardavam conferência podem receber o motivo ao confirmar.
    EXEC(N';WITH vias AS (
        SELECT reimpressao,confirmada,ROW_NUMBER() OVER (
            PARTITION BY origem,item,exame ORDER BY solicitada,lote) AS numero
        FROM dbo.IntegradorEtiqueta WHERE cancelada IS NULL)
        UPDATE vias SET reimpressao=1 WHERE numero>1 AND confirmada IS NULL;');
END;
COMMIT;
