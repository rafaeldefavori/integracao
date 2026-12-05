IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID(N'dbo.IntegradorExameAssociado',N'U') IS NULL
    CREATE TABLE dbo.IntegradorExameAssociado (
        origem int NOT NULL, item bigint NOT NULL, exame nvarchar(9) NOT NULL UNIQUE,
        paciente int NOT NULL CHECK (paciente>0), reservado bit NOT NULL,
        medico_antes int, convenio_antes int, procedencia_antes nvarchar(max), entrega_antes nvarchar(max),
        reserva_antes int, entrada_antes int, data_entrada_antes datetime, clinica_antes nvarchar(max),
        clinica_gravada nvarchar(max), PRIMARY KEY(origem,item)
    );
IF EXISTS(SELECT 1 FROM sys.check_constraints WHERE parent_object_id=OBJECT_ID('dbo.IntegradorEvento')
    AND name='CK_IntegradorEvento_tipo' AND CHARINDEX('''ASSOCIACAO''',definition)=0)
    ALTER TABLE dbo.IntegradorEvento DROP CONSTRAINT CK_IntegradorEvento_tipo;
IF OBJECT_ID('dbo.CK_IntegradorEvento_tipo','C') IS NULL
    ALTER TABLE dbo.IntegradorEvento ADD CONSTRAINT CK_IntegradorEvento_tipo CHECK
        (operacao IN ('RESERVA','ENTRADA','EXECUCAO','DESASSOCIACAO','ASSOCIACAO'));
COMMIT;
