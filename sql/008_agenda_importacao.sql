IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID(N'dbo.IntegradorImportacaoAgenda',N'U') IS NULL
BEGIN
    CREATE TABLE dbo.IntegradorImportacaoAgenda (
        origem int PRIMARY KEY, ativo bit NOT NULL, intervalo int NULL CHECK(intervalo BETWEEN 1 AND 1440),
        horarios varchar(max) NOT NULL, proximo_ciclo datetime2(0) NULL, proximo_fixo datetime2(0) NULL,
        versao int NOT NULL, responsavel nvarchar(20) NOT NULL
    );
    CREATE TABLE dbo.IntegradorImportacaoAlteracao (
        id bigint IDENTITY PRIMARY KEY, origem int NOT NULL, ativo bit NOT NULL, intervalo int NULL,
        horarios varchar(max) NOT NULL, usuario nvarchar(20) NOT NULL, em_utc datetime2 NOT NULL DEFAULT SYSUTCDATETIME()
    );
    CREATE TABLE dbo.IntegradorImportacaoExecucao (
        id bigint IDENTITY PRIMARY KEY, origem int NOT NULL, motivo varchar(16) NOT NULL,
        solicitante nvarchar(20) NULL, prevista datetime2(0) NOT NULL, inicio datetime2 NULL, fim datetime2 NULL,
        ultimo_item bigint NOT NULL DEFAULT 0, novos int NOT NULL DEFAULT 0,
        existentes int NOT NULL DEFAULT 0, rejeitados int NOT NULL DEFAULT 0, erro nvarchar(240) NULL
    );
    CREATE UNIQUE INDEX UX_IntegradorImportacao_Aberta ON dbo.IntegradorImportacaoExecucao(origem) WHERE fim IS NULL;
    CREATE INDEX IX_IntegradorImportacao_Origem ON dbo.IntegradorImportacaoExecucao(origem,id DESC);
    CREATE TABLE dbo.IntegradorImportacaoItem (
        execucao bigint NOT NULL REFERENCES dbo.IntegradorImportacaoExecucao(id),
        item bigint NOT NULL, erro nvarchar(240) NULL, PRIMARY KEY(execucao,item)
    );
END;
COMMIT;
